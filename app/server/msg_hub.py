"""A local copy of the teacher's messages, kept fresh in the background.

The pages never wait for the school server: they read this copy (it is also saved on disk, so old messages show with no internet, like WhatsApp)
and a small worker thread asks the server for news every few seconds, building the "new message" notices on the way.
Everything that must reach the server (sending, marking as read) is done by the Messages service; this file only remembers and refreshes."""
from __future__ import annotations

import json
import os
import threading
import time

from ..core import paths
from ..core.errors import AppError

POLL_SLOW, POLL_FAST, FULL_EVERY, KEEP_MSGS, KEEP_THREADS = 10, 3, 120, 60, 80     # seconds: nothing open / a conversation open / a full reload of the list
_NET = ("cloud_offline", "cloud_error", "cloud_session_expired", "cloud_signed_out", "cloud_bad_login")


class MsgHub:
    def __init__(self, svc):
        self.svc = svc
        self.lock = threading.RLock()
        self.uid = ""
        self.payload: dict | None = None            # the conversation list, as the page wants it
        self.at = 0.0                                # when the list was last confirmed by the server
        self.msgs: dict[str, dict] = {}              # thread id -> {"rows": [...], "at": float, "full": float}
        self.events: list[dict] = []                 # notices for the window: new message / new report
        self.seq = 0
        self.mark = ""                               # newest conversation time we have seen
        self.reports = None                          # open reports (administration)
        self.offline = False
        self.fast_until = 0.0
        self.pending_reads: set[str] = set()
        self.busy: set[str] = set()
        self.worker: threading.Thread | None = None
        self.stop = threading.Event()

    # ------------------------------------------------------------------ disk copy
    def _path(self):
        return self.svc._cloud_path().with_name("messages_cache.json")

    def _load_disk(self, uid: str) -> None:
        try:
            d = json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(d, dict) or d.get("uid") != uid or not isinstance(d.get("payload"), dict):
            return
        self.payload = d["payload"]
        self.mark = str(d.get("mark", ""))
        for tid, rows in (d.get("msgs") or {}).items():
            if isinstance(rows, list):
                self.msgs[tid] = {"rows": rows, "at": 0.0, "full": 0.0}

    def _save_disk(self) -> None:
        if not self.payload:
            return
        keep = [t["id"] for t in self.payload.get("threads", [])[:KEEP_THREADS]]
        d = {"uid": self.uid, "mark": self.mark, "payload": self.payload,
             "msgs": {tid: self.msgs[tid]["rows"][-KEEP_MSGS:] for tid in keep if tid in self.msgs}}
        p = self._path()
        try:
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        except OSError as e:
            paths.note_problem("hub.cache_write", e)

    def forget(self, disk: bool = True) -> None:
        """Signing out (or another account): nothing of the old account stays."""
        with self.lock:
            self.uid, self.payload, self.msgs, self.events, self.mark, self.reports, self.at = "", None, {}, [], "", None, 0.0
        if disk:
            try:
                self._path().unlink()
            except OSError:
                pass  # nothing to forget: the file is not there

    # ------------------------------------------------------------------ the account
    def _who(self):
        cfg = self.svc._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin") or cfg.get("it") or not cfg["refresh"] or not cfg["url"]:      # IT has no conversations
            return None
        return cfg

    def ensure(self) -> bool:
        """Starts the worker (once) for the signed-in account. False when this account has no messages."""
        cfg = self._who()
        if not cfg:
            if self.uid:
                self.forget()
            return False
        with self.lock:
            if not self.uid and self.payload is not None:
                self.uid = cfg["uid"]
            if cfg["uid"] != self.uid:
                self.forget(disk=False)          # a copy of another account is ignored when loading (and replaced on the next save)
                self.uid = cfg["uid"]
                self._load_disk(self.uid)
            if not self.worker or not self.worker.is_alive():
                self.stop.clear()
                self.worker = threading.Thread(target=self._run, name="msg-hub", daemon=True)
                self.worker.start()
        return True

    def _run(self) -> None:
        while not self.stop.is_set():
            try:
                if not self._who():
                    return
                self.tick()
            except Exception as e:       # the worker must never die: the next round tries again
                paths.note_problem("hub.worker", e)
            self.stop.wait(POLL_FAST if time.time() < self.fast_until else POLL_SLOW)

    # ------------------------------------------------------------------ refreshing
    def tick(self, force: bool = False) -> None:
        cfg = self._who()
        if not cfg:
            return
        c = self.svc._cloud_client()
        try:
            head = c.select("threads", "select=last_at&order=last_at.desc&limit=1")
            mark = (head[0]["last_at"] if head else "") or ""
            if force or self.payload is None or mark != self.mark or time.time() - self.at > FULL_EVERY:
                self._refresh_list(mark)
            else:
                self.at = time.time()
            self._retry_reads()
            if cfg["role"] == "admin":
                n = len(c.select("message_reports", "select=id&status=eq.open&limit=200"))
                if self.reports is not None and n > self.reports:
                    self._event("report", "", "")
                self.reports = n
            self.offline = False
        except AppError as e:
            if e.code not in _NET:
                raise
            self.offline = True

    def _refresh_list(self, mark: str) -> None:
        old = self.payload
        new = self.svc._msg_load()
        old_by = {t["id"]: t for t in (old or {}).get("threads", [])}
        with self.lock:
            for t in new["threads"]:
                if t["id"] in self.pending_reads:
                    t["unread"], t["unread_n"] = False, 0
            new["unread"] = sum(1 for t in new["threads"] if t["unread"])
            new["unread_msgs"] = sum(t["unread_n"] for t in new["threads"])
            if old is not None:                       # the first load is only the starting point: no notices for what was already there
                for t in new["threads"]:
                    o = old_by.get(t["id"])
                    if t["unread"] and (not o or t["unread_n"] > o.get("unread_n", 0) or (o and t["last_at"] != o["last_at"] and not o.get("unread"))):
                        self._event("msg", t["student_name"] or "—", t["last_body"], t["id"])
            self.payload, self.mark, self.at = new, mark, time.time()
            self._save_disk()

    def _event(self, kind: str, title: str, body: str, thread_id: str = "") -> None:
        with self.lock:
            self.seq += 1
            self.events = (self.events + [{"seq": self.seq, "kind": kind, "title": title, "body": body[:120], "thread_id": thread_id}])[-30:]

    def _retry_reads(self) -> None:
        for tid in list(self.pending_reads):
            try:
                self.svc._msg_send_read(tid)
                self.pending_reads.discard(tid)
            except AppError as e:
                if e.code in _NET:
                    return
                self.pending_reads.discard(tid)

    # ------------------------------------------------------------------ what the pages read
    def threads(self, wait: bool = True) -> dict | None:
        """The list from the local copy. With nothing yet, the first call asks the server once (so a first run is not empty)."""
        if self.payload is None and wait:
            try:
                self.tick(force=True)
            except AppError:
                pass  # offline or not updated: the last list is shown
        return self.payload

    def notices(self, since: int | None) -> dict:
        p = self.payload or {}
        with self.lock:
            ev = [e for e in self.events if since is not None and e["seq"] > since]
            return {"seq": self.seq, "events": ev, "unread": p.get("unread", 0), "unread_msgs": p.get("unread_msgs", 0), "reports": self.reports or 0,
                    "offline": self.offline, "connected": bool(self.payload is not None or not self.offline)}

    def thread_rows(self, tid: str, expect_empty: bool) -> tuple[list, bool]:
        """(messages, fresh). From the copy at once; the server is asked in the background (only the newer ones, all of them once a minute)."""
        self.fast_until = time.time() + 30
        with self.lock:
            e = self.msgs.get(tid)
        if e is None:
            if expect_empty:                        # a conversation with nothing in it: nothing to load
                return [], True
            try:
                self._fetch(tid, full=True)
            except AppError as ex:
                if ex.code not in _NET:
                    raise
                self.offline = True
                return [], False
            with self.lock:
                return list(self.msgs[tid]["rows"]), True
        if time.time() - e["at"] > 1.5 and tid not in self.busy:
            self.busy.add(tid)
            threading.Thread(target=self._bg_fetch, args=(tid,), daemon=True).start()
        with self.lock:
            return list(e["rows"]), time.time() - e["at"] < 20

    def _bg_fetch(self, tid: str) -> None:
        try:
            self._fetch(tid, full=time.time() - self.msgs.get(tid, {}).get("full", 0) > FULL_EVERY)
        except Exception as e:
            paths.note_problem("hub.fetch", e)
        finally:
            self.busy.discard(tid)

    def _rows_with_file(self, c, q: str) -> list:
        """The messages with the name of their picture or PDF. A school server that has not had the newest schema does not know that column: then without it."""
        if getattr(self, "file_col", True):
            try:
                return c.select("messages", q.replace("body,", "body,attachment_name,", 1))
            except AppError:
                self.file_col = False
        return c.select("messages", q)

    def _fetch(self, tid: str, full: bool) -> None:
        c = self.svc._cloud_client()
        cols = "select=id,sender_id,sender_role,sender_name,body,hidden,created_at"
        with self.lock:
            e = self.msgs.get(tid)
        last = e["rows"][-1]["created_at"] if (e and e["rows"] and not full) else ""
        q = f"{cols}&thread_id=eq.{tid}" + (f"&created_at=gt.{_enc(last)}" if last else "") + "&order=created_at.asc&limit=500"
        rows = self._rows_with_file(c, q)
        uid = self.uid
        for m in rows:
            m["mine"] = m["sender_id"] == uid
        with self.lock:
            if full or not e:
                self.msgs[tid] = {"rows": rows, "at": time.time(), "full": time.time()}
            else:
                have = {m["id"] for m in e["rows"]}
                e["rows"] += [m for m in rows if m["id"] not in have]
                e["at"] = time.time()
            self._save_disk()

    def add_sent(self, tid: str, row: dict) -> None:
        """A message we just sent: into the copy and the list straight away."""
        with self.lock:
            e = self.msgs.setdefault(tid, {"rows": [], "at": time.time(), "full": time.time()})
            if row.get("id") and row["id"] not in {m["id"] for m in e["rows"]}:
                e["rows"].append(row)
            e["at"] = time.time()
            for t in (self.payload or {}).get("threads", []):
                if t["id"] == tid:
                    t.update(last_body=row.get("body", ""), last_at=row.get("created_at", t["last_at"]), last_role=row.get("sender_role", ""), unread=False, unread_n=0)
            if self.payload:
                self.payload["threads"].sort(key=lambda t: t["last_at"] or "", reverse=True)
            self._save_disk()

    def mark_read(self, tid: str) -> None:
        with self.lock:
            for t in (self.payload or {}).get("threads", []):
                if t["id"] == tid:
                    t["unread"], t["unread_n"] = False, 0
            if self.payload:
                self.payload["unread"] = sum(1 for t in self.payload["threads"] if t["unread"])
                self.payload["unread_msgs"] = sum(t["unread_n"] for t in self.payload["threads"])
            self.pending_reads.add(tid)
        threading.Thread(target=self._retry_reads, daemon=True).start()

    def drop_message(self, tid: str, mid: str, hidden: bool) -> None:
        with self.lock:
            for m in (self.msgs.get(tid) or {"rows": []})["rows"]:
                if m["id"] == mid:
                    m["hidden"] = hidden


def _enc(s: str) -> str:
    import urllib.parse
    return urllib.parse.quote(s, safe="")
