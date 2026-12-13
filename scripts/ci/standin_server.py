"""A stand-in for the school's Supabase server, for the many-teachers test in GitHub Actions.

It answers the small part of the Supabase API the teacher's program uses (sign-in, and the REST reads and writes) from a real
PostgreSQL that has the school's own schema (server_setup/schema.sql) and the school's own row-level-security rules. So a test run
meets the real permissions, not a pretend "yes". It is a test double, not a replacement for Supabase in production: it does not do
realtime, storage policies beyond the basics, email, or anything else the program does not call.

Run it:  DLIS_CI_PG=postgresql://... python3 scripts/ci/standin_server.py --port 54321
It also keeps a few numbers about itself at GET /ci/stats (how many requests, how slow, what failed), which the run reads at the end.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psycopg

DSN = os.environ.get("DLIS_CI_PG", "postgresql://postgres@/postgres")
STORAGE = os.environ.get("DLIS_CI_STORAGE", "/tmp/dlis-ci-storage")
SALT = os.environ.get("DLIS_CI_SALT", "ci")
ACCESS_SECONDS = 3600
REUSE_SECONDS = 10.0            # Supabase accepts a refresh token again for a few seconds after it rotated it (a lost answer must not sign anyone out)


# ---------------------------------------------------------------- small helpers

def _hash(password: str) -> str:
    import hashlib
    return hashlib.sha256((SALT + ":" + password).encode("utf-8")).hexdigest()


def _json_default(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime,)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return base64.b64encode(bytes(v)).decode()
    return str(v)


class BadQuery(Exception):
    pass


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ident(name: str) -> str:
    name = (name or "").strip()
    if not _IDENT.match(name):
        raise BadQuery(f"bad column name: {name!r}")
    return '"' + name + '"'


_SKIP = {"select", "order", "limit", "offset", "on_conflict", "apikey", "columns"}
_SYMBOL = {"gte": ">=", "lte": "<=", "gt": ">", "lt": "<"}


def _items(raw: str) -> list:
    """PostgREST's in.(a,"b,c") -> ["a", "b,c"]."""
    raw = raw.strip()
    if raw.startswith("(") and raw.endswith(")"):
        raw = raw[1:-1]
    out, buf, quoted = [], [], False
    for ch in raw:
        if ch == '"':
            quoted = not quoted
            continue
        if ch == "," and not quoted:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return [x for x in out]


def _filter(column: str, raw: str):
    m = re.match(r"^(not\.)?(in|eq|neq|gte|lte|gt|lt|is|like|ilike)\.(.*)$", raw, re.S)
    if not m:
        raise BadQuery(f"the stand-in does not know the filter {column}={raw}")
    negate, op, value = bool(m.group(1)), m.group(2), m.group(3)
    c = _ident(column)
    params: list = []
    if op == "in":
        frag, params = f"{c}::text = any(%s)", [_items(value)]
    elif op == "eq":
        frag, params = f"{c} = %s", [value]
    elif op == "neq":
        frag, params = f"{c} is distinct from %s", [value]
    elif op in _SYMBOL:
        frag, params = f"{c} {_SYMBOL[op]} %s", [value]
    elif op in ("like", "ilike"):
        frag, params = f"{c} {op.upper()} %s", [value]
    elif op == "is":
        low = value.strip().lower()
        if low == "null":
            frag = f"{c} is null"
        elif low == "true":
            frag = f"{c} is true"
        elif low == "false":
            frag = f"{c} is false"
        else:
            raise BadQuery(f"is.{value} is not supported")
    else:
        raise BadQuery(f"the stand-in does not know the filter {column}={raw}")
    if negate:
        frag = f"not ({frag})"
    return frag, params


def _where(query: dict) -> tuple:
    parts, params = [], []
    for key, values in query.items():
        if key in _SKIP:
            continue
        if key in ("or", "and"):
            raise BadQuery("the stand-in does not do or=/and= filters")
        for raw in values:
            frag, ps = _filter(key, raw)
            parts.append(frag)
            params += ps
    return (" and ".join(parts) or "true"), params


def _columns(query: dict) -> str:
    raw = (query.get("select") or ["*"])[0].strip()
    if raw in ("", "*"):
        return "*"
    if "(" in raw or ":" in raw:
        raise BadQuery(f"the stand-in does not do joined or renamed columns: {raw}")
    return ", ".join(_ident(c) for c in raw.split(","))


def _limit(query: dict) -> str:
    out = ""
    if "limit" in query:
        n = int(query["limit"][0])
        out += f" limit {n}"
    if "offset" in query:
        out += f" offset {int(query['offset'][0])}"
    return out


