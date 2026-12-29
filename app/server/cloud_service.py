"""Connection to the school's free Supabase server (Phase 12). Settings live in cloud.json in the data folder;
the password is never saved, only the refresh token."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import threading
from pathlib import Path
import time
import urllib.parse
import uuid
from datetime import datetime

from ..core import paths
from ..core.cloud import Cloud, clean_url
from ..core.errors import AppError

ROLES = ("admin", "it", "teacher", "parent", "none")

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
        pass  # an unlock that fails is harmless: closing the file releases the lock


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
        pass  # the event log is a help for the programmer: never stop the work for it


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
            pass  # cannot tell if the row is there: the save goes on as if it was not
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
                "head_of": str(d.get("head_of", ""))[:60], "mode": d.get("mode") if d.get("mode") in ("online", "offline") else "", "detached": bool(d.get("detached")), "identity": str(d.get("identity", ""))[:120]}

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
        return {"url": cfg["url"] if admin or not cfg["key"] else "", "configured": bool(cfg["url"] and cfg["key"]), "host": urllib.parse.urlparse(cfg["url"]).netloc if cfg["url"] else "", "school": cfg["school"], "key_set": bool(cfg["key"]), "email": cfg["email"], "signed_in": bool(cfg["refresh"]), "uid": cfg["uid"], "role": cfg["role"], "it": bool(cfg.get("it")), "head_of": cfg.get("head_of", "") if cfg["role"] == "teacher" else "", "managed": self.school_managed(), "mode": cfg["mode"],
                "state": (getattr(getattr(self, "_cloud_live", None), "state", "") or "") if cfg["refresh"] else ""}

    def put_cloud(self, b: dict) -> dict:
        with _CLOUD_LOCK:                                   # read, change and save as one step: a renewal that lands in between must not be overwritten
            cfg = self._cloud_cfg()
            url = clean_url(str(b.get("url", cfg["url"])))
            key = str(b.get("key") or "").strip() or cfg["key"]
            if (url, key) != (cfg["url"], cfg["key"]):
                cfg.update(refresh="", role="", head_of="")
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
            cfg.update(url="", key="", school="", refresh="", role="", head_of="", email="", mode="", detached=True)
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
            cfg.update(email=email, refresh=c.refresh, role=role, mode="online", uid=str((c.user or {}).get("id", "")), identity="", head_of=c.head_of() if role == "teacher" else "")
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

    def cloud_logout(self) -> dict:
        with _CLOUD_LOCK:
            cfg = self._cloud_cfg()
            cfg.update(refresh="", role="", head_of="", mode="offline")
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
            cfg["head_of"] = c.head_of() if role == "teacher" else ""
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

    @staticmethod
    def _server_lacks_column(e: AppError, *columns: str) -> bool:
        """True only when the server answered "there is no such column" about one of these columns: an older schema.sql, which is a real state we must live with.
        A 500, a timeout, a refused sign-in or a permission error is NOT that: those must be shown, or the teacher quietly loses the English side of the news."""
        d = e.details or {}
        text = f"{d.get('server_code', '')} {e.message}".lower()
        return d.get("http") == 400 and any(c in text for c in columns) and any(k in text for k in ("42703", "does not exist", "could not find", "pgrst204"))

    @staticmethod
    def _after_save(read) -> dict:
        """The fresh list that goes back after a save. The save already worked, so a list that cannot be read now (no internet again, a hiccup) is NOT an error:
        the caller gets an empty list and the page reads it again by itself."""
        try:
            return read()
        except AppError:
            return {"connected": True, "items": [], "problem": "list_unreadable"}

