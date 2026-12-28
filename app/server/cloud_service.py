"""Connection to the school's free Supabase server (Phase 12). Settings live in cloud.json in the data folder;
the password is never saved, only the refresh token."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import secrets
import re
import threading
from pathlib import Path
import time
import urllib.parse
import uuid
from datetime import date, datetime, timedelta, timezone

from ..core import paths
from ..core.cloud import Cloud, clean_url
from ..core.errors import AppError
from ..core.models import WEEKDAYS
from ..core.upload_check import SHARE_EXT, check_document, check_picture
from .grades_service import norm_name

def _small_jpeg(b64: str, side: int = 1280) -> bytes:
    """A picture from the teacher's computer, made small (free server space is limited)."""
    from PIL import Image
    try:
        raw = base64.b64decode(b64)
    except ValueError as e:
        raise AppError("image_unreadable", "This picture could not be read.", status=400) from e
    check_picture(raw)
    try:
        im = Image.open(io.BytesIO(raw))
        im = im.convert("RGB")
    except Exception as e:
        raise AppError("image_unreadable", "This picture could not be read.", status=400) from e
    im.thumbnail((side, side))
    out = io.BytesIO(); im.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


ROLES = ("admin", "it", "teacher", "parent", "none")

_LESSON_LOCK = threading.Lock()     # the lesson changes are sent one send at a time
_CLOUD_LOCK = threading.RLock()     # one connection object per program, one writer of the saved sign-in at a time


def _session_file():
    """The saved sign-in lives on THIS computer, not in the data folder: that folder may be synced, copied or restored from a backup, and a copied sign-in is a dead one (the server renews it every time)."""
    return paths.app_support_dir() / "session.json"


def _session_read() -> dict:
    try:
        d = json.loads(_session_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _lock_file(fh) -> None:
    """Hold the sign-in file for the moment it takes to read and rewrite it (Windows and Linux/macOS have different calls)."""
    if os.name == "nt":
        import msvcrt
        for _ in range(400):                      # up to ~4 s: the other program holds it for a few milliseconds
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.01)
        raise OSError("session.lock is held by another program")
    import fcntl
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)