def _order(query: dict) -> str:
    if "order" not in query:
        return ""
    bits = []
    for part in query["order"][0].split(","):
        part = part.strip()
        if not part:
            continue
        col, _, way = part.partition(".")
        way = (way or "asc").lower()
        bits.append(f"{_ident(col)} {'desc' if way.startswith('desc') else 'asc'} nulls last")
    return (" order by " + ", ".join(bits)) if bits else ""


# ---------------------------------------------------------------- the database

class Pool:
    """A fixed number of connections shared by the request threads.

    The number is the limit on purpose: PostgreSQL's own default of 100 clients is easy to walk into during a burst, and when it
    is reached every request fails with "too many clients" - a limit of the harness, not of the program being tested. Above this
    number requests wait their turn instead, which shows up as latency, which is the truth we want to measure."""

    def __init__(self, dsn: str, size: int = 20):
        self.dsn, self.size, self.free, self.lock = dsn, size, [], threading.Lock()
        self.slots = threading.BoundedSemaphore(size)

    def get(self):
        self.slots.acquire()
        with self.lock:
            if self.free:
                return self.free.pop()
        try:
            return psycopg.connect(self.dsn, autocommit=False)
        except Exception:
            self.slots.release()
            raise

    def put(self, conn) -> None:
        try:
            if conn.closed or conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            self.slots.release()
            return
        with self.lock:
            if len(self.free) < self.size:
                self.free.append(conn)
                self.slots.release()
                return
        conn.close()
        self.slots.release()


POOL = Pool(DSN)

STATS_LOCK = threading.Lock()
STATS = {"started": time.time(), "requests": 0, "failed": 0, "by_route": {}, "latency": [], "errors": [], "slowest": []}


def _stat(route: str, status: int, ms: float, error: str = "", db_ms: float = 0.0) -> None:
    with STATS_LOCK:
        STATS["requests"] += 1
        key = f"{route} {status}"
        STATS["by_route"][key] = STATS["by_route"].get(key, 0) + 1
        if status >= 400:
            STATS["failed"] += 1
            if error and len(STATS["errors"]) < 40:
                STATS["errors"].append({"route": route, "status": status, "error": error[:300]})
        STATS["latency"].append(round(ms, 1))
        STATS.setdefault("db", []).append(round(db_ms, 1))
        STATS.setdefault("db_by_route", {}).setdefault(route, []).append(round(db_ms, 1))
        if len(STATS["latency"]) > 200000:
            del STATS["latency"][:100000]
        STATS["slowest"].append((round(ms, 1), route))
        STATS["slowest"] = sorted(STATS["slowest"])[-25:]


def _percent(values: list, p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p * (len(values) - 1))))]


# ---------------------------------------------------------------- the request handler

