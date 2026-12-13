"""Run several teacher sessions at once on one machine and add up what happened.

Each shard (one GitHub job) starts its own school server, its own PostgreSQL and its own teacher sessions, then writes one summary:
who signed in, who finished the whole journey, where it broke and how slow each step was. Nothing is tuned to look good: a session
that fails is reported with the answer the program gave.

Run:  python3 scripts/ci/run_matrix.py --accounts accounts.json --shard 1 --shards 17 --per-shard 3 --server http://127.0.0.1:54321 --workdir /tmp/run --out /tmp/run
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _percent(values: list, p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


def _stats(server: str) -> dict:
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/ci/stats", timeout=20) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--accounts", required=True, help="the JSON printed by seed_school.py")
    ap.add_argument("--shard", type=int, default=1)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--per-shard", type=int, default=3)
    ap.add_argument("--server", required=True)
    ap.add_argument("--key", default="ci-publishable-key")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True, help="folder for the summary files")
    ap.add_argument("--start-in", type=float, default=25.0, help="seconds from now until every session signs in (they must start together)")
    ap.add_argument("--start-at", type=float, default=0.0, help="the same wall-clock moment for every shard (overrides --start-in)")
    ap.add_argument("--poll-seconds", type=float, default=60.0)
    ap.add_argument("--poll-interval", type=float, default=3.0)
    ap.add_argument("--refresh-every", action="store_true")
    a = ap.parse_args(argv)

    seeded = json.loads(Path(a.accounts).read_text(encoding="utf-8"))
    accounts = seeded["accounts"] if isinstance(seeded, dict) else seeded
    mine = accounts[(a.shard - 1) * a.per_shard:(a.shard - 1) * a.per_shard + a.per_shard]
    work = Path(a.workdir)
    out = Path(a.out)
    (work / "sessions").mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    start_at = a.start_at or (time.time() + a.start_in)

    before = _stats(a.server)
    procs = []
    for k, acc in enumerate(mine):
        index = (a.shard - 1) * a.per_shard + k + 1
        session_dir = work / "sessions" / f"s{index:03d}"
        session_dir.mkdir(parents=True, exist_ok=True)
        roster = session_dir / "roster.json"
        roster.write_text(json.dumps(acc["classes"], ensure_ascii=False), encoding="utf-8")
        args = [sys.executable, str(ROOT / "scripts" / "ci" / "session.py"), "--index", str(index), "--server", a.server, "--key", a.key,
                "--email", acc["email"], "--password", acc["password"], "--name", acc["name"], "--subject", acc["subject"],
                "--classes", ",".join(c["id"] for c in acc["classes"]), "--roster", str(roster),
                "--workdir", str(session_dir), "--out", str(session_dir / "session.json"),
                "--start-at", f"{start_at:.3f}", "--poll-seconds", str(a.poll_seconds),
                "--poll-interval", str(a.poll_interval)] + (["--refresh-every"] if a.refresh_every else [])
        procs.append((index, subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(ROOT))))
    print(f"shard {a.shard}: started {len(procs)} sessions, first server call at {time.strftime('%H:%M:%S', time.localtime(start_at))}", flush=True)

    results = []
    for index, proc in procs:
        try:
            text = proc.communicate(timeout=1800)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            proc.kill()
            text = "the session did not finish in 30 minutes"
        path = work / "sessions" / f"s{index:03d}" / "session.json"
        got = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"index": index, "ok": False, "steps": [], "error": text[-400:]}
        results.append(got)
    after = _stats(a.server)

    steps: dict = {}
    for r in results:
        for s in r.get("steps", []):
            name = s["step"].split(" ")[0]
            d = steps.setdefault(name, {"n": 0, "ok": 0, "ms": [], "errors": []})
            d["n"] += 1
            d["ms"].append(s.get("ms", 0))
            if s.get("ok"):
                d["ok"] += 1
            elif s.get("error") and len(d["errors"]) < 4:
                d["errors"].append(s["error"][:240])
    for d in steps.values():
        d["p50_ms"] = _percent(d["ms"], 0.5)
        d["p95_ms"] = _percent(d["ms"], 0.95)
        del d["ms"]

    polls = [r.get("polls", {}) for r in results if r.get("polls")]
    summary = {
        "shard": a.shard,
        "poll_interval_s": a.poll_interval,
        "refresh_every": bool(a.refresh_every),
        "shards": a.shards,
        "per_shard": a.per_shard,
        "sessions_planned": len(mine),
        "sessions_started": sum(1 for r in results if r.get("steps")),
        "sessions_signed_in": sum(1 for r in results if any(s["step"] == "sign-in" and s["ok"] for s in r.get("steps", []))),
        "sessions_finished_journey": sum(1 for r in results if r.get("ok")),
        "sync_offset_max_s": max([abs(r.get("sync_offset_s") or 0) for r in results] or [0]),
        "sessions_failed": [{"index": r["index"], "failed_steps": r.get("failed_steps"), "error": r.get("error")} for r in results if not r.get("ok")],
        "duration_s": {"min": min([r.get("duration_s") or 0 for r in results] or [0]), "max": max([r.get("duration_s") or 0 for r in results] or [0])},
        "steps": steps,
        "polls": {"sessions": len(polls), "requests": sum(p.get("n", 0) for p in polls), "failed": sum(p.get("failed", 0) for p in polls),
                  "p95_ms_max": max([p.get("p95_ms", 0) for p in polls] or [0]),
                  "samples": [s for p in polls for s in p.get("samples", [])][:6]},
        "backend": {"before": before, "after": after},
        "server_time": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out / f"shard-{a.shard:02d}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / f"shard-{a.shard:02d}-sessions.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"### shard {a.shard}: {summary['sessions_finished_journey']}/{len(mine)} teachers finished the whole journey",
             "", f"- signed in: {summary['sessions_signed_in']}/{len(mine)}",
             f"- backend requests: {after.get('requests')} ({after.get('failed')} refused), p95 {after.get('p95_ms')} ms, p99 {after.get('p99_ms')} ms"]
    for name, d in sorted(steps.items()):
        bad = d["n"] - d["ok"]
        lines.append(f"- `{name}`: {d['ok']}/{d['n']} ok, p50 {d['p50_ms']} ms, p95 {d['p95_ms']} ms" + (f" — {bad} failed: {d['errors'][0][:160]}" if bad else ""))
    if summary["sessions_failed"]:
        lines.append("")
        lines.append("failures:")
        for f in summary["sessions_failed"][:10]:
            lines.append(f"- session {f['index']}: {f.get('failed_steps')} {f.get('error') or ''}")
    print("\n".join(lines), flush=True)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
