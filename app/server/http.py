"""A tiny local web server. Only this computer can talk to it, and only with the secret token."""
from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import mimetypes
import re
import secrets
import threading
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from ..core import paths
from ..core.errors import AppError
from .routes import SLOW, find
from .service import Service

MAX_BODY = 40 * 1024 * 1024
# What the page may load or run: only our own files. Even if some text from outside (a web page the teacher imported, an AI answer)
# slipped into the page as code, the browser would refuse to run it or to send anything to another website.
_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.supabase.co; font-src 'self'; "
        "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
_COMPRESSIBLE = {"text/html", "text/css", "text/javascript", "application/javascript", "application/json", "image/svg+xml"}
_gzip_cache: dict[str, bytes] = {}
_LOCKED_PAGE = ("<!doctype html><meta charset=utf-8><title>DLIS</title><body style=\"font-family:sans-serif;text-align:center;margin-top:20vh\">"
                "<p>افتح البرنامج من أيقونة DLIS، ولو كان مفتوحًا أغلقه وافتحه من جديد.</p>"
                "<p>Open the app from the DLIS icon. If it is already open, close it and open it again.</p>").encode("utf-8")


def _gzipped(key: str, data: bytes) -> bytes:
    if key not in _gzip_cache:
        if len(_gzip_cache) > 400:
            _gzip_cache.clear()
        _gzip_cache[key] = gzip.compress(data, 6, mtime=0)
    return _gzip_cache[key]
# Windows can map .js to text/plain, which breaks ES modules, so we state the types ourselves.
_TYPES = {".js": "application/javascript", ".mjs": "application/javascript", ".css": "text/css",
          ".html": "text/html", ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png",
          ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"}



class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, service: Service | None = None, port: int = 0, locked: bool = False):
        super().__init__(("127.0.0.1", port), Handler)
        # locked (the real app): the page, which carries the secret token, is handed only to whoever opened the address with the one-time key
        # that the launcher holds, and from then on to that browser/window alone (a cookie). Another program on this computer that just asks for "/" gets nothing.
        self.locked = locked
        self.launch_key = secrets.token_urlsafe(24) if locked else ""
        self.session_key = secrets.token_urlsafe(24) if locked else ""
        self.service = service or Service()
        self.token = secrets.token_urlsafe(24)
        self.last_ping = time.time()
        self.write_lock = threading.RLock()  # one change to the data at a time (the AI calls are slow and stay outside)
        self.seen_ping = False
        self.allowed_hosts = set()
        self.port_number = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{self.port_number}", f"localhost:{self.port_number}"}

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port_number}/"

    @property
    def url(self) -> str:
        """The address to open the app with (with the one-time key while it is unused)."""
        return self.base_url + (f"?k={self.launch_key}" if self.launch_key else "")

    def let_in(self, key: str, cookie: str) -> str:
        """"ok" (cookie is right), "ticket" (first visit with the one-time key: give the cookie), or "no"."""
        if not self.locked:
            return "ok"
        if cookie and hmac.compare_digest(cookie, self.session_key):
            return "ok"
        if key and self.launch_key and hmac.compare_digest(key, self.launch_key):
            self.launch_key = ""      # used once
            return "ticket"
        return "no"

    def start_in_thread(self) -> threading.Thread:
        t = threading.Thread(target=self.serve_forever, daemon=True)
        t.start()
        return t


