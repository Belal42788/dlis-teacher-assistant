"""Tiny client for the school's free Supabase server (sign in + read/write tables). Standard library only.
Passwords are never saved; only the refresh token is kept so the teacher stays signed in."""
from __future__ import annotations

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import paths
from .errors import AppError


def clean_url(u: str) -> str:
    u = (u or "").strip().rstrip("/")
    if u and not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d+)?", u):
        raise AppError("cloud_bad_url", "The server address should look like https://xxxx.supabase.co", status=400)
    return u


class Cloud:
    def __init__(self, url: str, anon_key: str, refresh_token: str = "", timeout: int = 12, on_refresh=None, reload=None, on_dead=None, on_event=None):
        self.url, self.key, self.refresh, self.timeout = clean_url(url), (anon_key or "").strip(), refresh_token, timeout
        self.access, self.access_until, self.user = "", 0.0, {}
        self.on_refresh = on_refresh                  # called with every new refresh token: the server throws the old one away each time, so it must be saved at once
        self.reload = reload                          # () -> the refresh token saved on disk now (another copy of the program may have renewed it)
        self.on_dead = on_dead                        # called when the saved sign-in is really finished (the person must sign in again)
        self.on_event = on_event                      # (name, detail) for a small diagnostic log: never gets a password or a token
        self.state = ""                               # "" not tried yet, "ok" the server accepted the sign-in, "offline" could not reach it, "ended" the saved sign-in is finished
        self.retry_wait = 2.0                         # seconds before the one more try of a renewal whose answer was lost
        self._lock = threading.RLock()                # two requests must never use the same refresh token at the same moment

    def _event(self, name: str, detail: str = "") -> None:
        if self.on_event:
            try:
                self.on_event(name, detail)
            except Exception as e:
                paths.note_problem("cloud.on_event", e)

    def _call(self, method: str, path: str, body=None, token: str = "", extra: dict | None = None, timeout: int | None = None):
        if not self.url or not self.key:
            raise AppError("cloud_not_set", "The server address and key are not set yet.", status=400)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("apikey", self.key)
        if token or self.key.startswith("eyJ"):   # the new "publishable" keys are not JWTs: they go in apikey only
            req.add_header("Authorization", f"Bearer {token or self.key}")
        if data is not None:                       # a request with no body (a delete) must not claim to carry JSON: the storage service refuses it
            req.add_header("Content-Type", "application/json")
        for k, v in (extra or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            msg = why = code = ""
            try:
                j = json.loads(e.read() or b"{}")
                msg = str(j.get("msg") or j.get("message") or j.get("error_description") or j.get("error") or "")
                why = str(j.get("error_code") or "")
                code = str(j.get("code") or "")      # PostgREST/Postgres put theirs here ("42703": no such column); the caller needs it to tell an old server from a broken one
            except (OSError, ValueError, AttributeError, http.client.HTTPException):
                pass                                          # an error body that is not JSON: the status below says what it can
            if "/auth/" in path:      # tell the three common sign-in failures apart: they need three different fixes
                low = f"{why} {msg}".lower()
                if "email_not_confirmed" in low or "not confirmed" in low:
                    raise AppError("cloud_email_unconfirmed", "This email is not confirmed yet. Ask the administrator to confirm it (or turn off Confirm email on the server).", status=401) from None
                if "user_banned" in low or "is banned" in low:
                    raise AppError("cloud_account_disabled", "This account was taken away by the school.", status=401) from None
                if e.code == 429 or "rate_limit" in low or "rate limit" in low:
                    raise AppError("cloud_rate_limited", "The server sent too many emails or sign-in tries. Wait a while, then try again.", status=429) from None
                if e.code in (400, 401, 403):
                    raise AppError("cloud_bad_login", "The email or password is not right.", status=401) from None
            raise AppError("cloud_error", f"The server said no ({e.code}). {msg}".strip(), status=502, http=e.code, server_code=code or why) from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:    # HTTPException: the answer was cut off half way (IncompleteRead, RemoteDisconnected)
            wait = timeout or self.timeout
            if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):      # it connected or tried to, and nothing came back in time: say so, it is not "no internet"
                raise AppError("cloud_offline", f"The server did not answer within {wait} seconds. Try again in a moment.", status=502, timeout=wait) from None
            raise AppError("cloud_offline", "Could not reach the server. Check the internet and the server address.", status=502) from None
        try:
            return json.loads(raw) if raw else None
        except ValueError:                                  # a body that stops in the middle is a bad connection, not a crash
            raise AppError("cloud_offline", "The server's answer was cut off. Check the internet and try again.", status=502) from None

    def _take(self, j: dict, notify: bool = True) -> None:
        self.access = j.get("access_token", "")
        self.access_until = time.time() + int(j.get("expires_in") or 3000) - 60
        before, self.refresh = self.refresh, j.get("refresh_token", self.refresh)
        self.user = j.get("user") or self.user
        if notify and self.on_refresh and self.refresh != before:
            self.on_refresh(self.refresh)

    def sign_in(self, email: str, password: str) -> dict:
        body = {"email": email.strip(), "password": password}
        try:
            j = self._call("POST", "/auth/v1/token?grant_type=password", body, timeout=20)
        except AppError as e:                       # a slow or cut-off answer is asked once more (a wrong password is never asked twice); a second failure says what happened
            if e.code != "cloud_offline":
                raise
            self._event("signin-retry", "no answer, asking again")
            time.sleep(self.retry_wait)
            j = self._call("POST", "/auth/v1/token?grant_type=password", body, timeout=20)
        self._take(j, notify=False)   # the caller decides what a sign-in saves (a parent's is never kept)
        self.state = "ok"
        return self.user

    def signup(self, email: str, password: str) -> str:
        """Makes a new account with the server's public sign-up (nobody is signed in by it) and returns its id."""
        try:
            j = self._call("POST", "/auth/v1/signup", {"email": email.strip(), "password": password}) or {}
        except AppError as e:
            if e.code == "cloud_bad_login":
                raise AppError("cloud_signup_refused", "The server did not accept this account (is sign-up turned off on it?).", status=400) from None
            if e.code == "cloud_error" and "already" in e.message.lower():
                raise AppError("cloud_user_exists", "This email already has an account.", status=409) from None
            raise
        uid = str((j.get("user") or j).get("id") or "")
        if not uid:
            raise AppError("cloud_error", "The server did not say who the new account is.", status=502)
        return uid

    def _renew(self, refresh: str):
        """Ask for a new access token. If the answer was lost on a bad connection the server may already have renewed: asking once more with the same token
        is accepted for a few seconds (the server's reuse window), so one more try is made before giving up."""
        try:
            return self._call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh}, timeout=45)
        except AppError as e:
            if e.code != "cloud_offline":
                raise
            self._event("renew-retry", "the answer was lost, asking again")
            time.sleep(self.retry_wait)
            return self._call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh}, timeout=45)

    def _token(self) -> str:
        with self._lock:
            if self.access and time.time() < self.access_until:
                return self.access
            if not self.refresh:
                raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
            # A slow answer must not be mistaken for a lost one: the server throws the old token away as soon as it renews it, so this call gets a long time to answer.
            try:
                self._take(self._renew(self.refresh))
                self.state = "ok"
                self._event("renewed")
            except AppError as e:
                if e.code != "cloud_bad_login":
                    if e.code in ("cloud_offline", "cloud_error", "cloud_rate_limited"):
                        self.state = "offline"               # no internet, or the server is not answering well: the saved sign-in is kept
                    self._event("renew-failed", e.code)
                    raise
                saved = (self.reload() if self.reload else "") or ""
                if saved and saved != self.refresh:              # another copy of the program renewed it and saved the newer one: use that
                    self._event("renew-refused", "a newer saved token exists, trying it")
                    self.refresh = saved
                    try:
                        self._take(self._renew(saved))
                        self.state = "ok"
                        self._event("renewed", "with the saved token")
                        return self.access
                    except AppError as e2:
                        if e2.code != "cloud_bad_login":
                            raise
                self.access, self.access_until = "", 0.0           # the saved sign-in ran out: that is not a wrong password, the person only has to sign in again
                self.state = "ended"
                self._event("ended", "the server refused the saved sign-in")
                if self.on_dead:
                    self.on_dead()
                raise AppError("cloud_session_expired", "Your sign-in to the school server ended. Sign in again with your email and password.", status=401) from None
            return self.access

    def ensure(self) -> None:
        """Make sure the saved sign-in works now (renews it if needed)."""
        self._token()

    def uid(self) -> str:
        """Who is signed in. A sign-in says it; after a restart the saved sign-in does not, so the server is asked once."""
        if not (self.user or {}).get("id"):
            try:
                got = self._call("GET", "/auth/v1/user", token=self._token())
                if isinstance(got, dict) and got.get("id"):
                    self.user = got
            except AppError:
                pass  # the sign-in is kept as it is: the user's details are only a refresh
        return str((self.user or {}).get("id") or "")

    def role(self) -> str:
        """The signed-in person's own role. An administrator can read every profile, so the row must be asked for by id, never 'the first one'."""
        uid = self.uid()
        if not uid:         # never ask for "the first profile": for an administrator that is somebody else's
            got = self._call("GET", "/auth/v1/user", token=self._token())      # asked again so the real reason shows (offline, session expired), not a vague one
            uid = str(got.get("id") or "") if isinstance(got, dict) else ""
            if not uid:
                raise AppError("cloud_error", "Could not tell who is signed in. Try again.", status=502)
            self.user = got
        rows = self.select("profiles", f"select=role,full_name&id=eq.{urllib.parse.quote(uid, safe='')}&limit=1")
        return rows[0]["role"] if rows else "none"

    def head_of(self) -> str:
        """The department this person heads («» when none). A server that has not been updated for department heads yet answers «» too: nobody is a head there."""
        try:
            return str(self.rpc("my_head_of") or "").strip()[:60]
        except AppError:
            return ""

    # Supabase answers at most 1000 rows per request, whatever "limit" says, and says nothing about the rest. A read that asks for more than that is therefore
    # made page by page (limit=1000 & offset=...), in a fixed order so no row is read twice or missed between two pages.
    PAGE = 1000
    PAGE_KEYS = {"students": "code", "results": "student_code,trimester,subject", "grades": "student_code,trimester,week,subject,item", "class_timetable": "class_id,day,period",
                 "teacher_classes": "teacher_id,class_id,subject", "parent_students": "parent_id,student_code", "student_accounts": "user_id", "profiles": "id",
                 "activation_codes": "code", "publications": "id", "threads": "id", "messages": "id", "announcements": "id", "year_archive": "id"}

    def _read(self, table: str, query: str):
        """A read changes nothing, so a connection that dropped is simply asked again: up to three tries when the answer was cut off, one more when nothing came back in time.
        (A write is never repeated here: it may already have landed.)"""
        tries = 3
        for n in range(1, tries + 1):
            try:
                return self._call("GET", f"/rest/v1/{table}?{query}", token=self._token()) or []
            except AppError as e:
                if e.code != "cloud_offline" or n == tries or (e.details.get("timeout") and n >= 2):
                    raise
                self._event("read-retry", f"{table}: try {n + 1}")
                time.sleep(self.retry_wait / 2)

    def select(self, table: str, query: str = "select=*") -> list:
        m = re.search(r"(?:^|&)limit=(\d+)", query)
        want = int(m.group(1)) if m else 0
        if want <= self.PAGE or "offset=" in query:
            return self._read(table, query)
        parts = [x for x in query.split("&") if not x.startswith("limit=")]
        key = self.PAGE_KEYS.get(table, "")
        if key:
            at = next((i for i, x in enumerate(parts) if x.startswith("order=")), -1)
            have = [c.split(".")[0] for c in parts[at][6:].split(",")] if at >= 0 else []
            more = [c for c in key.split(",") if c not in have]
            if at >= 0:
                parts[at] += "".join("," + c for c in more)
            elif more:
                parts.append("order=" + ",".join(more))
        rows: list = []
        for _ in range(500):
            n = min(self.PAGE, want - len(rows))
            got = self._read(table, f"{'&'.join(parts)}&limit={n}&offset={len(rows)}")
            rows += got
            if len(got) < n or len(rows) >= want:
                return rows
        raise AppError("cloud_too_many", f"The list of {table} is too long to read in full.", status=502)

    def upsert(self, table: str, rows: list, on_conflict: str = "") -> list:
        if not rows:
            return []                    # nothing to send: no request at all
        q = f"?on_conflict={urllib.parse.quote(on_conflict)}" if on_conflict else ""
        return self._call("POST", f"/rest/v1/{table}{q}", rows, token=self._token(),
                          extra={"Prefer": "resolution=merge-duplicates,return=representation"}) or []

    def insert(self, table: str, row: dict) -> list:
        return self._call("POST", f"/rest/v1/{table}", [row], token=self._token(), extra={"Prefer": "return=representation"}) or []

    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        if not self.url or not self.key:
            raise AppError("cloud_not_set", "The server address and key are not set yet.", status=400)
        req = urllib.request.Request(f"{self.url}/storage/v1/object/{bucket}/{urllib.parse.quote(path)}", data=data, method="POST")
        req.add_header("apikey", self.key); req.add_header("Authorization", f"Bearer {self._token()}")
        req.add_header("Content-Type", content_type); req.add_header("x-upsert", "true")
        try:
            urllib.request.urlopen(req, timeout=max(self.timeout, 60)).read()
        except urllib.error.HTTPError as e:
            raise AppError("cloud_error", f"The server said no ({e.code}) when saving the file.", status=502) from e
        except (urllib.error.URLError, TimeoutError, OSError):
            raise AppError("cloud_offline", "Could not reach the server. Check the internet and the server address.", status=502) from None

    def remove_object(self, bucket: str, path: str) -> bool:
        """Deletes a stored file. Never raises (a leftover file must not stop what the teacher was doing) but says whether it worked."""
        try:
            self._call("DELETE", f"/storage/v1/object/{bucket}/{urllib.parse.quote(path)}", token=self._token())
            return True
        except AppError:
            return False

    def update(self, table: str, query: str, row: dict) -> None:
        self._call("PATCH", f"/rest/v1/{table}?{query}", row, token=self._token())

    def delete(self, table: str, query: str) -> None:
        self._call("DELETE", f"/rest/v1/{table}?{query}", token=self._token())

    def rpc(self, name: str, params: dict | None = None):
        """Calls a function that lives on the school server (the server decides who may)."""
        return self._call("POST", f"/rest/v1/rpc/{name}", params or {}, token=self._token())


def upsert_by_student(c, table: str, rows: list, on_conflict: str = "") -> list:
    """Sends the rows with `c.upsert`; when the server refuses them (403: a mark of that student belongs to somebody else) the rows are sent again one student at a time,
    so one refused child never loses the rest of the class. Returns the student codes the server refused (empty when everything went in)."""
    try:
        c.upsert(table, rows, on_conflict)
        return []
    except AppError as e:
        if e.details.get("http") != 403:
            raise
    by: dict = {}
    for r in rows:
        by.setdefault(r.get("student_code"), []).append(r)
    refused = []
    for code, part in by.items():
        try:
            c.upsert(table, part, on_conflict)
        except AppError as e:
            if e.details.get("http") != 403:
                raise
            refused.append(code)
    return refused