class Server(ThreadingHTTPServer):
    """A burst of 51 sign-ins arrives in the same second: the default queue of 5 waiting connections would turn into refusals that
    look like "could not reach the server" and have nothing to do with the program being tested."""
    daemon_threads = True
    request_queue_size = 256
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DLIS-standin/1"

    def log_message(self, *a):        # quiet: the run's own log is the record
        pass

    # -- plumbing -------------------------------------------------
    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PATCH(self):
        self._route("PATCH")

    def do_DELETE(self):
        self._route("DELETE")

    def do_HEAD(self):
        self._route("HEAD")

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _send(self, code: int, obj, extra: dict | None = None) -> None:
        self._status = code
        raw = json.dumps(obj, default=_json_default).encode("utf-8") if not isinstance(obj, bytes) else obj
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _fail(self, code: int, message: str, pg_code: str = "") -> None:
        self._error = message
        self._send(code, {"code": pg_code or str(code), "message": message, "details": None, "hint": None})

    def _route(self, method: str) -> None:
        t0 = time.time()
        split = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(split.path)
        query = urllib.parse.parse_qs(split.query, keep_blank_values=True)
        raw = self._body()
        route = path
        try:
            if path == "/ci/stats":
                self._send(200, self._stats())
                return
            if path == "/ci/health":
                self._send(200, {"ok": True, "up": round(time.time() - STATS["started"], 1)})
                return
            if path.startswith("/auth/v1/"):
                route = "/auth/v1/" + path[len("/auth/v1/"):].split("/")[0]
                self._auth(method, path, query, raw)
                return
            if path.startswith("/rest/v1/rpc/"):
                route = "/rest/v1/rpc"
                self._rpc(method, path[len("/rest/v1/rpc/"):], raw)
                return
            if path.startswith("/rest/v1/"):
                route = "/rest/v1/" + path[len("/rest/v1/"):].split("/")[0]
                self._rest(method, path[len("/rest/v1/"):], query, raw)
                return
            if path.startswith("/storage/v1/object/"):
                route = "/storage/v1/object"
                self._storage(method, path[len("/storage/v1/object/"):], raw)
                return
            self._fail(404, f"the stand-in has no {path}")
        except BadQuery as e:
            self._fail(400, str(e), "PGRST100")
        except Exception as e:          # never let one request kill the server; the run needs the real reason
            self._fail(500, f"{type(e).__name__}: {e}")
        finally:
            _stat(route, getattr(self, "_status", 200), (time.time() - t0) * 1000.0, getattr(self, "_error", ""), getattr(self, "_db_ms", 0.0))

    def _stats(self) -> dict:
        with STATS_LOCK:
            lat = list(STATS["latency"])
            db = list(STATS.get("db") or [])
            out = {"requests": STATS["requests"], "failed": STATS["failed"], "by_route": dict(STATS["by_route"]),
                   "p50_ms": _percent(lat, 0.5), "p95_ms": _percent(lat, 0.95), "p99_ms": _percent(lat, 0.99),
                   "max_ms": max(lat) if lat else 0, "errors": list(STATS["errors"]),
                   "db_p50_ms": _percent(db, 0.5), "db_p95_ms": _percent(db, 0.95), "db_p99_ms": _percent(db, 0.99),
                   "db_max_ms": max(db) if db else 0,
                   "db_by_route_p95": {k: _percent(v, 0.95) for k, v in sorted(STATS.get("db_by_route", {}).items()) if len(v) >= 5},
                   "slowest": [{"ms": m, "route": r} for m, r in STATS["slowest"][-10:]]}
        return out

    # -- sign-in (the part of GoTrue the program calls) ------------
    def _auth(self, method: str, path: str, query: dict, raw: bytes) -> None:
        body = json.loads(raw or b"{}") if raw else {}
        grant = (query.get("grant_type") or [""])[0]
        if path == "/auth/v1/token" and grant == "password":
            email, password = str(body.get("email", "")).strip().lower(), str(body.get("password", ""))
            conn = POOL.get()
            try:
                with conn.transaction():
                    row = conn.execute("select id, pw from ci.users where lower(email) = %s", (email,)).fetchone()
                if not row or row[1] != _hash(password):
                    self._status = 400
                    self._error = "wrong password"
                    self._send(400, {"error": "invalid_grant", "error_description": "Invalid login credentials", "msg": "Invalid login credentials"})
                    return
                self._send(200, self._session(conn, str(row[0]), email))
            finally:
                POOL.put(conn)
            return
        if path == "/auth/v1/token" and grant == "refresh_token":
            token = str(body.get("refresh_token", ""))
            conn = POOL.get()
            try:
                with conn.transaction():
                    row = conn.execute("select uid, rotated_at from ci.sessions where token = %s and kind = 'refresh'", (token,)).fetchone()
                    if not row:
                        self._status = 400
                        self._error = "refresh token unknown"
                        self._send(400, {"error_code": "refresh_token_not_found", "msg": "Invalid Refresh Token", "error": "invalid_grant"})
                        return
                    uid = str(row[0])
                    email = (conn.execute("select email from ci.users where id = %s", (uid,)).fetchone() or [""])[0]
                    fresh = row[1] and (datetime.now(timezone.utc) - row[1]).total_seconds() < REUSE_SECONDS
                    if fresh:                      # the same token used again within the server's reuse window: answer, do not rotate
                        self._send(200, self._access(conn, uid, email, token))
                        return
                    conn.execute("delete from ci.sessions where token = %s", (token,))
                    self._send(200, self._session(conn, uid, email))
            finally:
                POOL.put(conn)
            return
        if path == "/auth/v1/signup" and method == "POST":
            email, password = str(body.get("email", "")).strip().lower(), str(body.get("password", ""))
            conn = POOL.get()
            try:
                with conn.transaction():
                    if conn.execute("select 1 from ci.users where lower(email) = %s", (email,)).fetchone():
                        self._status = 422
                        self._error = "already registered"
                        self._send(422, {"error_code": "user_already_exists", "msg": "User already registered"})
                        return
                    uid = str(conn.execute("insert into auth.users (email) values (%s) returning id", (email,)).fetchone()[0])
                    conn.execute("insert into ci.users (id, email, pw) values (%s, %s, %s)", (uid, email, _hash(password)))
                self._send(200, {"user": {"id": uid, "email": email}})
            finally:
                POOL.put(conn)
            return
        if path == "/auth/v1/user" and method == "GET":
            uid, email = self._whoami()
            if not uid:
                self._status = 401
                self._send(401, {"message": "invalid claim: missing sub claim"})
                return
            self._send(200, {"id": uid, "email": email, "role": "authenticated", "aud": "authenticated"})
            return
        if path == "/auth/v1/logout":
            self._send(204, {})
            return
        self._fail(404, f"the stand-in has no {path}")

    def _session(self, conn, uid: str, email: str) -> dict:
        access = secrets.token_urlsafe(24)
        refresh = secrets.token_urlsafe(24)
        until = datetime.now(timezone.utc) + timedelta(seconds=ACCESS_SECONDS)
        with conn.transaction():
            conn.execute("insert into ci.sessions (token, uid, kind, expires_at, rotated_at) values (%s, %s, 'access', %s, null)", (access, uid, until))
            conn.execute("insert into ci.sessions (token, uid, kind, expires_at, rotated_at) values (%s, %s, 'refresh', null, %s)", (refresh, uid, datetime.now(timezone.utc)))
        return {"access_token": access, "token_type": "bearer", "expires_in": ACCESS_SECONDS, "expires_at": int(until.timestamp()),
                "refresh_token": refresh, "user": {"id": uid, "email": email, "role": "authenticated", "aud": "authenticated"}}

    def _access(self, conn, uid: str, email: str, refresh: str) -> dict:
        access = secrets.token_urlsafe(24)
        until = datetime.now(timezone.utc) + timedelta(seconds=ACCESS_SECONDS)
        with conn.transaction():
            conn.execute("insert into ci.sessions (token, uid, kind, expires_at, rotated_at) values (%s, %s, 'access', %s, null)", (access, uid, until))
        return {"access_token": access, "token_type": "bearer", "expires_in": ACCESS_SECONDS, "expires_at": int(until.timestamp()),
                "refresh_token": refresh, "user": {"id": uid, "email": email, "role": "authenticated", "aud": "authenticated"}}

    _WHO: dict = {}
    _WHO_LOCK = threading.Lock()

    def _whoami(self) -> tuple:
        auth = self.headers.get("Authorization") or ""
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not token:
            return "", ""
        now = time.time()
        with Handler._WHO_LOCK:
            got = Handler._WHO.get(token)
            if got and got[2] > now:
                return got[0], got[1]
        conn = POOL.get()
        try:
            with conn.transaction():
                row = conn.execute("select s.uid, u.email from ci.sessions s join ci.users u on u.id = s.uid "
                                   "where s.token = %s and s.kind = 'access' and (s.expires_at is null or s.expires_at > now())", (token,)).fetchone()
            if row:
                with Handler._WHO_LOCK:
                    if len(Handler._WHO) > 5000:
                        Handler._WHO.clear()
                    Handler._WHO[token] = (str(row[0]), row[1], now + 60)
                return str(row[0]), row[1]
            return "", ""
        finally:
            POOL.put(conn)

    # -- the school's tables --------------------------------------
    def _act_as(self, conn, uid: str) -> None:
        """Be this person for this one transaction, so the school's own rules (schema.sql) decide what they may read and write."""
        role = "authenticated" if uid else "anon"
        conn.execute(f"set local role {role}")
        conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (uid or "",))
        headers = {k.lower(): v for k, v in self.headers.items()}
        conn.execute("select set_config('request.headers', %s, true)", (json.dumps(headers),))

    def _run(self, fn):
        uid, _email = self._whoami()
        conn = POOL.get()
        t0 = time.time()
        try:
            with conn.transaction():
                self._act_as(conn, uid)
                return fn(conn)
        finally:
            self._db_ms = (time.time() - t0) * 1000.0     # how much of the request was PostgreSQL: the rest is this stand-in's own Python
            POOL.put(conn)

    @staticmethod
    def _rows(cur) -> list:
        if not cur.description:
            return []
        names = [d.name for d in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]

    def _rest(self, method: str, rest: str, query: dict, raw: bytes) -> None:
        table = rest.split("/")[0]
        if not table:
            raise BadQuery("no table")
        body = json.loads(raw) if raw else None

        def work(conn):
            if method == "GET":
                where, params = _where(query)
                sql = f"select {_columns(query)} from {_ident(table)} where {where}{_order(query)}{_limit(query)}"
                return self._rows(conn.execute(sql, params))
            if method == "POST":
                rows = body if isinstance(body, list) else [body]
                rows = [r for r in rows if isinstance(r, dict)]
                if not rows:
                    return []
                return self._insert(conn, table, rows, (query.get("on_conflict") or [""])[0])
            if method == "PATCH":
                cols = list(body.keys())
                if not cols:
                    return []
                where, params = _where(query)
                sql = (f"update {_ident(table)} set " + ", ".join(f"{_ident(c)} = %s" for c in cols)
                       + f" where {where} returning *")
                return self._rows(conn.execute(sql, [body[c] for c in cols] + params))
            if method == "DELETE":
                where, params = _where(query)
                return self._rows(conn.execute(f"delete from {_ident(table)} where {where} returning *", params))
            raise BadQuery(f"the stand-in does not do {method} on a table")

        try:
            self._send(200, self._run(work))
        except psycopg.Error as e:
            self._pg_error(e)

    def _insert(self, conn, table: str, rows: list, on_conflict: str) -> list:
        out: list = []
        groups: dict = {}
        for r in rows:
            groups.setdefault(tuple(r.keys()), []).append(r)
        for cols, group in groups.items():
            one = "(" + ", ".join(["%s"] * len(cols)) + ")"
            sql = f"insert into {_ident(table)} (" + ", ".join(_ident(c) for c in cols) + ") values " + ", ".join([one] * len(group))
            if on_conflict:
                keys = [c for c in on_conflict.split(",") if c]
                sql += " on conflict (" + ", ".join(_ident(c) for c in keys) + ")"
                rest = [c for c in cols if c not in keys]
                sql += (" do update set " + ", ".join(f"{_ident(c)} = excluded.{_ident(c)}" for c in rest)) if rest else " do nothing"
            sql += " returning *"
            params = [r[c] for r in group for c in cols]
            out += self._rows(conn.execute(sql, params))
        return out

    def _pg_error(self, e: "psycopg.Error") -> None:
        code = getattr(e, "sqlstate", "") or ""
        status = {"42501": 403, "23505": 409, "23503": 409, "23514": 400, "22P02": 400, "42703": 400, "42P01": 400, "21000": 400}.get(code, 400)
        if status >= 500:
            status = 400
        self._status = status
        self._error = f"{code} {str(e).strip()}"
        self._send(status, {"code": code, "message": str(e).strip(), "details": None, "hint": None})

    def _rpc(self, method: str, name: str, raw: bytes) -> None:
        body = json.loads(raw or b"{}")
        if not _IDENT.match(name or ""):
            raise BadQuery(f"bad function name {name!r}")

        def work(conn):
            row = conn.execute("select p.proretset, t.typname, t.typtype from pg_proc p join pg_type t on t.oid = p.prorettype "
                               "where p.proname = %s and p.pronamespace = 'public'::regnamespace limit 1", (name,)).fetchone()
            args = ", ".join(f"{_ident(k)} => %s" for k in body)
            params = list(body.values())
            if row and row[2] == "b" and not row[0]:           # a plain value (jsonb, text...): answer with the value itself
                return conn.execute(f"select public.{_ident(name)}({args}) as v", params).fetchone()[0]
            return self._rows(conn.execute(f"select * from public.{_ident(name)}({args})", params))

        try:
            self._send(200, self._run(work))
        except psycopg.Error as e:
            self._pg_error(e)

    # -- stored files (only what the program uploads) --------------
    def _storage(self, method: str, rest: str, raw: bytes) -> None:
        bucket, _, name = rest.partition("/")
        if not bucket or not name or ".." in name:
            raise BadQuery("bad file path")
        target = os.path.join(STORAGE, bucket, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if method == "POST":
            with open(target, "wb") as f:
                f.write(raw)
            self._send(200, {"Key": f"{bucket}/{name}", "Id": str(uuid.uuid4())})
            return
        if method == "DELETE":
            try:
                os.unlink(target)
            except FileNotFoundError:
                pass
            self._send(200, {"message": "removed"})
            return
        if method == "GET":
            if not os.path.isfile(target):
                self._fail(404, "not found")
                return
            with open(target, "rb") as f:
                self._send(200, f.read())
            return
        raise BadQuery(f"the stand-in does not do {method} on a file")


def main(argv: list[str]) -> int:
    port = 54321
    if "--port" in argv:
        port = int(argv[argv.index("--port") + 1])
    os.makedirs(STORAGE, exist_ok=True)
    server = Server(("127.0.0.1", port), Handler)
    print(f"stand-in school server on http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