class Handler(BaseHTTPRequestHandler):
    server: AppServer
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # headers and body go in two writes: without this Windows waits ~40-200 ms for an ACK on every request
    timeout = 60  # a half-sent request must not hold a thread forever

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # ------------------------------------------------------------ plumbing
    def _send(self, status: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", _CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "") in self.server.allowed_hosts

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise AppError("too_big", "File is too large.", status=413)
        if n == 0:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise AppError("bad_json", "The request was not valid JSON.") from e
        return data if isinstance(data, dict) else {"_": data}

    # ------------------------------------------------------------ verbs
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def _dispatch(self, method: str):
        try:
            if not self._host_ok():
                return self._json(403, {"error": "bad_host"})
            url = urlparse(self.path)
            path = unquote(url.path)
            if path in ("/", "/index.html"):
                paths.startup_mark("page requested")
            elif path in ("/api/bootstrap", "/api/today"):
                paths.startup_mark(f"first {path}")
            if path.startswith("/api/"):
                if self.headers.get("X-DLIS-Token") != self.server.token:
                    return self._json(403, {"error": "bad_token"})
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                return self._api(method, path, query)
            if method != "GET":
                return self._json(405, {"error": "method_not_allowed"})
            return self._static(path, url.query)
        except AppError as e:
            self._json(e.status, e.to_dict())
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page was closed before the answer arrived: nobody is waiting for it
        except (ValueError, TypeError, IndexError, KeyError, OverflowError):  # a request with strange values
            paths.log_error(traceback.format_exc())
            try:
                self._json(400, {"error": "bad_request", "message": "A value in the request is not valid."})   # the Python text stays in the log, not on the screen
            except OSError:
                pass  # the connection is gone: nobody is waiting for the answer
        except Exception as e:  # never show a stack trace to a teacher; keep it in the console
            paths.log_error(traceback.format_exc())
            try:
                self._json(500, {"error": "internal", "message": str(e)})
            except OSError:
                pass  # the connection is gone: nobody is waiting for the answer

    # ------------------------------------------------------------ static files
    _preload_cache: bytes | None = None

    _STATIC_IMPORT = re.compile(r'^\s*(?:import|export)\b[^;]*?\bfrom\s+["\'](\.[^"\']+)["\']|^\s*import\s+["\'](\.[^"\']+)["\']', re.M)

    @classmethod
    def _first_screen_scripts(cls) -> list[str]:
        """The scripts main.js needs before it can draw anything: main.js and what it imports at the top, and what those import ...
        (pages opened later are loaded when needed, so they are not in this list: the first screen opens sooner)."""
        js = paths.web_dir() / "js"
        seen: dict[str, None] = {}
        todo = [js / "main.js"]
        while todo:
            f = todo.pop()
            rel = f.relative_to(js).as_posix()
            if rel in seen or not f.is_file():
                continue
            seen[rel] = None
            for m in cls._STATIC_IMPORT.finditer(f.read_text(encoding="utf-8")):
                todo.append((f.parent / (m.group(1) or m.group(2))).resolve())
        return sorted(seen)

    @classmethod
    def _preload_links(cls) -> bytes:
        """Tell the browser about the first screen's scripts up front. Otherwise it finds them one level at a time (main.js, then what
        main.js imports, then what those import ...) and each level waits for the one before: slow on a computer that scans every file."""
        if cls._preload_cache is None:
            rows = [f'<link rel="modulepreload" href="/js/{rel}">' for rel in cls._first_screen_scripts()]
            rows.append('<link rel="preload" href="/fonts/arabic.ttf" as="font" type="font/ttf" crossorigin>')
            cls._preload_cache = "\n  ".join(rows).encode()
        return cls._preload_cache

    def _static(self, path: str, query: str = ""):
        if path in ("", "/"):
            path = "/index.html"
        if path == "/index.html":
            cookie = ""
            try:
                jar = SimpleCookie(self.headers.get("Cookie") or "")
                cookie = jar["dlis"].value if "dlis" in jar else ""
            except Exception:
                cookie = ""
            key = parse_qs(query).get("k", [""])[0]
            verdict = self.server.let_in(key, cookie)
            if verdict == "no":
                return self._send(403, _LOCKED_PAGE, "text/html; charset=utf-8")
            if verdict == "ticket":
                return self._send(302, b"", "text/plain", {"Location": "/", "Set-Cookie": f"dlis={self.server.session_key}; Path=/; HttpOnly; SameSite=Strict"})
        if path in ("/resources/logo.svg", "/resources/logo-mark.svg", "/resources/logo-white.svg", "/resources/logo.png", "/resources/logo-mark.png"):
            f = paths.resources_dir() / path.rsplit("/", 1)[1]
        else:
            root = paths.web_dir().resolve()
            f = (root / path.lstrip("/")).resolve()
            if root not in f.parents and f != root:
                return self._json(404, {"error": "not_found"})
        if not f.is_file():
            return self._json(404, {"error": "not_found"})
        data = f.read_bytes()
        ctype = _TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.name == "index.html":
            data = data.replace(b"__TOKEN__", self.server.token.encode()).replace(b"<!--PRELOAD-->", self._preload_links())
        if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml", "application/json"):
            ctype += "; charset=utf-8"
        # The tag comes from the content itself. It used to be built from the modification time and the size, and two different files of the same size written in the same clock tick got the same tag, so the compressed copy of one was served for the other.
        etag = f'"{hashlib.sha1(data).hexdigest()[:20]}"' if f.name != "index.html" else ""
        if etag and self.headers.get("If-None-Match") == etag:
            return self._send(304, b"", ctype, {"ETag": etag, "Cache-Control": "no-cache"})
        extra = {"ETag": etag, "Cache-Control": "no-cache"} if etag else {}
        if etag and len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "") and ctype.split(";")[0] in _COMPRESSIBLE:
            data = _gzipped(etag, data)          # text shrinks to about a quarter; compressed once per file version, not on every request
            extra["Content-Encoding"] = "gzip"
        extra["Vary"] = "Accept-Encoding"
        self._send(200, data, ctype, extra)

    # ------------------------------------------------------------ API
    def _api(self, method: str, path: str, q: dict):
        svc = self.server.service
        b = self._body() if method in ("POST", "PUT") else {}
        route, m, known = find(method, path)
        if route is None:
            return self._json(405 if known else 404, {"error": "not_found"})
        if route.fn is None:                      # the server answers by itself (ping)
            return self._json(200, self._ping())
        if method != "GET" and not SLOW.match(path):
            with self.server.write_lock:
                return self._json(200, route.fn(svc, m, b, q))
        return self._json(200, route.fn(svc, m, b, q))

    def _ping(self):
        self.server.last_ping = time.time()
        self.server.seen_ping = True
        return {"ok": True}
