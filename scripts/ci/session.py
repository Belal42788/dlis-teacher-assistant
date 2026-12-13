"""One teacher's morning: open the program, sign in to the school server, send the week's marks, read the news, answer a message.

It drives the program's own local web API, the same calls the page makes (the program has no other door), so what runs here is the
real sign-in, the real sending and the real waiting, not a copy of it. Each session gets its own folder and its own private home
folder, so the sessions on one machine cannot see each other's files: only the school server is shared, which is the point.

Nothing here is real: the school, the teachers and the children were made up by scripts/ci/seed_school.py.

Run it through scripts/ci/run_matrix.py (which starts several at once), or alone:
  python3 scripts/ci/session.py --server http://127.0.0.1:54321 --key ci --email t01@ci.dlis.test --password ci-pass-01 \
      --classes c01,c02,c03 --workdir /tmp/s1 --out /tmp/s1.json
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "data_v1"
TOKEN_RE = re.compile(r'name="dlis-token" content="([^"]+)"')


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def make_data_folder(work: Path, account: dict) -> Path:
    """The teacher's own folder: their classes, their children, an empty mark sheet. Same shapes as a real folder, all made up."""
    data = work / "data"
    if data.exists():
        shutil.rmtree(data)
    data.mkdir(parents=True)
    for name in ("calendar.json",):
        if (FIXTURE / name).is_file():
            shutil.copy(FIXTURE / name, data / name)
    _write(data / "data_version.json", {"data_version": 1, "app_version": "1.0.0"})
    _write(data / "config.json", {"schema_version": 2, "setup_done": True, "teacher_name": account["name"],
                                  "school_name": "Dar Luqman Al-Hakim International School", "subject": account["subject"],
                                  "extra_subjects": [], "working_days": ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"], "ai": {}})
    grades, rooms = [], []
    for i, room in enumerate(account["classes"]):
        gid = f"g{i + 1:02d}"
        grades.append({"id": gid, "name": f"Grade {i + 1}", "name_ar": f"الصف {i + 1}", "stage_id": "primary", "order": i + 1,
                       "settings": {"lms_stage_name": f"Grade {i + 1}", "age_band": "UPPER_PRIMARY", "period_minutes": 40, "textbook": ""}})
        rooms.append({"id": room["id"], "grade_id": gid, "name": f"Class {room['id']}", "subject": ""})
        csv_path = data / "rooms" / room["id"] / "students.csv"
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Name", "English"])
            for name in room["students"]:
                w.writerow([name, ""])
    _write(data / "structure.json", {"schema_version": 2, "stages": [{"id": "primary", "name": "Primary", "name_ar": "الابتدائي", "order": 1}],
                                     "grades": grades, "rooms": rooms})
    grid = {day: {} for day in ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday")}
    for i, room in enumerate(account["classes"]):
        grid["Sunday"][str(i + 1)] = room["id"]
    _write(data / "schedule.json", {"schema_version": 2,
                                    "periods": [{"name": str(p), "start": f"{7 + p:02d}:15", "end": f"{7 + p:02d}:55"} for p in range(1, 9)],
                                    "grid": grid, "overrides": {}, "duties": {}, "seeded": ""})
    home = work / "home"
    (home / "Documents").mkdir(parents=True, exist_ok=True)
    _write(home / "local_prefs.json", {"data_folder": str(data), "language": "ar"})
    return data


def start_app(work: Path, data: Path, school: Path) -> tuple:
    """Start the program with no window (the way the tests do) and wait for the address it prints."""
    env = dict(os.environ, DLIS_APP_HOME=str(work / "home"), HOME=str(work / "home"), USERPROFILE=str(work / "home"),
               DLIS_SCHOOL_DATA=str(school), DLIS_NO_KEYCHAIN="1", DLIS_NO_OPEN="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.pathsep.join([str(ROOT)] + [p for p in sys.path if p and "site-packages" in p]))   # a private HOME moves the user's packages: keep the ones this machine has
    log = open(work / "app.log", "wb")
    proc = subprocess.Popen([sys.executable, "-m", "app", "--no-window"], cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=log)
    line = proc.stdout.readline().decode("utf-8", "replace").strip() if proc.stdout else ""
    if not line.startswith("http"):
        raise RuntimeError(f"the program did not print an address ({line!r})")
    return proc, line.rstrip("/") + "/", log


class Session:
    def __init__(self, base: str, out: dict):
        self.base, self.out, self.token, self.last = base, out, "", None

    def _call(self, method: str, path: str, body=None, timeout: float = 90.0):
        url = self.base.rstrip("/") + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("X-DLIS-Token", self.token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw or b"{}")
            except ValueError:
                return e.code, {"raw": raw[:200].decode("utf-8", "replace")}

    def step(self, name: str, method: str, path: str, body=None, timeout: float = 90.0) -> dict:
        t0 = time.time()
        try:
            status, got = self._call(method, path, body, timeout)
        except Exception as e:                    # a connection that never answered is a result too
            rec = {"step": name, "ok": False, "ms": round((time.time() - t0) * 1000), "error": f"{type(e).__name__}: {e}"}
            self.out["steps"].append(rec)
            return rec
        ok = 200 <= status < 300
        self.last = got
        rec = {"step": name, "ok": ok, "ms": round((time.time() - t0) * 1000)}
        if not ok:
            rec["error"] = f"HTTP {status} {str(got)[:300]}"
        else:
            rec["detail"] = _short(got)
        self.out["steps"].append(rec)
        return rec

    def fetch_token(self) -> None:
        with urllib.request.urlopen(self.base, timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
        m = TOKEN_RE.search(html)
        if not m:
            raise RuntimeError("the page did not carry its token")
        self.token = m.group(1)


def _short(got) -> str:
    if isinstance(got, dict):
        keys = ("connected", "role", "signed_in", "classes", "sent", "rows", "missing", "ambiguous", "unread", "threads", "error")
        bits = {k: got[k] for k in keys if k in got}
        if "classes" in bits and isinstance(bits["classes"], (list, int)):
            bits["classes"] = len(bits["classes"]) if isinstance(bits["classes"], list) else bits["classes"]
        if "threads" in bits and isinstance(bits["threads"], list):
            bits["threads"] = len(bits["threads"])
        return json.dumps(bits, ensure_ascii=False)[:300]
    if isinstance(got, list):
        return f"{len(got)} rows"
    return str(got)[:200]


def _percent(values: list, p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", type=int, default=1)
    ap.add_argument("--server", required=True)
    ap.add_argument("--key", default="ci-publishable-key")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--name", default="")
    ap.add_argument("--subject", default="Subject")
    ap.add_argument("--classes", required=True, help="class ids, comma separated (their children come from --roster)")
    ap.add_argument("--roster", required=True, help="JSON file: [{id, students:[names]}]")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--start-at", type=float, default=0.0, help="unix time when every session does its first server call together")
    ap.add_argument("--poll-seconds", type=float, default=60.0)
    ap.add_argument("--poll-interval", type=float, default=3.0, help="seconds between two asks")
    ap.add_argument("--refresh-every", action="store_true", help="every ask goes to the school server (the program's own shortcut skipped)")
    ap.add_argument("--week", type=int, default=1)
    a = ap.parse_args(argv)

    work = Path(a.workdir)
    work.mkdir(parents=True, exist_ok=True)
    roster = json.loads(Path(a.roster).read_text(encoding="utf-8"))
    want = [c.strip() for c in a.classes.split(",") if c.strip()]
    classes = [r for r in roster if r["id"] in want]
    account = {"name": a.name or a.email, "subject": a.subject, "classes": classes}
    out = {"index": a.index, "email": a.email, "teacher": account["name"], "classes": want, "steps": [], "polls": {}, "ok": False}
    proc = log = None
    try:
        t_boot = time.time()
        data = make_data_folder(work, account)
        school = work / "school"
        school.mkdir(parents=True, exist_ok=True)
        _write(school / "school_server.json", {"url": a.server, "key": a.key, "school": "CI Test School", "update_url": "", "update_repo": ""})
        proc, base, log = start_app(work, data, school)
        out["boot_s"] = round(time.time() - t_boot, 1)
        s = Session(base, out)
        s.fetch_token()
        out["steps"].append({"step": "boot", "ok": True, "ms": round((time.time() - t_boot) * 1000)})
        s.step("bootstrap", "GET", "/api/bootstrap")
        if a.start_at:                              # every teacher walks in at the same moment
            wait = a.start_at - time.time()
            if wait > 0:
                time.sleep(wait)
            out["sync_offset_s"] = round(time.time() - a.start_at, 2)
        out["started_at"] = time.time()
        login = s.step("sign-in", "POST", "/api/cloud/login", {"email": a.email, "password": a.password})
        if not login["ok"]:
            out["error"] = "sign-in failed"
            return _finish(out, a, proc, log)
        s.step("server-check", "POST", "/api/cloud/test")
        s.step("classes", "POST", "/api/cloud/classes")
        stud = s.step("server-students", "GET", "/api/messages/students")
        code = ""
        if stud["ok"] and isinstance(s.last, dict):
            for cl in s.last.get("classes", []):
                if cl.get("students"):
                    code = cl["students"][0]["code"]
                    break
        s.step("news", "GET", "/api/announcements")
        for room in classes:                        # the week's marks for each class, then send them to the server
            sheet = s.step(f"sheet {room['id']}", "GET", f"/api/grades?room={room['id']}&tri=1&week={a.week}")
            names = [x["name"] for x in (s.last or {}).get("students", [])] if sheet["ok"] else []
            rows = [{"name": name, "marks": {"behavior": 9, "attendance": 10, "classwork": 14, "homework": 15, "quiz": 18}} for name in names]
            s.step(f"marks-put {room['id']}", "PUT", "/api/grades", {"room_id": room["id"], "trimester": 1, "week": a.week, "rows": rows, "lms_max": 0})
        for room in classes:
            s.step(f"marks-upload {room['id']}", "POST", "/api/grades/upload", {"room_id": room["id"], "trimester": 1, "week": a.week}, timeout=180)
        if code:                                    # a conversation with one family, the way a teacher starts one
            got = s.step("thread", "POST", "/api/messages/start", {"kind": "parent_teacher", "student_code": code})
            tid = (s.last or {}).get("id", "") if got["ok"] else ""
            if tid:
                s.step("message-send", "POST", "/api/messages/send", {"thread_id": tid, "body": f"Test message from {a.email}"})
        s.step("unread", "GET", "/api/messages/unread")
        # the open program asks "anything new?" every few seconds; that is the load a school server really carries
        lat, fails, n, samples = [], 0, 0, []
        end = time.time() + a.poll_seconds
        while time.time() < end:
            t0 = time.time()
            status, got = 0, None
            if a.refresh_every:
                path, verb = "/api/messages/refresh", "POST"
            else:
                path, verb = ("/api/messages/unread", "GET") if n % 2 == 0 else ("/api/messages/refresh", "POST")
            try:
                status, got = s._call(verb, path, {} if verb == "POST" else None, timeout=60)
            except Exception as e:
                got = {"exception": f"{type(e).__name__}: {e}"}
                status = 0
            n += 1
            if not (200 <= status < 300):
                fails += 1
                if len(samples) < 5:
                    samples.append({"path": path, "status": status, "body": str(got)[:300]})
            lat.append(round((time.time() - t0) * 1000))
            time.sleep(max(0.0, a.poll_interval - (time.time() - t0)))
        out["polls"] = {"n": n, "failed": fails, "p50_ms": _percent(lat, 0.5), "p95_ms": _percent(lat, 0.95), "max_ms": max(lat) if lat else 0, "samples": samples}
        out["ok"] = all(x["ok"] for x in out["steps"])
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return _finish(out, a, proc, log)


def _finish(out: dict, a, proc, log) -> int:
    out["finished_at"] = time.time()
    if out.get("started_at"):
        out["duration_s"] = round(out["finished_at"] - out["started_at"], 1)
    out["failed_steps"] = [x["step"] for x in out["steps"] if not x["ok"]]
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
    if log is not None:
        log.close()
        p = Path(a.workdir) / "app.log"
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace")
            out["app_log_tail"] = text[-1500:]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"index": out["index"], "ok": out["ok"], "failed": out["failed_steps"], "duration_s": out.get("duration_s")}, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
