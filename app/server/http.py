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

from ..core import gradeparts as GP
from ..core import paths
from ..core.errors import AppError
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


_SLOW = re.compile(r"/api/ai/(chat|test|models|lesson|quiz|trimester|revision)|/api/tools/run|/api/grades/upload|/api/results/(upload|remove|release|scale|certificates|admin)|/api/slides/(source|plan|image|image-test)|/api/sources/use|/api/cloud/(login|test|check|backup|classes)|/api/class-timetables/import|/api/timetable/from-school|/api/school-changes|/api/structure/from-school|/api/teacher-accounts|/api/announcements|/api/messages|/api/reports/|/api/yearend/server|/api/class-timetables|/api/cover|/api/publications|/api/library/|/api/codes/(prepare|reissue)|/api/links|/api/inspection-pack|/api/parent-week/|/api/status/|/api/sources/(import|url|[0-9a-f]+/(read|digest))")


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
            pass
        except (ValueError, TypeError, IndexError, KeyError, OverflowError):  # a request with strange values
            paths.log_error(traceback.format_exc())
            try:
                self._json(400, {"error": "bad_request", "message": "A value in the request is not valid."})   # the Python text stays in the log, not on the screen
            except OSError:
                pass
        except Exception as e:  # never show a stack trace to a teacher; keep it in the console
            paths.log_error(traceback.format_exc())
            try:
                self._json(500, {"error": "internal", "message": str(e)})
            except OSError:
                pass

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
        routes = [
            ("GET", r"/api/ping", lambda m, b: self._ping()),
            ("GET", r"/api/bootstrap", lambda m, b: svc.bootstrap()),
            ("PUT", r"/api/prefs", lambda m, b: svc.set_language(b.get("language", ""))),
            ("POST", r"/api/data-folder", lambda m, b: svc.set_data_folder(b.get("path", ""))),
            ("GET", r"/api/reminders/sounds", lambda m, b: svc.sounds_list()),
            ("POST", r"/api/reminders/sounds", lambda m, b: svc.sound_add(b or {})),
            ("POST", r"/api/reminders/sounds/remove", lambda m, b: svc.sound_remove(str((b or {}).get("id", "")))),
            ("GET", r"/api/reminders/sound-data", lambda m, b: svc.sound_data(q.get("id", ""))),
            ("GET", r"/api/reminders", lambda m, b: svc.get_reminders()),
            ("GET", r"/api/sources", lambda m, b: svc.list_sources()),
            ("GET", r"/api/sources/pick", lambda m, b: svc.list_pickable_sources()),
            ("POST", r"/api/sources/use", lambda m, b: svc.use_source(b)),
            ("POST", r"/api/sources/import", lambda m, b: svc.import_source(b)),
            ("POST", r"/api/sources/url", lambda m, b: svc.import_url(b)),
            ("GET", r"/api/sources/([0-9a-f]{10})", lambda m, b: svc.get_source(m.group(1))),
            ("POST", r"/api/sources/([0-9a-f]{10})/read", lambda m, b: svc.read_source(m.group(1))),
            ("POST", r"/api/sources/([0-9a-f]{10})/digest", lambda m, b: svc.digest_source(m.group(1))),
            ("POST", r"/api/sources/([0-9a-f]{10})/delete", lambda m, b: svc.delete_source(m.group(1))),
            ("GET", r"/api/weekly", lambda m, b: svc.get_weekly(int(q.get("tri", 0)), int(q.get("week", 1)))),
            ("PUT", r"/api/weekly", lambda m, b: svc.set_weekly(b)),
            ("PUT", r"/api/weekly/columns", lambda m, b: svc.set_weekly_columns(b)),
            ("GET", r"/api/followup/columns", lambda m, b: svc.followup_columns_get()),
            ("PUT", r"/api/followup/columns", lambda m, b: svc.followup_columns_save(b)),
            ("POST", r"/api/usage", lambda m, b: svc.record_usage(str(b.get("page", "")))),
            ("POST", r"/api/feedback", lambda m, b: svc.add_feedback(b)),
            ("POST", r"/api/feedback/export", lambda m, b: svc.export_feedback()),
            ("GET", r"/api/parent-week", lambda m, b: svc.get_parent_week(q.get("room", ""), int(q.get("tri", 0)), int(q.get("week", 1)))),
            ("PUT", r"/api/parent-week", lambda m, b: svc.save_parent_week(b)),
            ("POST", r"/api/parent-week/publish", lambda m, b: svc.save_parent_week(b, True)),
            ("POST", r"/api/parent-week/unpublish", lambda m, b: svc.save_parent_week(b, False)),
            ("GET", r"/api/docs/revision-cover", lambda m, b: svc.revision_cover_suggest(q.get("grade_id", ""), int(q.get("tri", 0)))),
            ("POST", r"/api/docs/revision-cover", lambda m, b: svc.make_revision_cover(b)),
            ("GET", r"/api/tomorrow", lambda m, b: svc.tomorrow_prep(q.get("date", ""))),
            ("GET", r"/api/insights", lambda m, b: svc.insights_get(q.get("room", ""), int(q.get("tri", 0)))),
            ("GET", r"/api/grades", lambda m, b: svc.grades_get(q.get("room", ""), int(q.get("tri", 0)), int(q.get("week", 1)))),
            ("PUT", r"/api/grades", lambda m, b: svc.grades_put(b)),
            ("POST", r"/api/grades/import", lambda m, b: svc.grades_import(b)),
            ("POST", r"/api/grades/upload", lambda m, b: svc.grades_upload(b)),
            ("GET", r"/api/grades/parts", lambda m, b: {"parts": svc._parts(), "school": GP.default_parts(), "locked": svc.school_managed()}),
            ("PUT", r"/api/grades/parts", lambda m, b: svc.grade_parts_put(b)),
            ("GET", r"/api/results", lambda m, b: svc.results_get(q.get("room", ""), int(q.get("tri", 0)))),
            ("PUT", r"/api/results", lambda m, b: svc.results_put(b)),
            ("POST", r"/api/results/upload", lambda m, b: svc.results_upload(b)),
            ("POST", r"/api/results/remove", lambda m, b: svc.results_remove(b)),
            ("GET", r"/api/links", lambda m, b: svc.links_get(q.get("class", ""))),
            ("POST", r"/api/links/add", lambda m, b: svc.link_add(b)),
            ("POST", r"/api/links/remove", lambda m, b: svc.link_remove(b)),
            ("GET", r"/api/results/admin/classes", lambda m, b: svc.results_admin_classes()),
            ("GET", r"/api/results/admin", lambda m, b: svc.results_admin_overview(q.get("class", ""), int(q.get("tri", 0)))),
            ("POST", r"/api/results/release", lambda m, b: svc.results_release(b)),
            ("PUT", r"/api/results/scale", lambda m, b: svc.results_scale_put(b)),
            ("POST", r"/api/results/certificates", lambda m, b: svc.results_certificates(b)),
            ("GET", r"/api/week-prep", lambda m, b: svc.week_prep_status(q.get("date", ""))),
            ("GET", r"/api/tools", lambda m, b: svc.tools_catalog()),
            ("POST", r"/api/tools/run", lambda m, b: svc.tools_run(b)),
            ("POST", r"/api/tools/word", lambda m, b: svc.tools_word(b)),
            ("GET", r"/api/scheme", lambda m, b: svc.scheme_get(q.get("grade", ""), int(q.get("tri", 0)))),
            ("PUT", r"/api/scheme", lambda m, b: svc.scheme_put(b)),
            ("GET", r"/api/library", lambda m, b: svc.library_list()),
            ("POST", r"/api/library/share", lambda m, b: svc.library_share(b)),
            ("POST", r"/api/library/visible", lambda m, b: svc.library_visible(b)),
            ("POST", r"/api/library/upload", lambda m, b: svc.library_upload(b)),
            ("POST", r"/api/library/message", lambda m, b: svc.library_message_add(b)),
            ("POST", r"/api/library/message/set", lambda m, b: svc.library_message_set(b)),
            ("POST", r"/api/library/message/delete", lambda m, b: svc.library_message_delete(b)),
            ("POST", r"/api/library/link", lambda m, b: svc.library_link_add(b)),
            ("POST", r"/api/library/link/delete", lambda m, b: svc.library_link_delete(b)),
            ("POST", r"/api/library/place", lambda m, b: svc.library_place(b)),
            ("POST", r"/api/library/place/add", lambda m, b: svc.library_place_add(b)),
            ("POST", r"/api/library/place/delete", lambda m, b: svc.library_place_delete(b)),
            ("POST", r"/api/library/source", lambda m, b: svc.library_source(b)),
            ("POST", r"/api/library/public", lambda m, b: svc.library_set_public(b)),
            ("POST", r"/api/library/unshare", lambda m, b: svc.library_unshare(b)),
            ("GET", r"/api/coverage", lambda m, b: svc.coverage(q.get("today", ""))),
            ("POST", r"/api/inspection-pack", lambda m, b: svc.inspection_pack()),
            ("POST", r"/api/status/push", lambda m, b: svc.push_status()),
            ("GET", r"/api/status/staff", lambda m, b: svc.staff_status()),
            ("GET", r"/api/cloud", lambda m, b: svc.get_cloud()),
            ("PUT", r"/api/cloud", lambda m, b: svc.put_cloud(b)),
            ("POST", r"/api/cloud/code", lambda m, b: svc.cloud_code_make()),
            ("POST", r"/api/cloud/classes", lambda m, b: svc.cloud_sync_classes()),
            ("POST", r"/api/cloud/join", lambda m, b: svc.cloud_join(b)),
            ("POST", r"/api/cloud/forget", lambda m, b: svc.cloud_forget_school()),
            ("POST", r"/api/cloud/login", lambda m, b: svc.cloud_login(b)),
            ("POST", r"/api/cloud/logout", lambda m, b: svc.cloud_logout()),
            ("GET", r"/api/announcements", lambda m, b: svc.list_announcements()),
            ("POST", r"/api/announcements", lambda m, b: svc.post_announcement(b)),
            ("POST", r"/api/announcements/([0-9a-f-]{36})/update", lambda m, b: svc.update_announcement(m.group(1), b)),
            ("POST", r"/api/announcements/([0-9a-f-]{36})/delete", lambda m, b: svc.delete_announcement(m.group(1))),
            ("GET", r"/api/messages", lambda m, b: svc.msg_threads()),
            ("GET", r"/api/messages/unread", lambda m, b: svc.msg_unread()),
            ("GET", r"/api/messages/notices", lambda m, b: svc.msg_notices(int(q["since"]) if str(q.get("since", "")).isdigit() else None)),
            ("POST", r"/api/messages/refresh", lambda m, b: svc.msg_threads(True)),
            ("GET", r"/api/messages/students", lambda m, b: svc.msg_students()),
            ("GET", r"/api/messages/reports", lambda m, b: svc.msg_reports()),
            ("POST", r"/api/messages/start", lambda m, b: svc.msg_start(b)),
            ("POST", r"/api/messages/send", lambda m, b: svc.msg_send(b)),
            ("POST", r"/api/messages/read", lambda m, b: svc.msg_read(b)),
            ("GET", r"/api/messages/([0-9a-f-]{36})", lambda m, b: svc.msg_thread(m.group(1))),
            ("POST", r"/api/messages/([0-9a-f-]{36})/hide", lambda m, b: svc.msg_hide(m.group(1), b)),
            ("POST", r"/api/reports/([0-9a-f-]{36})/done", lambda m, b: svc.msg_report_done(m.group(1), b)),
            ("GET", r"/api/publications", lambda m, b: svc.list_publications()),
            ("POST", r"/api/publications", lambda m, b: svc.add_publication(b)),
            ("POST", r"/api/publications/([0-9a-f-]{36})", lambda m, b: svc.set_publication(m.group(1), b)),
            ("POST", r"/api/publications/([0-9a-f-]{36})/delete", lambda m, b: svc.delete_publication(m.group(1))),
            ("GET", r"/api/codes", lambda m, b: svc.codes_status()),
            ("POST", r"/api/codes/prepare", lambda m, b: svc.prepare_codes()),
            ("POST", r"/api/codes/reissue", lambda m, b: svc.reissue_parent_code(b)),
            ("POST", r"/api/cloud/backup", lambda m, b: svc.cloud_backup()),
            ("POST", r"/api/cloud/backup/check", lambda m, b: svc.cloud_backup_check(b)),
            ("POST", r"/api/cloud/test", lambda m, b: svc.cloud_test()),
            ("POST", r"/api/cloud/check", lambda m, b: svc.cloud_check()),
            ("GET", r"/api/map", lambda m, b: svc.get_map()),
            ("PUT", r"/api/map", lambda m, b: svc.put_map(b)),
            ("PUT", r"/api/reminders", lambda m, b: svc.put_reminders(b)),
            ("GET", r"/api/background", lambda m, b: svc.get_background()),
            ("PUT", r"/api/background", lambda m, b: svc.put_background(b)),
            ("GET", r"/api/alarms", lambda m, b: svc.list_alarms()),
            ("POST", r"/api/alarms", lambda m, b: svc.add_alarm(b)),
            ("POST", r"/api/alarms/clear-done", lambda m, b: svc.clear_done_alarms()),
            ("POST", r"/api/alarms/([a-z0-9_-]+)/update", lambda m, b: svc.update_alarm(m.group(1), b)),
            ("POST", r"/api/alarms/([a-z0-9_-]+)/delete", lambda m, b: svc.delete_alarm(m.group(1))),
            ("GET", r"/api/school-calendar", lambda m, b: svc.school_calendar()),
            ("POST", r"/api/school-calendar/publish", lambda m, b: svc.calendar_publish()),
            ("POST", r"/api/school-calendar/pull", lambda m, b: svc.calendar_from_school()),
            ("GET", r"/api/school-changes", lambda m, b: svc.school_changes()),
            ("POST", r"/api/school-changes/seen", lambda m, b: svc.school_changes_seen((b or {}).get("upto"))),
            ("POST", r"/api/school-changes/apply", lambda m, b: svc.school_changes_apply((b or {}).get("upto"))),
            ("POST", r"/api/fs/native", lambda m, b: svc.pick_folder_native(b.get("start", ""))),
            ("GET", r"/api/fs/list", lambda m, b: svc.fs_list(q.get("path", ""))),
            ("POST", r"/api/fs/mkdir", lambda m, b: svc.fs_mkdir(b.get("parent", ""), b.get("name", ""))),
            ("GET", r"/api/settings", lambda m, b: svc.get_settings()),
            ("PUT", r"/api/settings", lambda m, b: svc.put_settings(b)),
            ("POST", r"/api/setup/finish", lambda m, b: svc.finish_setup()),
            ("GET", r"/api/structure", lambda m, b: svc.get_structure()),
            ("PUT", r"/api/structure", lambda m, b: svc.put_structure(b)),
            ("POST", r"/api/structure/build", lambda m, b: svc.build_structure(b.get("selection", {}))),
            ("POST", r"/api/structure/from-school", lambda m, b: svc.school_classes_pull(b)),
            ("GET", r"/api/rooms/([a-z0-9_-]+)/students", lambda m, b: svc.get_students(m.group(1))),
            ("PUT", r"/api/rooms/([a-z0-9_-]+)/students", lambda m, b: svc.put_students(m.group(1), b.get("names", []), b.get("english"))),
            ("GET", r"/api/yearend", lambda m, b: svc.yearend_preview()),
            ("POST", r"/api/yearend", lambda m, b: svc.yearend_run(b)),
            ("POST", r"/api/yearend/server", lambda m, b: svc.yearend_server_run(b)),
            ("GET", r"/api/admin/people", lambda m, b: svc.admin_people(q)),
            ("POST", r"/api/admin/people/disable", lambda m, b: svc.admin_person_disable(b)),
            ("POST", r"/api/admin/people/reset-password", lambda m, b: svc.admin_person_reset_password(b)),
            ("GET", r"/api/admin/grade-setup", lambda m, b: svc.admin_grade_setup()),
            ("POST", r"/api/admin/grade-setup", lambda m, b: svc.admin_grade_setup_save(b)),
            ("GET", r"/api/admin/unseen", lambda m, b: svc.admin_unseen()),
            ("POST", r"/api/admin/seen", lambda m, b: svc.admin_seen()),
            ("POST", r"/api/admin/people", lambda m, b: svc.admin_person_save(b)),
            ("GET", r"/api/admin/classes", lambda m, b: svc.admin_classes()),
            ("POST", r"/api/admin/classes", lambda m, b: svc.admin_class_save(b)),
            ("POST", r"/api/admin/classes/add", lambda m, b: svc.admin_class_add(b)),
            ("GET", r"/api/admin/subjects", lambda m, b: svc.admin_subjects()),
            ("POST", r"/api/admin/subjects", lambda m, b: svc.admin_subject_save(b)),
            ("GET", r"/api/admin/audit", lambda m, b: svc.admin_audit(q)),
            ("GET", r"/api/admin/grade-settings", lambda m, b: svc.admin_grade_settings()),
            ("POST", r"/api/admin/grade-settings", lambda m, b: svc.admin_grade_setting_save(b)),
            ("GET", r"/api/teacher-accounts", lambda m, b: svc.teacher_accounts_overview()),
            ("POST", r"/api/teacher-accounts", lambda m, b: svc.teacher_accounts_create(b)),
            ("GET", r"/api/cover", lambda m, b: svc.cover_overview(q)),
            ("POST", r"/api/cover", lambda m, b: svc.cover_save(b)),
            ("GET", r"/api/cover/timetable", lambda m, b: svc.cover_timetable(q)),
            ("GET", r"/api/class-timetables", lambda m, b: svc.class_timetables_overview()),
            ("POST", r"/api/class-timetables/import", lambda m, b: svc.class_timetables_import(b)),
            ("POST", r"/api/class-timetables/fix-times", lambda m, b: svc.class_timetables_fix_times()),
            ("GET", r"/api/class-timetables/([a-z0-9_-]{1,64})", lambda m, b: svc.class_timetable_get(m.group(1))),
            ("PUT", r"/api/class-timetables/([a-z0-9_-]{1,64})", lambda m, b: svc.class_timetable_save(m.group(1), b)),
            ("POST", r"/api/students/import-all/preview", lambda m, b: svc.students_all_preview(b)),
            ("POST", r"/api/students/import-all", lambda m, b: svc.students_all_import(b)),
            ("POST", r"/api/students/export", lambda m, b: svc.export_students(str(b.get("room_id", "")))),
            ("GET", r"/api/students/all", lambda m, b: svc.all_students()),
            ("POST", r"/api/students/parse", lambda m, b: svc.parse_students(b)),
            ("GET", r"/api/timetable", lambda m, b: svc.get_timetable()),
            ("GET", r"/api/timetable/from-school", lambda m, b: svc.timetable_from_school(False)),
            ("POST", r"/api/timetable/from-school-preview", lambda m, b: svc.timetable_from_school(False, str((b or {}).get("name", ""))[:80])),
            ("POST", r"/api/timetable/from-school", lambda m, b: svc.timetable_from_school(True, str((b or {}).get("name", ""))[:80])),
            ("PUT", r"/api/timetable", lambda m, b: svc.put_timetable(b)),
            ("GET", r"/api/bell", lambda m, b: svc.get_bell()),
            ("PUT", r"/api/bell", lambda m, b: svc.put_bell(b)),
            ("POST", r"/api/bell/reset", lambda m, b: svc.reset_bell()),
            ("GET", r"/api/calendar", lambda m, b: svc.get_calendar()),
            ("PUT", r"/api/calendar", lambda m, b: svc.put_calendar(b)),
            ("POST", r"/api/today/change", lambda m, b: svc.change_today(b)),
            ("GET", r"/api/log/last", lambda m, b: svc.log_last()),
            ("GET", r"/api/log", lambda m, b: svc.log_list(q.get("room", ""), q.get("date", ""), q.get("limit", 200), q.get("from", ""), q.get("to", ""))),
            ("POST", r"/api/log", lambda m, b: svc.log_save(b)),
            ("POST", r"/api/log/([a-z0-9_-]+)/delete", lambda m, b: svc.log_delete(m.group(1))),
            ("GET", r"/api/overview", lambda m, b: svc.overview()),
            ("GET", r"/api/today", lambda m, b: svc.today(q.get("date", ""))),
            ("POST", r"/api/import/legacy", lambda m, b: svc.import_old(b.get("path", ""), b.get("dry_run", False))),
            ("POST", r"/api/backup", lambda m, b: svc.backup()),
            ("GET", r"/api/docs/context", lambda m, b: svc.docs_context(q.get("room", ""), int(q.get("tri", 0)), int(q.get("week", 1)))),
            ("POST", r"/api/docs/lesson-plan", lambda m, b: svc.make_lesson_plan(b)),
            ("POST", r"/api/docs/trimester-plan", lambda m, b: svc.make_trimester_plan(b)),
            ("POST", r"/api/docs/quiz", lambda m, b: svc.make_quiz(b)),
            ("POST", r"/api/docs/quiz-export", lambda m, b: svc.export_quiz(b)),
            ("POST", r"/api/docs/revision", lambda m, b: svc.make_revision(b)),
            ("POST", r"/api/docs/cover-sheet", lambda m, b: svc.make_cover_sheet(b)),
            ("POST", r"/api/docs/certificates", lambda m, b: svc.make_certificates(b)),
            ("POST", r"/api/docs/grading-sheet", lambda m, b: svc.make_grading_sheet(b)),
            ("POST", r"/api/open", lambda m, b: svc.open_file(b.get("path", ""), bool(b.get("folder")))),
            ("GET", r"/api/ai", lambda m, b: svc.ai_state()),
            ("POST", r"/api/ai/save", lambda m, b: svc.ai_save(b)),
            ("POST", r"/api/ai/off", lambda m, b: svc.ai_off()),
            ("POST", r"/api/ai/test", lambda m, b: svc.ai_test(b)),
            ("POST", r"/api/ai/models", lambda m, b: svc.ai_models(b)),
            ("GET", r"/api/ai/prompts", lambda m, b: svc.ai_prompts_get()),
            ("PUT", r"/api/ai/prompts", lambda m, b: svc.ai_prompts_put(b)),
            ("POST", r"/api/ai/chat", lambda m, b: svc.ai_chat(b)),
            ("GET", r"/api/chats", lambda m, b: svc.chats_list()),
            ("POST", r"/api/chats", lambda m, b: svc.chat_save("", b)),
            ("GET", r"/api/chats/([a-z0-9]+)", lambda m, b: svc.chat_get(m.group(1))),
            ("PUT", r"/api/chats/([a-z0-9]+)", lambda m, b: svc.chat_save(m.group(1), b)),
            ("POST", r"/api/chats/([a-z0-9]+)/delete", lambda m, b: svc.chat_delete(m.group(1))),
            ("GET", r"/api/slides/topics", lambda m, b: svc.slide_topics(q.get("grade", ""), int(q.get("tri", 0)))),
            ("POST", r"/api/slides/notebooklm", lambda m, b: svc.notebooklm_prompt(b)),
            ("GET", r"/api/slides/image-config", lambda m, b: svc.image_state()),
            ("PUT", r"/api/slides/image-config", lambda m, b: svc.image_save(b)),
            ("POST", r"/api/slides/image-test", lambda m, b: svc.image_test(b)),
            ("POST", r"/api/slides/image", lambda m, b: svc.slide_image(b)),
            ("POST", r"/api/slides/plan", lambda m, b: svc.slide_plan(b)),
            ("POST", r"/api/slides/build", lambda m, b: svc.slide_build(b)),
            ("POST", r"/api/slides/source", lambda m, b: svc.notebooklm_source(b)),
            ("POST", r"/api/ai/lesson", lambda m, b: svc.ai_generate_lesson(b)),
            ("POST", r"/api/ai/quiz", lambda m, b: svc.ai_generate_quiz(b)),
            ("POST", r"/api/ai/revision", lambda m, b: svc.ai_generate_revision(b)),
            ("POST", r"/api/ai/trimester", lambda m, b: svc.ai_generate_trimester(b)),
            ("GET", r"/api/behavior", lambda m, b: svc.behavior_list(q.get("room", ""))),
            ("POST", r"/api/behavior", lambda m, b: svc.behavior_save(b)),
            ("POST", r"/api/behavior/([a-z0-9_-]+)/done", lambda m, b: svc.behavior_done(m.group(1), bool(b.get("done")))),
            ("POST", r"/api/behavior/([a-z0-9_-]+)/delete", lambda m, b: svc.behavior_delete(m.group(1))),
            ("GET", r"/api/seating", lambda m, b: svc.seating_get(q.get("room", ""))),
            ("PUT", r"/api/seating", lambda m, b: svc.seating_save(b)),
            ("GET", r"/api/update", lambda m, b: svc.check_update()),
            ("POST", r"/api/update/dismiss", lambda m, b: svc.dismiss_update(b.get("version", ""))),
            ("POST", r"/api/update/install", lambda m, b: svc.update_install()),
            ("GET", r"/api/update/progress", lambda m, b: svc.update_progress()),
            ("POST", r"/api/update/launch", lambda m, b: svc.update_launch()),
            ("GET", r"/api/bank", lambda m, b: svc.bank_list(q)),
            ("POST", r"/api/bank", lambda m, b: svc.bank_add(b)),
            ("POST", r"/api/bank/pick", lambda m, b: svc.bank_pick(b)),
            ("GET", r"/api/bank/topics", lambda m, b: svc.bank_topics(q)),
            ("GET", r"/api/bank/basket", lambda m, b: svc.bank_basket()),
            ("PUT", r"/api/bank/basket", lambda m, b: svc.bank_basket_set(b)),
            ("POST", r"/api/bank/exam", lambda m, b: svc.bank_exam(b)),
            ("PUT", r"/api/bank/([a-z0-9]+)", lambda m, b: svc.bank_update(m.group(1), b)),
            ("POST", r"/api/bank/([a-z0-9]+)/delete", lambda m, b: svc.bank_delete(m.group(1))),
            ("GET", r"/api/health", lambda m, b: svc.health()),
            ("POST", r"/api/health/restore", lambda m, b: svc.backup_restore(b)),
            ("GET", r"/api/whats-new", lambda m, b: svc.whats_new(q.get("all") == "1")),
            ("POST", r"/api/whats-new/seen", lambda m, b: svc.mark_whats_new_seen()),
            ("POST", r"/api/update/setting", lambda m, b: svc.set_update_check(bool(b.get("enabled")))),
            ("POST", r"/api/open-url", lambda m, b: svc.open_url(b.get("url", ""))),
            ("GET", r"/api/tasks", lambda m, b: svc.list_tasks()),
            ("POST", r"/api/tasks", lambda m, b: svc.add_task(b)),
            ("POST", r"/api/tasks/([a-z0-9_:-]+)/update", lambda m, b: svc.update_task(m.group(1), b)),
            ("POST", r"/api/tasks/([a-z0-9_:-]+)/delete", lambda m, b: svc.delete_task(m.group(1))),
            ("POST", r"/api/tasks/dismiss", lambda m, b: svc.dismiss_task(b.get("id", ""))),
        ]
        path_found = False
        for verb, pattern, fn in routes:
            m = re.fullmatch(pattern, path)
            if m:
                path_found = True
                if verb == method:
                    if method != "GET" and not _SLOW.match(path):
                        with self.server.write_lock:
                            return self._json(200, fn(m, b))
                    return self._json(200, fn(m, b))
        return self._json(405 if path_found else 404, {"error": "not_found"})

    def _ping(self):
        self.server.last_ping = time.time()
        self.server.seen_ping = True
        return {"ok": True}