def _unlock_file(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def _session_lock():
    """One program writes the sign-in file at a time. Every copy of the program on this computer (the app left open, a
    second data folder, a test run) rewrites the WHOLE file from what it read: without this lock the last writer silently
    drops the other one's entry, and that program is then signed out ("sign in to the school server first")."""
    fh = None
    try:
        fh = open(_session_file().with_name("session.lock"), "a+b")
        _lock_file(fh)
    except OSError:
        fh = None                                 # no lock file (read-only folder, file held by a scanner): carry on as before - one program is the normal case
    try:
        yield
    finally:
        if fh is not None:
            try:
                _unlock_file(fh)
            finally:
                fh.close()


def _session_write(d: dict) -> bool:
    """Atomic, and a busy file (antivirus, sync) is retried instead of losing the new token."""
    f = _session_file()
    tmp = f.with_name(f.name + ".tmp")
    for attempt in range(6):
        try:
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
            return True
        except OSError:
            time.sleep(0.15 * (attempt + 1))
    return False


def _cloud_log(name: str, detail: str = "") -> None:
    """A small log of sign-in events (no passwords, no tokens) so a lost sign-in can be explained: cloud.log next to startup.log."""
    try:
        f = paths.app_support_dir() / "cloud.log"
        if f.exists() and f.stat().st_size > 60000:
            f.write_text("".join(f.read_text(encoding="utf-8").splitlines(True)[-200:]), encoding="utf-8")
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {name} {detail}".rstrip() + "\n")
    except OSError:
        pass


def _typed_name(name: str, english: str) -> str:
    """The name as the school typed it. An English-only name gets a machine-made Arabic one (to_arabic): that one is never shown as if somebody typed it."""
    from ..core.translit import to_arabic
    return english if english and to_arabic(english) == name else name


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _client_id(v) -> str:
    """The id the window gives a form once, when it opens; every try of the same save carries it. Anything else is ignored and the save gets a fresh one."""
    v = str(v or "").lower()
    return v if _UUID.fullmatch(v) else str(uuid.uuid4())


def _outcome_unknown(e: AppError) -> bool:
    """True when the server may have done the work although we got an error: the answer never came back, or a gateway in front of it gave up half way (408, 502, 503, 504). A plain 500 is the database refusing: nothing was saved."""
    return e.code == "cloud_offline" or (e.code == "cloud_error" and int((e.details or {}).get("http") or 0) in (408, 502, 503, 504))


def save_once(c, table: str, row: dict) -> bool:
    """Saves a row that carries its own id. The same id again changes nothing new, so «try again» after a lost answer never makes a second row.
    If the answer is lost, one look says whether the row is there (then it IS saved: no error is shown for work that was done). False = could not tell."""
    try:
        c.upsert(table, [row], "id")
        return True
    except AppError as e:
        if not _outcome_unknown(e):
            raise
        try:
            if c.select(table, f"select=id&id=eq.{row['id']}&limit=1"):
                return True
        except AppError:
            pass
        raise


class CloudMixin:
    def _cloud_path(self):
        return self._need_store().root / "cloud.json"

    def _cloud_cfg(self) -> dict:
        d = self._need_store().read_json(self._cloud_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        # the school can ship its own address and public key inside the app (resources/school_server.json), so teachers type nothing
        base = {}
        f = paths.school_file("school_server.json")
        if f.is_file() and not d.get("detached"):      # «change school» (detached) must stay changed: the address shipped inside the app is not supplied again
            try:
                base = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:
                base = {}
        mine = _session_read().get(str(self._need_store().root))
        refresh = str(mine.get("refresh", "")) if isinstance(mine, dict) else str(d.get("refresh", ""))     # an older version kept it in this file: used once, then moved
        # when this computer's own file could not be written, the newest sign-in was kept here as a spare: the newer of the two wins (an old one would be refused by the server)
        if isinstance(mine, dict) and d.get("refresh") and int(d.get("refresh_at") or 0) >= int(mine.get("at") or 0):
            refresh = str(d["refresh"])
        role = str(d.get("role", ""))
        # IT has every power of the administration except the families' conversations: everywhere in the program it is "admin", and `it` marks the one place where that is not enough
        return {"url": str(d.get("url") or base.get("url") or ""), "key": str(d.get("key") or base.get("key") or ""), "email": str(d.get("email", "")),
                "school": str(d.get("school") or base.get("school") or "")[:60], "refresh": refresh, "uid": str(d.get("uid", "")), "role": "admin" if role == "it" else role, "it": role == "it",
                "mode": d.get("mode") if d.get("mode") in ("online", "offline") else "", "detached": bool(d.get("detached")), "identity": str(d.get("identity", ""))[:120]}

    def _cloud_save(self, cfg: dict) -> None:
        """The settings go to the data folder; the saved sign-in goes only to this computer's own file (written first: it is the one that must never be lost)."""
        with _CLOUD_LOCK, _session_lock():      # the file belongs to the whole computer: read it again under the lock, or the other program's sign-in is dropped
            cfg = dict(cfg)
            if cfg.pop("it", False) and cfg.get("role") == "admin":
                cfg["role"] = "it"                  # written back as it was given by the server
            refresh = str(cfg.pop("refresh", "") or "")
            key = str(self._need_store().root)
            all_ = _session_read()
            if all_.get(key, {}).get("refresh") != refresh or key not in all_:
                all_[key] = {"refresh": refresh, "at": int(time.time())}
                if not _session_write(all_):
                    _cloud_log("save-failed", "could not write session.json: keeping the new sign-in in the data folder as a spare")
                    cfg["refresh"], cfg["refresh_at"] = refresh, int(time.time())      # never go on with a token that is only in memory: the next start would find the old, refused one
            self._need_store().write_json(self._cloud_path(), cfg)

    def _cloud_client(self) -> Cloud:
        with _CLOUD_LOCK:                                     # two threads asking at the same moment must get the same object: two of them would fight over one refresh token
            cfg = self._cloud_cfg()
            c = getattr(self, "_cloud_live", None)
            root = str(self._need_store().root)
            if c is None or (c.url, c.key) != (cfg["url"], cfg["key"]) or getattr(self, "_cloud_live_root", root) != root:   # another data folder is another person's sign-in
                self._cloud_live_root = root
                c = self._cloud_live = Cloud(cfg["url"], cfg["key"], cfg["refresh"], on_refresh=self._cloud_keep_refresh, reload=lambda: self._cloud_cfg()["refresh"], on_dead=self._cloud_dead, on_event=_cloud_log)
            return c

    def _cloud_keep_refresh(self, token: str) -> None:
        """The server gives a new refresh token every time the old one is used. Keep the newest one, or the next start finds a dead one and asks for the password again.
        A failure to save must not break the request that is running: it is logged, and the next renewal tries again."""
        try:
            with _CLOUD_LOCK:
                cfg = self._cloud_cfg()
                if cfg["refresh"] != token:
                    cfg["refresh"] = token
                    self._cloud_save(cfg)
        except Exception as e:
            _cloud_log("save-failed", type(e).__name__)

    def _cloud_dead(self) -> None:
        """The saved sign-in is finished: the program says "not signed in" (and shows the sign-in form with the email filled), instead of pretending."""
        try:
            with _CLOUD_LOCK:
                cfg = self._cloud_cfg()
                if cfg["refresh"]:
                    cfg["refresh"] = ""
                    self._cloud_save(cfg)
        except Exception as e:
            _cloud_log("save-failed", type(e).__name__)

    def cloud_check(self) -> dict:
        """Asks the server once whether the saved sign-in still works (the top chip says "checking" until this answers)."""
        cfg = self._cloud_cfg()
        if cfg["refresh"] and cfg["url"] and cfg["key"]:
            try:
                self._cloud_client().ensure()
            except AppError as e:
                if e.code not in ("cloud_offline", "cloud_session_expired", "cloud_signed_out", "cloud_error", "cloud_rate_limited"):
                    raise
        return self.get_cloud()

    def get_cloud(self) -> dict:
        cfg = self._cloud_cfg()
        admin = cfg["role"] == "admin"
        # the address and key are the administration's business: teachers only ever see the school's name
        return {"url": cfg["url"] if admin or not cfg["key"] else "", "configured": bool(cfg["url"] and cfg["key"]), "host": urllib.parse.urlparse(cfg["url"]).netloc if cfg["url"] else "", "school": cfg["school"], "key_set": bool(cfg["key"]), "email": cfg["email"], "signed_in": bool(cfg["refresh"]), "uid": cfg["uid"], "role": cfg["role"], "it": bool(cfg.get("it")), "managed": self.school_managed(), "mode": cfg["mode"],
                "state": (getattr(getattr(self, "_cloud_live", None), "state", "") or "") if cfg["refresh"] else ""}

    def put_cloud(self, b: dict) -> dict:
        with _CLOUD_LOCK:                                   # read, change and save as one step: a renewal that lands in between must not be overwritten
            cfg = self._cloud_cfg()
            url = clean_url(str(b.get("url", cfg["url"])))
            key = str(b.get("key") or "").strip() or cfg["key"]
            if (url, key) != (cfg["url"], cfg["key"]):
                cfg.update(refresh="", role="")
                self._cloud_live = None
            cfg.update(url=url, key=key)
            if url and key:
                cfg["detached"] = False                     # a school was chosen again (a code, or the administration's own address)
            if "school" in b:
                cfg["school"] = " ".join(str(b["school"]).split())[:60]
            if b.get("mode") in ("online", "offline"):
                cfg["mode"] = b["mode"]
            self._cloud_save(cfg)
        return self.get_cloud()

    def cloud_code_make(self) -> dict:
        """The school code: the server address, the public key and the school's name in one short text the administration gives to teachers."""
        cfg = self._cloud_cfg()
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        raw = json.dumps({"n": cfg["school"], "u": cfg["url"], "k": cfg["key"]}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return {"code": "DLIS-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")}

    def cloud_join(self, b: dict) -> dict:
        code = "".join(str(b.get("code", "")).split())
        try:
            body = code.split("-", 1)[1] if code.upper().startswith("DLIS-") else code
            d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8"))
            url, key = clean_url(str(d["u"])), str(d["k"]).strip()
            if not key:
                raise ValueError("no key")
        except (ValueError, KeyError, IndexError, TypeError, AppError) as e:
            raise AppError("cloud_bad_code", "This school code is not right. Copy it again from the administration.", status=400) from e
        return self.put_cloud({"url": url, "key": key, "school": d.get("n", "")})

    def cloud_forget_school(self) -> dict:
        with _CLOUD_LOCK:
            cfg = self._cloud_cfg()
            cfg.update(url="", key="", school="", refresh="", role="", email="", mode="", detached=True)
            self._cloud_live = None
            self._cloud_save(cfg)
        self._hub().forget()
        return self.get_cloud()

    def cloud_login(self, b: dict) -> dict:
        email, password = str(b.get("email", "")).strip(), str(b.get("password", ""))
        if not email or not password:
            raise AppError("cloud_bad_login", "Type the email and the password.", status=400)
        c = self._cloud_client()
        c.sign_in(email, password)
        role = c.role()
        if role in ("parent", "student"):
            self._cloud_live = None
            raise AppError("cloud_parent_blocked", "This is the teachers' program. Parents and students use the portal.", status=403)
        with _CLOUD_LOCK:
            cfg = self._cloud_cfg()
            cfg.update(email=email, refresh=c.refresh, role=role, mode="online", uid=str((c.user or {}).get("id", "")), identity="")
            self._cloud_save(cfg)
        _cloud_log("signed-in", role)
        self.lesson_changes_retry()            # a change made while the computer was offline is sent now (a failure only goes to the log)
        self._sync_identity()                  # first: the classes below are linked under this name
        try:
            self.cloud_sync_classes()          # so parents and students can pick this teacher; a failure here never blocks the sign-in
        except Exception as e:
            _cloud_log("sync-classes-failed", type(e).__name__)      # said in cloud.log, so «parents cannot find me» can be explained later
        if role == "teacher":
            try:
                if not self._need_store().load_calendar().trimesters:       # a teacher with no school year yet gets the school's, so Today, Create and Grades open at once (nothing is replaced)
                    self.calendar_from_school()
            except Exception as e:                                          # not published yet / server slow: the page offers the button
                _cloud_log("calendar-pull-failed", type(e).__name__)
        return self.get_cloud()

    def calendar_publish(self) -> dict:
        """Administration (or IT) only: the school's official calendar goes to the school server as the CURRENT school year, so the parents' site and every device read the same one."""
        cfg = self._cloud_cfg()
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        from ..core.portal_calendar import build
        cal = build(local=self.get_calendar())          # what the administration has set here (terms and holidays), not only the file that ships with the app
        label = str(cal.get("year") or "")
        try:
            r = self._cloud_client().rpc("publish_school_year", {"p_label": label, "p_calendar": cal}) or {}
        except AppError as e:
            d = e.details or {}
            if d.get("http") == 404 and "publish_school_year" in f"{d.get('server_code', '')} {e.message}":
                raise AppError("server_not_updated", "The school server has not been updated for school years yet. Run schema.sql, then try again.", status=409) from e
            raise
        return {"label": label, "terms": int(r.get("terms") or 0), "holidays": int(r.get("holidays") or 0), "events": int(r.get("events") or 0)}

    def calendar_from_school(self) -> dict:
        """Take the school's published terms and holidays (the administration's) as this computer's calendar. The person's own notes on days stay."""
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"]):
            raise AppError("cloud_not_set", "This computer is not connected to a school.", status=409)
        rows = self._cloud_client().select("school_years", "select=label,calendar&is_current=eq.true&limit=1")
        cal = (rows[0].get("calendar") if rows else None) or {}
        app = cal.get("app") if isinstance(cal, dict) else None
        if not isinstance(app, dict) or not app.get("academic_year") or not app.get("trimesters"):
            raise AppError("calendar_not_published", "The administration has not published the calendar yet.", status=409)
        from ..core.models import Calendar
        from .service import _validate
        store = self._need_store()
        old = store.load_calendar()
        new = self._without_weekend_holidays(_validate(Calendar, {"academic_year": app["academic_year"], "trimesters": app["trimesters"],
                                                                  "holidays": app.get("holidays") or [], "events": [e.model_dump() for e in old.events]}))
        store.save_calendar(new)
        return {"label": new.academic_year, "terms": len(new.trimesters), "holidays": len(new.holidays)}

    # ------------------------------------------------------------------ "the administration changed something" notices
    _CHANGE_KINDS = ("timetable", "calendar", "students", "year_end", "grades", "school", "cover")

    def _changes_path(self):
        return self._need_store().root / "school_changes_seen.json"

    def _changes_seen(self, cfg: dict):
        """The last change number this teacher has dealt with, or None when this computer never looked (then the first look only sets the starting point, no notice)."""
        d = self._need_store().read_json(self._changes_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        mine = d.get(f"{cfg['url']}|{cfg['uid']}")
        return int(mine) if isinstance(mine, int) and not isinstance(mine, bool) else None

    def _changes_mark(self, cfg: dict, upto: int) -> None:
        store = self._need_store()
        d = store.read_json(self._changes_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        k = f"{cfg['url']}|{cfg['uid']}"
        d[k] = max(int(upto), int(d.get(k) or 0))
        store.write_json(self._changes_path(), d)
        self._covers_seen(cfg)

    def identity_locked(self) -> bool:
        """A teacher connected to a school has the name the administration gave the account (it is also what the class timetables and the school server match on): it is not typed and has no Ms/Mr."""
        cfg = self._cloud_cfg()
        return bool(cfg.get("identity") and self.school_managed())

    def _sync_identity(self) -> None:
        """Takes the account's name from the school server into the settings (name = the account's full name, no title). Never raises: a server that is down keeps what is here."""
        cfg = self._cloud_cfg()
        if not (self.school_managed() and cfg.get("role") == "teacher" and cfg.get("uid")):
            return
        try:
            rows = self._cloud_client().select("profiles", f"select=full_name&id=eq.{urllib.parse.quote(cfg['uid'], safe='')}")
        except AppError:
            return
        name = " ".join(str((rows or [{}])[0].get("full_name") or "").split())
        if not name:
            return
        store = self._need_store()
        st = store.load_settings()
        if st.teacher_name != name or st.title:
            store.save_settings(st.model_copy(update={"teacher_name": name, "title": ""}))
        if cfg.get("identity") != name:
            with _CLOUD_LOCK:
                cfg = self._cloud_cfg(); cfg["identity"] = name; self._cloud_save(cfg)

    def school_changes(self) -> dict:
        """What the administration changed since this teacher last looked: {"active", "kinds", "changes", "upto", "first"}. Only for a teacher who works WITH a school (signed in, online):
        anyone else gets active=false and nothing else. A server that is down, or not updated yet, is not an error here: the notice just is not there."""
        cfg = self._cloud_cfg()
        quiet = {"active": False, "kinds": [], "changes": 0, "upto": 0, "first": False}
        if not (self.school_managed() and cfg["role"] == "teacher" and cfg.get("uid")):
            return quiet
        if not getattr(self, "_identity_done", False):         # once per run: a renamed account follows
            self._identity_done = True
            self._sync_identity()
        seen = self._changes_seen(cfg)
        first = seen is None            # this computer never looked: it cannot know whether its copy is the school's current one, so it is offered the school's data once (a closed year or a new timetable)
        try:
            rows = self._cloud_client().select("school_changes", f"select=id,kind&id=gt.{seen or 0}&order=id&limit=1000")
        except AppError:
            return quiet
        if first:
            rows = [r for r in rows if r.get("kind") != "students"]      # a list of names changing is only information: not worth a notice on a new computer
        # Every teacher's page sees that SOME cover was written, so the notice is not taken from those rows: the teacher's own cover lessons are taken (they also feed his Today page)
        # and the notice says so only when one of them is new to him.
        upto = max((int(r["id"]) for r in rows), default=seen or 0)       # (a new cover is a new number too, so a notice hidden by «later» comes back for it)
        rows = [r for r in rows if r.get("kind") != "cover"]
        kinds = sorted({r["kind"] for r in rows if r.get("kind") in self._CHANGE_KINDS}, key=self._CHANGE_KINDS.index)
        if self._covers_refresh(cfg):
            kinds.append("cover")
        return {"active": True, "kinds": kinds, "changes": len(rows), "upto": upto, "first": first}

    def school_changes_seen(self, upto) -> dict:
        """The teacher dismissed the notice ("later" does NOT call this; "not now, I have seen it" does)."""
        cfg = self._cloud_cfg()
        if not isinstance(upto, int) or isinstance(upto, bool) or upto < 0:
            raise AppError("bad_request", "upto must be a number.", status=400)
        self._changes_mark(cfg, upto)
        return {"ok": True}

    def school_changes_apply(self, upto) -> dict:
        """"Update now": take the school's timetable and calendar if they changed; the other kinds (students, year end) are only information. The notice is cleared only when it worked."""
        cfg = self._cloud_cfg()
        now = self.school_changes()
        if not now["active"]:
            raise AppError("cloud_not_set", "This computer is not working with a school.", status=409)
        if not isinstance(upto, int) or isinstance(upto, bool) or upto < 0:
            upto = now["upto"]
        out: dict = {"timetable": None, "calendar": None, "grades": None}
        if "timetable" in now["kinds"] or "year_end" in now["kinds"]:      # a closed year makes the old local timetable last year's: the school's one replaces it
            out["timetable"] = self.timetable_from_school(True)
        if ("grades" in now["kinds"] or "school" in now["kinds"]) and not out["timetable"]:      # (taking the timetable takes them too)
            out["grades"] = self.grade_settings_from_school()
        if "calendar" in now["kinds"]:
            try:
                out["calendar"] = self.calendar_from_school()
            except AppError as e:
                if e.code != "calendar_not_published":
                    raise
        self._changes_mark(cfg, min(upto, now["upto"]) if now["upto"] else upto)
        return out

    def cloud_sync_classes(self) -> dict:
        """Tell the school server which classes this teacher teaches (class and subject only, no student names), so the families can write to the right teacher."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin") or not cfg.get("uid"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        if cfg["role"] == "teacher" and cfg.get("url") and cfg.get("key") and cfg.get("mode") == "online":
            # The administration changed the timetable (or closed the year) and this computer has not taken it yet: its own copy is LAST year's. Pushing it would link the teacher
            # to classes that are no longer theirs, so nothing is pushed until the teacher has taken the school's timetable (the notice offers it).
            if {"timetable", "year_end"} & set(self.school_changes()["kinds"]):
                return {"classes": 0, "added": 0, "skipped": [], "held": True}
        store = self._need_store()
        tt = store.load_timetable()
        rooms = {r for day in tt.grid.values() for r in day.values() if r}
        for o in tt.overrides.values():
            rooms |= {e.get("room_id") for e in o.get("extra", []) if e.get("room_id")}
        known = {r.id for r in store.load_structure().rooms}
        rooms &= known
        st = store.load_settings()
        uid, c = cfg["uid"], self._cloud_client()
        subject = (st.subject or "").strip()
        mine = {(r, subject) for r in rooms}
        if cfg["role"] == "admin":                                          # the administration may link itself to anything
            c.upsert("teacher_classes", [{"teacher_id": uid, "class_id": r, "subject": sub, "teacher_name": st.teacher_name} for r, sub in sorted(mine) if sub], "teacher_id,class_id,subject")
            return {"classes": len(mine), "added": len(mine), "skipped": []}
        if not subject:                                                     # a link with an empty subject would be a second row for the same teacher and class
            return {"classes": 0, "added": 0, "skipped": [], "no_subject": True}
        # A teacher only ADDS the links the school's class timetable allows (the server checks the name on the lessons). Nothing is ever removed from here:
        # an empty or half-filled local timetable must not unlink the teacher from the families (the administration unlinks).
        have = {(r["class_id"], r["subject"]) for r in c.select("teacher_classes", f"select=class_id,subject&teacher_id=eq.{uid}")}
        added, skipped = 0, []
        for room, sub in sorted(mine - have):
            try:
                c.insert("teacher_classes", {"teacher_id": uid, "class_id": room, "subject": sub, "teacher_name": st.teacher_name})
                added += 1
            except AppError as e:
                if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                    raise
                skipped.append(room)                                        # not a class of this teacher in the school's timetable
        return {"classes": len(have) + added, "added": added, "skipped": skipped}

    # ---- today's lesson changes (cancel / move / cover) go to the school server, so the families see them on the class timetable
    def _lesson_pending_path(self):
        return self._need_store().root / "lesson_changes_pending.json"

    def _lesson_change_rows(self, iso: str) -> list[dict]:
        """What this teacher changed on this day, as rows for the server: the classes' point of view (class, period, what happened)."""
        store = self._need_store()
        tt = store.load_timetable()
        ov = tt.overrides.get(iso) or {}
        st = store.load_settings()
        grid_day = tt.grid.get(WEEKDAYS[date.fromisoformat(iso).weekday()], {}) or {}
        rows: dict[tuple, dict] = {}
        for p in ov.get("cancel", []):
            room = str(grid_day.get(str(p), "") or "")
            if room:
                rows[(room, str(p), "cancelled")] = {"day": iso, "class_id": room, "period": str(p), "kind": "cancelled"}
        for e in ov.get("extra", []):
            room, per = str(e.get("room_id", "") or ""), str(e.get("period", "") or "")
            if room and per:
                kind = "moved" if e.get("kind") == "moved" else "cover"
                rows[(room, per, kind)] = {"day": iso, "class_id": room, "period": per, "kind": kind, "from_period": str(e.get("from", "") or ""),
                                           "subject": (st.subject or "")[:60], "teacher_name": (st.teacher_name or "")[:80], "note": str(e.get("note", "") or "")[:80]}
        return list(rows.values())

    def lesson_changes_push(self, iso: str = "") -> dict:
        """Make the server's rows for this day exactly what the timetable says now (all of them replaced, so undoing a change removes it there too).
        Never raises: a failure is written to the cloud log and remembered, and the next sign-in or change sends it again."""
        iso = iso or date.today().isoformat()
        try:
            cfg = self._cloud_cfg()
            if cfg["role"] not in ("teacher", "admin") or not (cfg["refresh"] and cfg["uid"] and cfg["url"] and cfg["key"]):
                return {"sent": False, "reason": "not_signed_in"}
            with _LESSON_LOCK:
                rows = self._lesson_change_rows(iso)                 # looked at inside the lock: the newest state wins when two changes come close together
                c, uid = self._cloud_client(), urllib.parse.quote(cfg["uid"], safe="")
                old = (date.fromisoformat(iso) - timedelta(days=2)).isoformat()
                c.delete("lesson_changes", f"teacher_id=eq.{uid}&or=(day.eq.{iso},day.lt.{old})")      # this day, and anything older than the server accepts
                refused = 0
                for r in rows:
                    try:
                        c.upsert("lesson_changes", [r], "teacher_id,day,class_id,period,kind")
                    except AppError as e:
                        if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out", "cloud_rate_limited", "cloud_error"):
                            raise
                        refused += 1                                 # a class the server does not accept from this teacher: the others still go
                with contextlib.suppress(OSError):
                    self._lesson_pending_path().unlink()
            return {"sent": True, "rows": len(rows) - refused, "refused": refused}
        except AppError as e:
            _cloud_log("lesson-changes-failed", e.code)
        except Exception as e:
            _cloud_log("lesson-changes-failed", type(e).__name__)
        with contextlib.suppress(OSError, AppError):
            self._need_store().write_json(self._lesson_pending_path(), {"day": iso})
        return {"sent": False, "reason": "failed"}

    def lesson_changes_after_change(self, iso: str) -> None:
        """Called after every change of today's lessons: sent in the background (a slow or missing internet must not hold the screen)."""
        try:
            cfg = self._cloud_cfg()
        except AppError:
            return
        if cfg["role"] in ("teacher", "admin") and cfg["refresh"] and cfg["uid"]:
            threading.Thread(target=self.lesson_changes_push, args=(iso,), daemon=True).start()

    def lesson_changes_retry(self) -> None:
        try:
            pend = self._need_store().read_json(self._lesson_pending_path(), {}) or {}
        except AppError:
            return
        day = str(pend.get("day", ""))
        if day == date.today().isoformat():
            self.lesson_changes_push(day)
        elif day:
            with contextlib.suppress(OSError):
                self._lesson_pending_path().unlink()                  # an older day: the server no longer takes it

    def cloud_logout(self) -> dict:
        with _CLOUD_LOCK:
            cfg = self._cloud_cfg()
            cfg.update(refresh="", role="", mode="offline")
            self._cloud_save(cfg)
            self._cloud_live = None
        _cloud_log("signed-out")
        self._hub().forget()                   # the messages of this account do not stay on the computer
        return self.get_cloud()

    def cloud_test(self) -> dict:
        """Is the server reachable and are the school's tables there? (signed-in teachers/admins only see rows)"""
        c = self._cloud_client()
        role = c.role()
        tables = {}
        for t in ("announcements", "students", "grades", "publications", "week_plans"):
            c.select(t, "select=*&limit=1")
            tables[t] = True
        with _CLOUD_LOCK:
            cfg = self._cloud_cfg()
            cfg["role"] = role
            cfg["refresh"] = c.refresh or cfg["refresh"]
            self._cloud_save(cfg)
        return {"ok": True, "role": role, "tables": tables}

    def cloud_backup(self) -> dict:
        """Administration only: the whole school server in one zip, next to the app's own backups. The zip is read back and checked before it is called done
        (`verified`); `complete` is True only when the server's own counts agree with what was saved and nothing changed while it ran."""
        from ..core import server_backup
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration account can back up the school server.", status=403)
        c = self._cloud_client()
        store = self._need_store()
        out = store.backup_root() / f"Server_Backup_{datetime.now():%Y-%m-%d_%H%M%S}.zip"
        r = server_backup.take(c, out, school=str(self._cloud_cfg().get("school") or ""), app="DLIS Teacher Assistant")
        if not r["verified"]:
            raise AppError("backup_not_verified", "The backup was written but did not pass its own check, so it must not be trusted: " + "; ".join(r["problems"][:3]), status=500, path=r["path"])
        return r

    def cloud_backup_check(self, b: dict) -> dict:
        """Check a backup zip that is already on this computer (the same check the backup does after writing)."""
        from ..core import server_backup
        path = Path(str(b.get("path") or "")).resolve()
        if not path.is_file() or path.suffix.lower() != ".zip" or self._need_store().backup_root().resolve() not in path.parents:
            raise AppError("bad_path", "Pick a backup zip from the app's backup folder.", status=400)
        return server_backup.verify(path)

    # ------------------------------------------------------------ announcements (only the administration writes them)
    _ANN_OLD = "id,title,body,audience,starts_on,ends_on,created_at,image_path"
    _ANN_SIDES = (("image_path", "image", "remove_image"), ("image_path_en", "image_en", "remove_image_en"))     # (column, picture sent, "remove it" sent): Arabic side, English side

    def _announcement_rows(self, c) -> list:
        order = "&order=starts_on.desc,created_at.desc&limit=100"
        tries = (f"{self._ANN_OLD},title_en,body_en,image_path_en,on_website", f"{self._ANN_OLD},title_en,body_en,image_path_en", self._ANN_OLD)   # newest server first, then older ones (schema.sql not run yet)
        for i, cols in enumerate(tries):
            try:
                return c.select("announcements", f"select={cols}{order}")
            except AppError as e:
                if i == len(tries) - 1 or not self._server_lacks_column(e, "title_en", "on_website"):
                    raise                                                            # a broken server must reach the teacher, not look like "this school has no English"
        return []

    @staticmethod
    def _server_lacks_column(e: AppError, *columns: str) -> bool:
        """True only when the server answered "there is no such column" about one of these columns: an older schema.sql, which is a real state we must live with.
        A 500, a timeout, a refused sign-in or a permission error is NOT that: those must be shown, or the teacher quietly loses the English side of the news."""
        d = e.details or {}
        text = f"{d.get('server_code', '')} {e.message}".lower()
        return d.get("http") == 400 and any(c in text for c in columns) and any(k in text for k in ("42703", "does not exist", "could not find", "pgrst204"))

    def _server_has_no_english(self, e: AppError) -> bool:
        return self._server_lacks_column(e, "title_en")

    def list_announcements(self) -> dict:
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"] and cfg["refresh"]):
            return {"connected": False, "role": "", "items": []}
        try:
            rows = self._announcement_rows(self._cloud_client())
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_error", "cloud_signed_out", "cloud_bad_login", "cloud_session_expired"):
                return {"connected": False, "role": cfg["role"], "items": [], "problem": e.code}
            raise
        today = date.today().isoformat()
        base = f"{cfg['url']}/storage/v1/object/public/announce/"
        for r in rows:
            r.setdefault("title_en", ""); r.setdefault("body_en", ""); r.setdefault("image_path_en", ""); r["on_website"] = bool(r.get("on_website"))
            r["image_url"] = base + r["image_path"] if r.get("image_path") else ""
            r["image_url_en"] = base + r["image_path_en"] if r.get("image_path_en") else ""
            r["active"] = (r.get("starts_on") or "") <= today and (not r.get("ends_on") or r["ends_on"] >= today)
        return {"connected": True, "role": cfg["role"], "items": rows}

    def _announcement_row(self, b: dict, partial: bool) -> dict:
        row = {}
        for k, n in (("title", 120), ("title_en", 120)):
            if not partial or k in b:
                row[k] = " ".join(str(b.get(k, "")).split())[:n]
        for k in ("body", "body_en"):
            if not partial or k in b:
                row[k] = str(b.get(k, "")).strip()[:2000]
        if not partial and not (row["title"] or row["title_en"]):
            raise AppError("bad_value", "Write a title for the announcement (Arabic, English or both).", status=400)
        if not partial or "audience" in b:
            if b.get("audience") not in ("staff", "parents", "all"):
                raise AppError("bad_value", "Choose who the announcement is for.", status=400)
            row["audience"] = b["audience"]
            if b["audience"] != "all":
                row["on_website"] = False      # the public page only ever shows what is for everyone: a notice for parents or staff is taken off it
        if "on_website" in b and row.get("audience", "all" if partial else b.get("audience")) == "all":
            row["on_website"] = b["on_website"] is True
        for k in ("starts_on", "ends_on"):
            if partial and k not in b:
                continue
            v = str(b.get(k) or "")
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise AppError("bad_value", "The date is not right.", status=400)
            if v:
                row[k] = v
            elif partial and k == "ends_on":
                row[k] = None      # the end date was cleared
        if row.get("ends_on") and row.get("starts_on") and row["ends_on"] < row["starts_on"]:
            raise AppError("bad_value", "The end date is before the start date.", status=400)
        return row

    def _announcement_pictures(self, c, b: dict, row: dict, old: dict, uploaded: list) -> list:
        """Uploads the new pictures (Arabic side / English side) into `row` and returns the old picture files that are no longer used.
        Every file put in storage is also added to `uploaded`, so the caller can take it back out if the announcement itself is then refused."""
        gone = []
        for col, key, remove in self._ANN_SIDES:
            img = b.get(key)
            if isinstance(img, dict) and img.get("data_b64"):
                row[col] = f"{uuid.uuid4().hex}.jpg"
                c.upload("announce", row[col], _small_jpeg(img["data_b64"]), "image/jpeg")
                uploaded.append(row[col])
            elif b.get(remove):
                row[col] = ""
            if old.get(col) and col in row and row[col] != old[col]:
                gone.append(old[col])
        return gone

    @staticmethod
    def _take_back(c, uploaded: list) -> None:
        for path in uploaded:
            try:
                c.remove_object("announce", path)
            except AppError:
                pass                                   # the original error is the one that matters

    _ENGLISH_COLS = ("title_en", "body_en", "image_path_en")

    def _write_announcement(self, c, row: dict, write) -> None:
        """Runs the insert/update. A server that has not had schema.sql run yet lacks the English columns and/or the website tick: an announcement that does not
        use them is still saved (without them); one that does cannot be, and says why instead of failing with a database error."""
        cur = dict(row)
        for _ in range(3):
            try:
                write(cur)
                return
            except AppError as e:
                if self._server_lacks_column(e, "on_website"):
                    if cur.get("on_website"):
                        raise AppError("server_not_updated", "The school server has not been updated for website news yet. Run schema.sql, then try again.", status=409) from e
                    cur.pop("on_website", None)
                elif self._server_has_no_english(e):
                    if any(cur.get(k) for k in self._ENGLISH_COLS):
                        raise AppError("server_not_updated", "The school server has not been updated for English announcements yet. Run schema.sql, then try again.", status=409) from e
                    cur = {k: v for k, v in cur.items() if k not in self._ENGLISH_COLS}
                else:
                    raise
        raise AppError("cloud_error", "The school server did not accept the announcement.", status=502)

    @staticmethod
    def _after_save(read) -> dict:
        """The fresh list that goes back after a save. The save already worked, so a list that cannot be read now (no internet again, a hiccup) is NOT an error:
        the caller gets an empty list and the page reads it again by itself."""
        try:
            return read()
        except AppError:
            return {"connected": True, "items": [], "problem": "list_unreadable"}

    def post_announcement(self, b: dict) -> dict:
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can post announcements.", status=403)
        row = self._announcement_row(b, False)
        row["id"] = _client_id(b.get("client_id"))      # the form's own id: posting again after a lost answer finds the same announcement, it does not add another
        c = self._cloud_client()
        uploaded: list = []
        try:
            self._announcement_pictures(c, b, row, {}, uploaded)
            self._write_announcement(c, row, lambda r: save_once(c, "announcements", r))
        except AppError as e:
            if not _outcome_unknown(e):
                self._take_back(c, uploaded)           # a picture must not stay in a public bucket for an announcement that was never saved
            raise                                      # (when we cannot tell whether it landed, the pictures stay: a saved announcement must not lose its picture)
        return {**self._after_save(self.list_announcements), "saved": row["id"]}

    def _old_announcement(self, c, aid: str) -> dict:
        cols = "image_path,image_path_en,title,title_en"
        try:
            return next(iter(c.select("announcements", f"select={cols}&id=eq.{aid}")), {})
        except AppError as e:
            if not self._server_has_no_english(e):
                raise
            plain = ",".join(x for x in cols.split(",") if x not in self._ENGLISH_COLS)      # an older schema.sql: the Arabic side only
            return next(iter(c.select("announcements", f"select={plain}&id=eq.{aid}")), {})

    def update_announcement(self, aid: str, b: dict) -> dict:
        """Change an announcement that is already out. A new picture replaces the old one on its side; remove_image / remove_image_en drop one."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can change announcements.", status=403)
        if not re.fullmatch(r"[0-9a-f-]{36}", aid):
            raise AppError("bad_value", "Unknown announcement.", status=400)
        row = self._announcement_row(b, True)
        c = self._cloud_client()
        old = self._old_announcement(c, aid)
        if not ({**old, **row}.get("title") or {**old, **row}.get("title_en")):
            raise AppError("bad_value", "Write a title for the announcement (Arabic, English or both).", status=400)
        uploaded: list = []
        try:
            gone = self._announcement_pictures(c, b, row, old, uploaded)
            if row:
                self._write_announcement(c, row, lambda r: c.update("announcements", f"id=eq.{aid}", r) if r else None)
        except AppError:
            self._take_back(c, uploaded)
            raise
        for path in gone:
            c.remove_object("announce", path)
        return self.list_announcements()

    def delete_announcement(self, aid: str) -> dict:
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can delete announcements.", status=403)
        if not re.fullmatch(r"[0-9a-f-]{36}", aid):
            raise AppError("bad_value", "Unknown announcement.", status=400)
        c = self._cloud_client()
        try:
            rows = c.select("announcements", f"select=image_path,image_path_en&id=eq.{aid}")
        except AppError as e:
            if not self._server_has_no_english(e):
                raise
            rows = c.select("announcements", f"select=image_path&id=eq.{aid}")
        for r in rows:
            for col in ("image_path", "image_path_en"):
                if r.get(col):
                    c.remove_object("announce", r[col])
        c.delete("announcements", f"id=eq.{aid}")
        return self.list_announcements()

    # ------------------------------------------------------------ files and links for parents (only after the teacher approves)
    KINDS = ("presentation", "quiz", "revision", "link", "other", "message")

    def list_publications(self) -> dict:
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"] and cfg["refresh"]):
            return {"connected": False, "role": "", "items": []}
        try:
            rows = self._cloud_client().select("publications", "select=id,class_id,kind,title,url,file_path,approved,visible_from,visible_until,created_at,note,trimester,week,body&order=created_at.desc&limit=500")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_error", "cloud_signed_out", "cloud_bad_login", "cloud_session_expired"):
                return {"connected": False, "role": cfg["role"], "items": [], "problem": e.code}
            raise
        return {"connected": True, "role": cfg["role"], "items": rows}

    def _need_staff(self):
        if self._cloud_cfg()["role"] not in ("admin", "teacher"):
            raise AppError("cloud_staff_only", "Only teachers and the administration can do this.", status=403)

    def _stamp(self, v, end=False):
        v = str(v or "")
        if not v:
            return None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise AppError("bad_value", "The date is not right.", status=400)
        clock = "23:59:59" if end else "00:00:00"
        mode = self._need_store().load_settings().summer_time       # Egypt does not always move its clock: the teacher says which (auto = follow the time-zone rules)
        if mode == "off":
            return f"{v}T{clock}+02:00"
        if mode == "on":
            return f"{v}T{clock}+03:00"
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            return datetime.fromisoformat(f"{v}T{clock}").replace(tzinfo=ZoneInfo("Africa/Cairo")).isoformat()
        except Exception:                                 # no time-zone data on this computer: the winter offset
            return f"{v}T{clock}+02:00"

    @staticmethod
    def _week_columns(b: dict) -> dict:
        """The week a file belongs to and the teacher's note about it (what is in it, how far we got), shown to students next to the file."""
        out = {}
        if "note" in b:
            out["note"] = " ".join(str(b.get("note") or "").split())[:300]
        if "week" in b or "trimester" in b:
            t, w = b.get("trimester"), b.get("week")
            ok = isinstance(t, int) and isinstance(w, int) and 0 <= t <= 2 and 1 <= w <= 60
            out["trimester"], out["week"] = (t, w) if ok else (None, None)
        return out

    def add_publication(self, b: dict) -> dict:
        """Put a file, a link or a short message where the students of a class (or of several classes: class_ids) can see it.
        One file is uploaded once and shared by the items of all the classes."""
        self._need_staff()
        ids = [str(x) for x in (b.get("class_ids") or [b.get("class_id", "")])]
        if not ids or len(ids) > 40 or not all(re.fullmatch(r"[a-z0-9_-]{1,40}", x) for x in ids):
            raise AppError("bad_value", "Choose the class.", status=400)
        kind = b.get("kind")
        title = " ".join(str(b.get("title", "")).split())[:120]
        if kind not in self.KINDS or not title:
            raise AppError("bad_value", "Write a title and choose the kind.", status=400)
        base = {"kind": kind, "title": title, "approved": bool(b.get("approved")),
                "visible_from": self._stamp(b.get("visible_from")), "visible_until": self._stamp(b.get("visible_until"), True),
                **self._week_columns(b)}
        if kind == "quiz" and not base["visible_from"]:
            raise AppError("quiz_needs_date", "A quiz must have a date to show from (after it ends).", status=400)
        c = self._cloud_client()
        f = b.get("file")
        path = ""
        if kind == "message":
            body = "\n".join(" ".join(x.split()) for x in str(b.get("body", "")).strip().splitlines())[:600].strip()
            if not body:
                raise AppError("bad_value", "Write the message.", status=400)
            base["body"] = body
        elif isinstance(f, dict) and f.get("data_b64"):
            try:
                raw = base64.b64decode(f["data_b64"])
            except ValueError as e:
                raise AppError("file_unreadable", status=400) from e
            if len(raw) > 15 * 1024 * 1024:
                raise AppError("file_too_big", "The file is bigger than 15 MB. Share a link instead.", status=400)
            if not str(f.get("filename") or "").lower().endswith(SHARE_EXT):       # families open these: a page, a script or a program is not one of them
                raise AppError("bad_value", "Share a Word, PowerPoint, Excel, PDF, text or picture file.", status=400)
            check_document(str(f.get("filename") or ""), raw)
            if str(f.get("filename") or "").lower().endswith((".png", ".jpg", ".jpeg")):
                check_picture(raw)                                                  # a picture is believed only when it opens as one
            name = re.sub(r"[^A-Za-z0-9._-]", "_", str(f.get("filename") or "file"))[-60:]
            path = f"{ids[0]}/{uuid.uuid4().hex[:10]}-{name}"
            c.upload("files", path, raw, "application/octet-stream")
            base["file_path"] = path
        else:
            link = str(b.get("url", "")).strip()
            if not re.fullmatch(r"https?://\S{3,500}", link):
                raise AppError("bad_value", "Add a file or a link that starts with https://", status=400)
            base["url"] = link
        mine = _client_id(b.get("client_id"))
        made = {}
        for cid in ids:     # one id per class, worked out from the form's id: a second try meets the rows it already made instead of adding more
            rid = str(uuid.uuid5(uuid.UUID(mine), cid))
            save_once(c, "publications", {"id": rid, "class_id": cid, **base})
            made[cid] = rid
        return {**self._after_save(self.list_publications), "ids": made}      # what was made is told here, not found again by reading the whole list (that read can fail after the save worked)

    def set_publication(self, pid: str, b: dict) -> dict:
        self._need_staff()
        if not re.fullmatch(r"[0-9a-f-]{36}", pid):
            raise AppError("bad_value", "Unknown item.", status=400)
        row = {}
        if "approved" in b:
            row["approved"] = bool(b["approved"])
        if "visible_from" in b:
            row["visible_from"] = self._stamp(b["visible_from"])
        if "visible_until" in b:
            row["visible_until"] = self._stamp(b["visible_until"], True)
        if "body" in b:
            row["body"] = "\n".join(" ".join(x.split()) for x in str(b["body"]).strip().splitlines())[:600].strip()
        if "title" in b:
            row["title"] = " ".join(str(b["title"]).split())[:120]
        row.update(self._week_columns(b))
        if row:
            self._cloud_client().update("publications", f"id=eq.{pid}", row)
        return self.list_publications()

    def delete_publication(self, pid: str) -> dict:
        self._need_staff()
        if not re.fullmatch(r"[0-9a-f-]{36}", pid):
            raise AppError("bad_value", "Unknown item.", status=400)
        c = self._cloud_client()
        rows = c.select("publications", f"select=file_path&id=eq.{pid}")
        c.delete("publications", f"id=eq.{pid}")
        for r in rows:   # the same uploaded file may serve the other classes of the grade: it goes only with its last item
            path = r.get("file_path")
            if path and not c.select("publications", f"select=id&file_path=eq.{urllib.parse.quote(path)}&limit=1"):
                c.remove_object("files", path)
        return self.list_publications()

    # ------------------------------------------------------------ activation codes: one per student, printed for the parent
    _CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    def _codes_path(self):
        return self._need_store().root / "cloud_students.json"

    def _new_activation(self, taken: set) -> str:
        while True:
            c = "".join(secrets.choice(self._CODE_CHARS) for _ in range(8))
            if c not in taken:
                return c

    def codes_status(self) -> dict:
        d = self._need_store().read_json(self._codes_path(), {}) or {}
        return {"students": len(d), "role": self._cloud_cfg()["role"]}

    def prepare_codes(self) -> dict:
        """Give every student a code for the parents (and, from Grade 1, a second one for the student's own login), save the students on the school server, and make the sheet to print."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        store = self._need_store()
        c = self._cloud_client()
        mapping = store.read_json(self._codes_path(), {}) or {}
        taken = {v["activation"] for v in mapping.values()} | {v["student_activation"] for v in mapping.values() if v.get("student_activation")}
        on_server: dict = {}
        structure = store.load_structure()
        new_students, new_codes, sheet, everyone, filled, reused, moved = [], [], [], [], set(), 0, []
        lists = {room.id: self.get_students(room.id) for room in structure.rooms}
        # A student who changed class: the name is in a class list now that this computer has no code for, and the code this computer made for the same name in ANOTHER class is
        # no longer in any list. That is the same child: the record, the code, the family's link and the marks move with them (nothing new is made). Only when it is clear (exactly one).
        now_in = {f"{rid}|{n}" for rid, g in lists.items() for n in g["names"]}
        left: dict = {}
        for k in mapping:
            if k not in now_in and "|" in k:
                left.setdefault(norm_name(k.split("|", 1)[1]), []).append(k)
        for room in structure.rooms:
            got = lists[room.id]
            names = got["names"]
            has_login = not room.grade_id.startswith("kg")             # KG children are too young: their parents' account is enough
            rows = []
            for i, name in enumerate(names):
                key = f"{room.id}|{name}"
                english = (got["english"][i] if i < len(got["english"]) else "") or (got["auto"][i] if i < len(got["auto"]) else "")
                if key not in mapping:
                    gone_from = [k for k in left.get(norm_name(name), []) if k in mapping and k.split("|", 1)[0] != room.id]
                    if len(gone_from) == 1 and sum(1 for k in now_in if k not in mapping and norm_name(k.split("|", 1)[1]) == norm_name(name)) == 1:
                        mapping[key] = mapping.pop(gone_from[0])                      # the same record: the upsert of "everyone" below writes the new class on it
                        moved.append({"name": name, "from": gone_from[0].split("|", 1)[0], "to": room.id})
                if key not in mapping:
                    if room.id not in on_server:
                        on_server[room.id] = self._server_students(c, room.id)
                    typed = _typed_name(name, got["english"][i] if i < len(got["english"]) else "")
                    old = on_server[room.id].get(norm_name(typed)) or on_server[room.id].get(norm_name(name))
                    if old:                                  # this computer has no code for the student, but the server already has them (a reinstall, or another computer): the same student keeps the same code
                        mapping[key] = {"student": old["code"], "activation": old.get("parent") or "", "student_activation": old.get("student", "")}
                        taken |= {x for x in (mapping[key]["activation"], mapping[key]["student_activation"]) if x}
                        if not mapping[key]["activation"]:
                            act = self._new_activation(taken); taken.add(act)
                            mapping[key]["activation"] = act
                            new_codes.append({"code": act, "student_code": old["code"], "kind": "parent", "max_uses": 2})
                        reused += 1
                    else:
                        act = self._new_activation(taken); taken.add(act)
                        mapping[key] = {"student": "s" + secrets.token_hex(5), "activation": act}
                        new_students.append({"code": mapping[key]["student"], "class_id": room.id, "grade_id": room.grade_id, "display_name": name})
                        new_codes.append({"code": act, "student_code": mapping[key]["student"], "kind": "parent", "max_uses": 2})
                if has_login and not mapping[key].get("student_activation"):
                    sact = self._new_activation(taken); taken.add(sact)
                    mapping[key]["student_activation"] = sact
                    new_codes.append({"code": sact, "student_code": mapping[key]["student"], "kind": "student", "max_uses": 1})
                rows.append((name, mapping[key]["activation"], mapping[key].get("student_activation", "")))
                everyone.append({"code": mapping[key]["student"], "class_id": room.id, "grade_id": room.grade_id, "display_name": _typed_name(name, got["english"][i] if i < len(got["english"]) else ""), "display_name_en": english, "archived_at": None})      # None: a student who is in the list again is brought back from the archive
            if rows:
                sheet.append((room, rows))
                filled.add(room.id)
        if everyone:                                   # every student, every time: a changed spelling reaches the server too
            c.upsert("students", everyone, "code")
        removed, in_use = self._archive_stale_students(c, filled, {e["code"] for e in everyone})
        if new_codes:
            c.upsert("activation_codes", new_codes, "code")
        self._stamp_codes(c, [code for _room, rows in sheet for _name, *codes in rows for code in codes if code])      # every code on the printed sheet works for a month from now
        self._audit_note("issue_codes", "activation_codes", ",".join(sorted(filled))[:60], {"classes": len(filled), "new_students": len(new_students), "new_codes": len(new_codes)})
        store.write_json(self._codes_path(), mapping)
        out = self._codes_sheet(sheet)
        return {**self._result(out), "new": len(new_students), "reused": reused, "moved": moved, "total": len(mapping), "removed_old": removed, "old_in_use": in_use, "student_logins": sum(1 for v in mapping.values() if v.get("student_activation"))}

    @classmethod
    def _stamp_codes(cls, c, codes: list) -> None:
        """A printed code works for one month from the day it is printed (the server turns it away after that and the administration prints a new one). An older server that has no such columns just keeps the codes without a limit."""
        now = datetime.now(timezone.utc)
        row = {"printed_at": now.isoformat(), "expires_at": (now + timedelta(days=30)).isoformat()}
        for i in range(0, len(codes), 60):
            part = ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + 60])
            try:
                c.update("activation_codes", f"code=in.({part})", row)
            except AppError as e:
                if cls._server_lacks_column(e, "printed_at", "expires_at"):
                    return
                raise

    def reissue_parent_code(self, b: dict) -> dict:
        """A parent code that is used up (two parents) or lost: a new one for the same student. The old one stops working, the student and the parents already linked are untouched."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        room, name = str((b or {}).get("room_id") or ""), str((b or {}).get("name") or "")
        store = self._need_store()
        mapping = store.read_json(self._codes_path(), {}) or {}
        entry = mapping.get(f"{room}|{name}")
        if not entry or not entry.get("student"):
            raise AppError("codes_not_ready", "This student has no code yet. Prepare the codes first.", status=400)
        taken = {v["activation"] for v in mapping.values()} | {v["student_activation"] for v in mapping.values() if v.get("student_activation")}
        new, old = self._new_activation(taken), entry.get("activation", "")
        c = self._cloud_client()
        c.upsert("activation_codes", [{"code": new, "student_code": entry["student"], "kind": "parent", "max_uses": 2}], "code")      # the new one exists before the old one goes
        self._stamp_codes(c, [new])
        if old:
            c.delete("activation_codes", f"code=eq.{urllib.parse.quote(old, safe='')}")
        entry["activation"] = new
        store.write_json(self._codes_path(), mapping)
        _cloud_log("code-reissued", entry["student"])
        self._audit_note("reissue_code", "activation_codes", entry["student"], {})
        return {"name": name, "code": f"{new[:4]}-{new[4:]}"}

    @staticmethod
    def _in_use(c, codes: list) -> set:
        """Which of these students a parent, a student account, a grade or a conversation already uses."""
        used: set = set()
        for i in range(0, len(codes), 50):
            part = ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + 50])
            for table, col in (("parent_students", "student_code"), ("student_accounts", "student_code"), ("grades", "student_code"), ("threads", "student_code")):
                used |= {r[col] for r in c.select(table, f"select={col}&{col}=in.({part})&limit=1000")}
        return used

    def _server_students(self, c, class_id: str) -> dict:
        """The students the server already has in a class, by normalised name: {name: {"code", "parent", "student"}}. When a name is there twice, the copy that is already used wins."""
        rows = c.select("students", f"select=code,display_name,display_name_en&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=2000")
        if not rows:
            return {}
        used = self._in_use(c, [r["code"] for r in rows])
        codes: dict = {}
        for i in range(0, len(rows), 50):
            part = ",".join(urllib.parse.quote(r["code"], safe="") for r in rows[i:i + 50])
            for r in c.select("activation_codes", f"select=code,student_code,kind&student_code=in.({part})&limit=2000"):
                codes.setdefault(r["student_code"], {}).setdefault(r["kind"], r["code"])
        out: dict = {}
        for r in sorted(rows, key=lambda r: r["code"] not in used):         # used copies first, so they are the ones kept
            entry = {"code": r["code"], "parent": codes.get(r["code"], {}).get("parent", ""), "student": codes.get(r["code"], {}).get("student", "")}
            for n in (r["display_name"], r.get("display_name_en") or ""):
                if norm_name(n):
                    out.setdefault(norm_name(n), entry)
        return out

    @staticmethod
    def _archive_stale_students(c, class_ids: set, keep: set) -> tuple[int, int]:
        """Students the server has in these classes but this run's lists do not (a name was corrected so the program made a new copy, or the list is shorter than the server's)
        are ARCHIVED, never deleted: their codes, links and chats stay, and they come back when they are in the list again. A copy a parent, a student account,
        a grade or a conversation already uses is left alone. Returns (archived, still in use)."""
        if not class_ids:
            return 0, 0
        stale = [r["code"] for r in c.select("students", f"select=code&archived_at=is.null&class_id=in.({','.join(urllib.parse.quote(i, safe='') for i in sorted(class_ids))})&limit=5000") if r["code"] not in keep]
        used = CloudMixin._in_use(c, stale)
        free = [x for x in stale if x not in used]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for i in range(0, len(free), 50):
            c.update("students", "code=in.(" + ",".join(urllib.parse.quote(x, safe="") for x in free[i:i + 50]) + ")", {"archived_at": now})
        return len(free), len(used)

    def _codes_sheet(self, sheet):
        from docx import Document
        doc = Document()
        for i, (room, rows) in enumerate(sheet):
            if i:
                doc.add_page_break()
            doc.add_heading(room.name, level=1)
            doc.add_paragraph("Parents: open the DLIS parents' portal, create your account, and type the code of your child. / ولي الأمر: افتح بوابة الأولياء، اعمل حساب، واكتب كود ابنك.")
            until = (date.today() + timedelta(days=30)).isoformat()
            doc.add_paragraph(f"The codes work until {until} (one month from printing); after that ask the school for a new one. / الأكواد صالحة حتى {until} (شهر من الطباعة)، بعدها اطلب كودًا جديدًا من المدرسة.")
            if any(x[2] for x in rows):
                doc.add_paragraph("Students (Grade 1 and up): open the same portal, create your own account, and type your student code. / الطالب (من الصف الأول): افتح نفس البوابة، اعمل حسابك، واكتب كود الطالب.")
            tb = doc.add_table(rows=1, cols=4); tb.style = "Table Grid"
            for cell, txt in zip(tb.rows[0].cells, ("#", "Student / الطالب", "Parent code / كود ولي الأمر", "Student code / كود الطالب")):
                cell.text = txt
            for n, (name, act, sact) in enumerate(rows, 1):
                cells = tb.add_row().cells
                cells[0].text, cells[1].text, cells[2].text, cells[3].text = str(n), name, f"{act[:4]}-{act[4:]}", (f"{sact[:4]}-{sact[4:]}" if sact else "-")
        out = self._need_store().root / "Documents" / "Parent_Codes.docx"
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out)
        return out
