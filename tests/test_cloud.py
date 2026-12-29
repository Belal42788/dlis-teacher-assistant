import json
import os
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore


def _tiny_zip() -> bytes:
    """A real (tiny) Office-style zip: uploads are checked to be what their name says."""
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("ppt/presentation.xml", "<x/>")
    return out.getvalue()


class TestCloud(unittest.TestCase):
    def test_sign_in_role_and_test_against_a_fake_server(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app.server.service import Service
        seen = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _go(self, body=None):
                seen.append((self.command, self.path, self.headers.get("apikey"), self.headers.get("Authorization")))
                if self.path.startswith("/auth/v1/token?grant_type=password"):
                    if body.get("password") == "unconfirmed":
                        out, code = {"error_code": "email_not_confirmed", "msg": "Email not confirmed"}, 400
                    elif body.get("password") == "limit":
                        out, code = {"error_code": "over_email_send_rate_limit", "msg": "email rate limit exceeded"}, 429
                    elif body.get("password") != "good":
                        out, code = {"error_description": "Invalid login"}, 400
                    else:
                        out, code = {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "user": {"id": "u1"}}, 200
                elif self.path.startswith("/auth/v1/token?grant_type=refresh_token"):
                    out, code = {"access_token": "AT2", "refresh_token": "RT2", "expires_in": 3600}, 200
                elif self.path.startswith("/auth/v1/user"):
                    out, code = {"id": "u1"}, 200                         # who is signed in: a real server always answers this
                elif self.path.startswith("/rest/v1/profiles"):
                    out, code = [{"role": "teacher", "full_name": "T"}], 200
                else:
                    out, code = [], 200
                raw = json.dumps(out).encode()
                self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def do_GET(self): self._go()
            def do_POST(self): self._go(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"))

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                self.assertEqual(svc.get_cloud(), {"url": "", "configured": False, "host": "", "school": "", "key_set": False, "email": "", "signed_in": False, "uid": "", "role": "", "head_of": "", "it": False, "mode": "", "managed": False, "state": ""})
                with self.assertRaises(AppError):
                    svc.put_cloud({"url": "not a url"})
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "ANON"})
                with self.assertRaises(AppError) as cm:
                    svc.cloud_login({"email": "a@b.c", "password": "bad"})
                self.assertEqual(cm.exception.code, "cloud_bad_login")
                for pw, want in (("unconfirmed", "cloud_email_unconfirmed"), ("limit", "cloud_rate_limited")):   # each failure gets its own message
                    with self.assertRaises(AppError) as cm:
                        svc.cloud_login({"email": "a@b.c", "password": pw})
                    self.assertEqual(cm.exception.code, want)
                out = svc.cloud_login({"email": "a@b.c", "password": "good"})
                self.assertEqual((out["signed_in"], out["role"], out["mode"]), (True, "teacher", "online"))
                self.assertNotIn("good", (svc._cloud_path()).read_text())            # the password is never saved
                self.assertEqual(svc.get_cloud()["url"], "")                          # a teacher never sees the server's address
                with self.assertRaises(AppError):
                    svc.cloud_code_make()
                self.assertTrue(svc.cloud_test()["ok"])
                self.assertIn(("GET", "/rest/v1/profiles?select=role,full_name&id=eq.u1&limit=1", "ANON", "Bearer AT"), seen)   # asked for by id: an administrator can read every profile
                svc2 = Service(); svc2.store = DataStore(d)                           # a new start stays signed in through the refresh token
                self.assertTrue(svc2.cloud_test()["ok"])
                self.assertTrue(any("refresh_token" in p for _m, p, _k, _a in seen))
                svc.cloud_logout(); self.assertFalse(svc.get_cloud()["signed_in"])
        finally:
            srv.shutdown()

    def test_the_rotating_refresh_token_is_kept_so_a_restart_stays_signed_in(self):
        """Supabase throws a refresh token away the moment it is used and hands out a new one. Whatever the app does with the server, the newest one must be on disk."""
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app.server.service import Service
        live = {"tok": "R0"}                      # the only refresh token the server still accepts

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _go(self, body=None):
                out, code = [], 200
                if self.path.startswith("/auth/v1/token?grant_type=password"):
                    out = {"access_token": "AT", "refresh_token": live["tok"], "expires_in": 1, "user": {"id": "u1"}}      # expires at once: every call refreshes
                elif self.path.startswith("/auth/v1/token?grant_type=refresh_token"):
                    if body.get("refresh_token") != live["tok"]:
                        out, code = {"error_code": "refresh_token_not_found", "msg": "Invalid Refresh Token"}, 400
                    else:
                        live["tok"] = "R" + str(int(live["tok"][1:]) + 1)
                        out = {"access_token": "AT" + live["tok"], "refresh_token": live["tok"], "expires_in": 1}
                elif self.path.startswith("/auth/v1/user"):
                    out = {"id": "u1"}
                elif self.path.startswith("/rest/v1/profiles"):
                    out = [{"role": "teacher", "full_name": "T"}]
                raw = json.dumps(out).encode()
                self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def do_GET(self): self._go()
            def do_POST(self): self._go(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"))

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "ANON"})
                svc.cloud_login({"email": "a@b.c", "password": "good"})
                for _ in range(3):
                    svc._cloud_client().select("announcements")               # each one refreshes and rotates the token; none of them is cloud_login or cloud_test
                self.assertEqual(svc._cloud_cfg()["refresh"], live["tok"])
                svc2 = Service(); svc2.store = DataStore(d)                    # the app is closed and opened again
                self.assertTrue(svc2.cloud_test()["ok"])
                # a sign-in that really ran out says so, and it is not called a wrong password
                live["tok"] = "R99"
                svc3 = Service(); svc3.store = DataStore(d)
                with self.assertRaises(AppError) as cm:
                    svc3.cloud_test()
                self.assertEqual(cm.exception.code, "cloud_session_expired")
                self.assertFalse(svc3.get_cloud()["signed_in"])                # the program stops saying "signed in": the sign-in form comes back (no Sign out, Sign in dance)
                self.assertEqual(svc3.get_cloud()["email"], "a@b.c")
                # another copy of the program renewed it and saved the newer token: this copy follows it instead of giving up
                svc3.cloud_login({"email": "a@b.c", "password": "good"})
                stale = svc3._cloud_client(); stale.access_until = 0
                cfg = svc3._cloud_cfg(); live["tok"] = "R50"; cfg["refresh"] = "R50"; svc3._cloud_save(cfg)
                self.assertEqual(stale.select("announcements"), [])
                self.assertEqual(svc3._cloud_cfg()["refresh"], live["tok"])
        finally:
            srv.shutdown()

    def test_the_saved_sign_in_stays_on_this_computer_and_survives_a_failed_save(self):
        """The data folder can be synced, copied or restored from a backup: a copied refresh token is a dead one. So it lives in this computer's own file, and a failure to save it never breaks the request."""
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from unittest import mock
        from app.server import cloud_service
        from app.server.service import Service
        live = {"tok": "R0", "down": False}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _go(self, body=None):
                out, code = [], 200
                if live["down"]:
                    self.send_response(503); self.send_header("Content-Length", "0"); self.end_headers(); return
                if self.path.startswith("/auth/v1/token?grant_type=password"):
                    out = {"access_token": "AT", "refresh_token": live["tok"], "expires_in": 1, "user": {"id": "u1"}}
                elif self.path.startswith("/auth/v1/token?grant_type=refresh_token"):
                    if body.get("refresh_token") != live["tok"]:
                        out, code = {"error_code": "refresh_token_not_found", "msg": "Invalid Refresh Token"}, 400
                    else:
                        live["tok"] = "R" + str(int(live["tok"][1:]) + 1)
                        out = {"access_token": "AT", "refresh_token": live["tok"], "expires_in": 1}
                elif self.path.startswith("/auth/v1/user"):
                    out = {"id": "u1"}
                elif self.path.startswith("/rest/v1/profiles"):
                    out = [{"role": "teacher", "full_name": "T"}]
                raw = json.dumps(out).encode()
                self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def do_GET(self): self._go()
            def do_POST(self): self._go(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"))

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "ANON"})
                self.assertEqual(svc.get_cloud()["state"], "")
                svc.cloud_login({"email": "a@b.c", "password": "good"})
                svc._cloud_client().select("announcements")
                self.assertNotIn("refresh", json.loads(svc._cloud_path().read_text()))         # not in the data folder
                self.assertTrue(cloud_service._session_file().is_file())
                self.assertEqual(cloud_service._session_read()[str(svc.store.root)]["refresh"], live["tok"])
                self.assertEqual(svc.get_cloud()["state"], "ok")
                # the data folder copied to another computer carries no sign-in
                with tempfile.TemporaryDirectory() as other, tempfile.TemporaryDirectory() as home2:
                    import shutil
                    shutil.copytree(d, other, dirs_exist_ok=True)
                    with mock.patch.dict(os.environ, {"DLIS_APP_HOME": home2}):
                        far = Service(); far.store = DataStore(other)
                        self.assertFalse(far.get_cloud()["signed_in"])
                # one connection object even when two threads ask at once
                got = []
                svc._cloud_live = None
                ts = [threading.Thread(target=lambda: got.append(svc._cloud_client())) for _ in range(8)]
                [t.start() for t in ts]; [t.join() for t in ts]
                self.assertEqual(len({id(c) for c in got}), 1)
                # a save that fails does not break the request that renewed the token
                with mock.patch.object(cloud_service, "_session_write", return_value=False), mock.patch.object(type(svc.store), "write_json", side_effect=AppError("disk_error", "x", status=507)):
                    self.assertEqual(svc._cloud_client().select("announcements"), [])
                # an older program kept the token in cloud.json: it is used once and then moved to this computer's file
                with tempfile.TemporaryDirectory() as old, tempfile.TemporaryDirectory() as home3:
                    with mock.patch.dict(os.environ, {"DLIS_APP_HOME": home3}):
                        live["tok"] = "R7"
                        o = Service(); o.store = DataStore(old)
                        (o.store.root / "cloud.json").write_text(json.dumps({"url": f"http://127.0.0.1:{srv.server_port}", "key": "ANON", "refresh": "R7", "role": "teacher"}))
                        self.assertTrue(o.get_cloud()["signed_in"])
                        self.assertTrue(o.cloud_check()["state"] == "ok")
                        self.assertNotIn("refresh", json.loads((o.store.root / "cloud.json").read_text()))
                        self.assertEqual(cloud_service._session_read()[str(o.store.root)]["refresh"], live["tok"])
                        # the server is unreachable: say so, keep the sign-in
                        live["down"] = True
                        o._cloud_live.access_until = 0
                        self.assertEqual(o.cloud_check()["state"], "offline")
                        self.assertTrue(o.get_cloud()["signed_in"])
                        live["down"] = False
                        # the server really refuses it: the state says ended and the sign-in is cleared
                        live["tok"] = "R99"; o._cloud_live.access_until = 0
                        self.assertFalse(o.cloud_check()["signed_in"])
                        self.assertIn("ended", (cloud_service.paths.app_support_dir() / "cloud.log").read_text())
        finally:
            srv.shutdown()

    def test_school_code_round_trip(self):
        from app.server.service import Service
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            adm = Service(); adm.store = DataStore(a)
            adm.put_cloud({"url": "https://abc.supabase.co", "key": "ANONKEY", "school": "DLIS"})
            cfg = adm._cloud_cfg(); cfg["role"] = "admin"; adm._cloud_save(cfg)
            code = adm.cloud_code_make()["code"]
            self.assertTrue(code.startswith("DLIS-"))
            tch = Service(); tch.store = DataStore(b)
            r = tch.cloud_join({"code": " " + code[:20] + "\n" + code[20:]})        # spaces and line breaks from copy/paste are fine
            self.assertEqual((r["configured"], r["school"], r["url"]), (True, "DLIS", ""))
            self.assertEqual(tch._cloud_cfg()["key"], "ANONKEY")
            with self.assertRaises(AppError):
                tch.cloud_join({"code": "DLIS-nonsense"})
            self.assertFalse(tch.cloud_forget_school()["configured"])

    def test_announcements_admin_posts_teacher_cannot(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app.server.service import Service
        role = {"v": "admin"}; rows = []; sent = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _out(self, out, code=200):
                raw = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def _body(self): return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            def do_GET(self):
                if self.path.startswith("/auth/v1/user"): return self._out({"id": "u1"})
                if self.path.startswith("/rest/v1/profiles"): return self._out([{"role": role["v"]}])
                if self.path.startswith("/rest/v1/announcements"): return self._out(rows)
                self._out([])
            def do_POST(self):
                b = self._body()
                if "grant_type" in self.path: return self._out({"access_token": "AT", "refresh_token": "RT", "expires_in": 3600})
                sent.append(b); rows.extend({"id": "11111111-1111-1111-1111-111111111111", "starts_on": "2020-01-01", "ends_on": None, **r} for r in b); self._out(b)
            def do_DELETE(self):
                sent.append(self.path); rows.clear(); self._out([])

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                self.assertFalse(svc.list_announcements()["connected"])
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "K"})
                svc.cloud_login({"email": "a@b.c", "password": "x"})
                with self.assertRaises(AppError):
                    svc.post_announcement({"title": "", "audience": "all"})
                with self.assertRaises(AppError):
                    svc.post_announcement({"title": "Hi", "audience": "nobody"})
                out = svc.post_announcement({"title": "  Trip   day ", "body": "Bring food", "audience": "parents", "starts_on": "2020-01-01", "ends_on": ""})
                self.assertEqual(sent[0][0]["title"], "Trip day"); self.assertNotIn("ends_on", sent[0][0])
                self.assertTrue(out["connected"] and len(out["items"]) == 1 and out["items"][0]["active"])
                svc.delete_announcement("11111111-1111-1111-1111-111111111111")
                self.assertEqual(sent[-1], "/rest/v1/announcements?id=eq.11111111-1111-1111-1111-111111111111")
                role["v"] = "teacher"; svc.cloud_login({"email": "a@b.c", "password": "x"})
                with self.assertRaises(AppError) as cm:
                    svc.post_announcement({"title": "x", "audience": "all"})
                self.assertEqual(cm.exception.code, "cloud_admin_only")
        finally:
            srv.shutdown()

    def test_publications_need_approval_and_pictures_are_shrunk(self):
        import base64, io, threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from PIL import Image
        from app.server.service import Service
        log = []; rows = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _out(self, out, code=200):
                raw = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def _raw(self): return self.rfile.read(int(self.headers.get("Content-Length", 0)))
            def do_GET(self):
                self._out({"id": "u1"} if "/auth/v1/user" in self.path else [{"role": "teacher"}] if "/profiles" in self.path else (rows if "/publications" in self.path else []))
            def do_POST(self):
                raw = self._raw()
                if "grant_type" in self.path: return self._out({"access_token": "AT", "refresh_token": "RT", "expires_in": 3600})
                if "/storage/" in self.path: log.append(("up", self.path, len(raw))); return self._out({})
                if "/rpc/" in self.path: return self._out("")                               # «which department do I lead?»: nobody
                b = json.loads(raw); log.append(("ins", b)); rows.extend({"id": "22222222-2222-2222-2222-222222222222", **r} for r in b); self._out(b)
            def do_PATCH(self): log.append(("patch", self.path, json.loads(self._raw()))); self._out({})

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "K"}); svc.cloud_login({"email": "t@b.c", "password": "x"})
                with self.assertRaises(AppError) as cm:
                    svc.add_publication({"class_id": "g4-a", "kind": "quiz", "title": "Q1", "url": "https://x.com/q"})
                self.assertEqual(cm.exception.code, "quiz_needs_date")
                with self.assertRaises(AppError):
                    svc.add_publication({"class_id": "g4-a", "kind": "link", "title": "Video", "url": "javascript:alert(1)"})
                svc.add_publication({"class_id": "g4-a", "kind": "link", "title": "Video", "url": "https://youtu.be/x"})
                ins = [x for x in log if x[0] == "ins"][-1][1][0]
                self.assertEqual((ins["approved"], ins["class_id"]), (False, "g4-a"))   # never visible before the teacher approves
                svc.add_publication({"class_id": "g4-a", "kind": "quiz", "title": "Q1", "url": "https://x.com/q", "visible_from": "2026-11-05"})
                self.assertTrue([x for x in log if x[0] == "ins"][-1][1][0]["visible_from"].startswith("2026-11-05T00:00:00"))
                svc.add_publication({"class_id": "g4-a", "kind": "presentation", "title": "Slides", "file": {"filename": "a b.pptx", "data_b64": base64.b64encode(_tiny_zip()).decode()}})
                self.assertTrue(any(x[0] == "up" and "/object/files/g4-a/" in x[1] for x in log))
                before = len(log)
                for bad in ("page.html", "pic.svg", "run.exe", "x.js", "noext"):       # families open these files: only documents and pictures go through
                    with self.assertRaises(AppError, msg=bad):
                        svc.add_publication({"class_id": "g4-a", "kind": "other", "title": "Bad", "file": {"filename": bad, "data_b64": base64.b64encode(b"<script>alert(1)</script>").decode()}})
                with self.assertRaises(AppError):                                       # a «picture» that is not one
                    svc.add_publication({"class_id": "g4-a", "kind": "other", "title": "Bad", "file": {"filename": "p.png", "data_b64": base64.b64encode(b"not a picture").decode()}})
                self.assertEqual(len(log), before, "a refused file must not reach the server")
                svc.set_publication("22222222-2222-2222-2222-222222222222", {"approved": True})
                self.assertEqual([x for x in log if x[0] == "patch"][-1][2], {"approved": True})
                # one file for all the classes of a grade: uploaded once, one item per class, visible at once
                ups = len([x for x in log if x[0] == "up"])
                svc.add_publication({"class_ids": ["g4-a", "g4-b"], "kind": "presentation", "title": "Deck", "approved": True, "file": {"filename": "d.pptx", "data_b64": base64.b64encode(_tiny_zip()).decode()}})
                self.assertEqual(len([x for x in log if x[0] == "up"]), ups + 1)
                two = [x[1][0] for x in log if x[0] == "ins"][-2:]
                self.assertEqual(([x["class_id"] for x in two], two[0]["file_path"] == two[1]["file_path"], {x["approved"] for x in two}), (["g4-a", "g4-b"], True, {True}))
                # a short message for the students: words, no file or link
                svc.add_publication({"class_id": "g4-a", "kind": "message", "title": "Hi", "body": "  Bring   a pen\nand the book ", "week": 9, "trimester": 0})
                msg = [x[1][0] for x in log if x[0] == "ins"][-1]
                self.assertEqual((msg["body"], msg["week"], "url" in msg, "file_path" in msg), ("Bring a pen\nand the book", 9, False, False))
                with self.assertRaises(AppError):
                    svc.add_publication({"class_id": "g4-a", "kind": "message", "title": "Hi", "body": "  "})
                # announcement picture: big photo becomes a small jpeg
                im = Image.new("RGB", (4000, 3000), (200, 30, 30)); buf = io.BytesIO(); im.save(buf, "PNG")
                from app.server.announcements_service import _small_jpeg
                out = Image.open(io.BytesIO(_small_jpeg(base64.b64encode(buf.getvalue()).decode())))
                self.assertEqual((out.format, max(out.size)), ("JPEG", 1280))
                with self.assertRaises(AppError):
                    _small_jpeg(base64.b64encode(b"not a picture").decode())
        finally:
            srv.shutdown()

    def test_parents_are_blocked_and_codes_are_made_once(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app.server.service import Service
        role = {"v": "parent"}; posted = []; patched = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _out(self, out):
                raw = json.dumps(out).encode(); self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
            def do_GET(self): self._out({"id": "u1"} if "/auth/v1/user" in self.path else [{"role": role["v"]}] if "/profiles" in self.path else [])
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if "grant_type" in self.path: return self._out({"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "user": {"id": "u1"}})
                posted.append((self.path.split("?")[0], body)); self._out(body)
            def do_PATCH(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                patched.append((self.path, body)); self._out([])

        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                svc = Service(); svc.store = DataStore(d)
                svc.put_cloud({"url": f"http://127.0.0.1:{srv.server_port}", "key": "K"})
                with self.assertRaises(AppError) as cm:
                    svc.cloud_login({"email": "p@b.c", "password": "x"})
                self.assertEqual(cm.exception.code, "cloud_parent_blocked")
                self.assertFalse(svc.get_cloud()["signed_in"])                       # a parent never stays signed in to the teachers' program
                role["v"] = "student"
                with self.assertRaises(AppError) as cm:
                    svc.cloud_login({"email": "s@b.c", "password": "x"})
                self.assertEqual(cm.exception.code, "cloud_parent_blocked")          # nor does a student
                role["v"] = "admin"; svc.cloud_login({"email": "a@b.c", "password": "x"})
                svc.build_structure({"kg1": ["A"], "g4": ["A"]}); svc.put_students("g4-a", ["Ali Hassan", "Sara Omar"])
                r1 = svc.prepare_codes()
                codes1 = [row for path, rows in posted if path.endswith("/activation_codes") for row in rows]
                n1 = len(codes1)
                self.assertGreaterEqual(n1, 2)
                self.assertTrue(all(len(c["code"]) == 8 for c in codes1) and len({c["code"] for c in codes1}) == n1)
                self.assertTrue(r1["path"].endswith("Parent_Codes.docx"))
                kinds = [c["kind"] for c in codes1]
                self.assertEqual(kinds.count("student"), 2)                              # the two Grade 4 students get their own login code; KG children (the ready-made roster) do not
                self.assertGreaterEqual(kinds.count("parent"), 4)
                self.assertTrue(all(c["max_uses"] == 1 for c in codes1 if c["kind"] == "student"))
                self.assertEqual(r1["student_logins"], 2)
                stamped = [c for p, b in patched if "/activation_codes" in p for c in p.split("code=in.(")[1].split(")")[0].split(",")]
                self.assertEqual(set(stamped), {c["code"] for c in codes1})                         # every printed code got its print date and a month's life
                self.assertTrue(all(b["expires_at"] > b["printed_at"] for p, b in patched))
                studs = [row for path, rows in posted if path.endswith("/students") for row in rows]
                self.assertTrue(studs and all(r.get("display_name_en") for r in studs), "the server gets the English spelling of every student too")
                svc.prepare_codes()                                                   # running it again changes nothing for old students
                self.assertEqual(len([row for path, rows in posted if path.endswith("/activation_codes") for row in rows]), n1)
                tt = svc.store.load_timetable(); tt.grid = {"Sunday": {"1": "g4-a", "2": "g4-a"}, "Monday": {"1": "", "2": "kg1-a"}}; svc.store.save_timetable(tt)
                svc.put_settings({"teacher_name": "Mr Omar", "subject": "ICT"})
                role["v"] = "teacher"; svc.cloud_login({"email": "t@b.c", "password": "x"})
                mine = [row for path, rows in posted if path.endswith("/teacher_classes") for row in rows]     # signing in tells the server which classes this teacher has
                self.assertEqual(sorted(r["class_id"] for r in mine), ["g4-a", "kg1-a"])
                self.assertTrue(all(r["teacher_id"] == "u1" and r["subject"] == "ICT" and r["teacher_name"] == "Mr Omar" for r in mine))
                self.assertFalse(any("name" in r and r["name"] for r in mine))                                  # never a student name
                with self.assertRaises(AppError):
                    svc.prepare_codes()
        finally:
            srv.shutdown()


class TestUsageNotes(unittest.TestCase):
    def test_usage_counts_and_notes_stay_local(self):
        from app.server.service import Service
        old = os.environ.get("DLIS_APP_HOME")
        self.addCleanup(lambda: os.environ.pop("DLIS_APP_HOME", None) if old is None else os.environ.__setitem__("DLIS_APP_HOME", old))
        with tempfile.TemporaryDirectory() as d:
            os.environ["DLIS_APP_HOME"] = d
            svc = Service(); svc.store = DataStore(d + "/data")
            for pg in ("today", "today", "docs", "evil"):
                svc.record_usage(pg)
            svc.add_feedback({"page": "docs", "text": "  The quiz tab is hard to find "})
            with self.assertRaises(AppError):
                svc.add_feedback({"text": " "})
            out = svc.export_feedback()
            txt = open(out["path"], encoding="utf-8").read()
            self.assertIn("today: 2", txt); self.assertIn("docs: 1", txt); self.assertNotIn("evil", txt)
            self.assertIn("The quiz tab is hard to find", txt)


class TestOneStudentOneCode(unittest.TestCase):
    def test_names_on_the_server_are_found_before_new_codes_are_made(self):
        from app.server.codes_service import CodesMixin

        class C:
            def select(self, t, q):
                if t == "students":
                    return [{"code": "sA", "display_name": "علي حسن", "display_name_en": "Ali Hassan"}, {"code": "sB", "display_name": "علي حسن", "display_name_en": "Ali Hassan"},
                            {"code": "sC", "display_name": "سارة عمر", "display_name_en": ""}]
                if t == "parent_students": return [{"student_code": "sB"}]
                if t == "activation_codes":
                    return [{"code": "P1", "student_code": "sA", "kind": "parent"}, {"code": "P2", "student_code": "sB", "kind": "parent"}, {"code": "S2", "student_code": "sB", "kind": "student"}]
                return []
        got = CodesMixin._server_students(CodesMixin(), C(), "g4-a")
        self.assertEqual(got["علي حسن"], {"code": "sB", "parent": "P2", "student": "S2"})         # two copies of one name: the one a parent already uses is kept
        self.assertEqual(got["ali hassan"]["code"], "sB")
        self.assertEqual(got["ساره عمر"], {"code": "sC", "parent": "", "student": ""})             # a student with no code yet is still the same student

    def test_a_grade_never_goes_to_a_guessed_child(self):
        from app.core.people import pick_person
        kids = [("a", "محمد أحمد"), ("b", "محمد أحمد علي"), ("c", "سارة عمر حسن")]
        self.assertEqual(pick_person(kids, "محمد أحمد"), ("a", False))              # the full name wins over a longer one that contains it
        self.assertEqual(pick_person(kids, "سارة عمر"), ("c", False))               # fewer words, still one child
        self.assertEqual(pick_person([("a", "محمد أحمد علي"), ("b", "محمد أحمد حسن")], "محمد أحمد"), (None, True))     # two fit: ask, do not guess
        self.assertEqual(pick_person([("a", "علياء محمد")], "علي محمد"), (None, False))        # a different name is not matched by its letters
        self.assertEqual(pick_person(kids, "علي"), (None, False))                     # one word is never enough
        self.assertEqual(pick_person(kids, "", "  "), (None, False))

    def test_signing_in_only_adds_links_and_never_removes_them(self):
        from app.core.errors import AppError
        from app.server.service import Service
        calls = []

        class C:
            def select(self, t, q): return [{"class_id": "old-class", "subject": "ICT"}]           # the server already links the teacher to a class
            def insert(self, t, row):
                calls.append(("insert", row["class_id"]))
                if row["class_id"] == "g4-a": raise AppError("cloud_error", "new row violates row-level security policy", status=403)
                return [row]
            def upsert(self, *a): calls.append(("upsert",))
            def delete(self, *a): calls.append(("delete",))
        with tempfile.TemporaryDirectory() as d:
            svc = Service(); svc.store = DataStore(d)
            svc._cloud_cfg = lambda: {"role": "teacher", "uid": "u1"}
            svc._cloud_client = lambda: C()
            svc.build_structure({"kg1": ["A"], "g4": ["A"]}); svc.put_settings({"teacher_name": "Mr Omar", "subject": "ICT"})
            tt = svc.store.load_timetable(); tt.grid = {}; svc.store.save_timetable(tt)
            self.assertEqual(svc.cloud_sync_classes(), {"classes": 1, "added": 0, "skipped": []})        # an empty local timetable removes nothing
            tt.grid = {"Sunday": {"1": "g4-a", "2": "kg1-a"}}; svc.store.save_timetable(tt)
            r = svc.cloud_sync_classes()
            self.assertEqual((r["added"], r["skipped"]), (1, ["g4-a"]))                                    # a class the school timetable does not give them is skipped, the rest goes through
            self.assertFalse([c for c in calls if c[0] in ("delete", "upsert")])


if __name__ == "__main__":
    unittest.main()


class TestStudentNames(unittest.TestCase):
    def test_typed_name_and_old_copies(self):
        from app.core.translit import to_arabic
        from app.server.cloud_service import _typed_name
        from app.server.codes_service import CodesMixin
        self.assertEqual(_typed_name(to_arabic("Belal Ahmed"), "Belal Ahmed"), "Belal Ahmed")        # typed in English: the machine's Arabic is not shown as typed
        self.assertEqual(_typed_name("بلال أحمد", "Belal Ahmed"), "بلال أحمد")                          # typed in Arabic: kept
        self.assertEqual(_typed_name("بلال أحمد", ""), "بلال أحمد")

        class C:
            def __init__(self): self.calls = []
            def select(self, t, q):
                self.calls.append(("select", t, q))
                if t == "students": return [{"code": "new"}, {"code": "old-free"}, {"code": "old-used"}]
                if t == "parent_students": return [{"student_code": "old-used"}]
                return []
            def update(self, t, q, row): self.calls.append(("update", t, q, row))
            def delete(self, t, q): self.calls.append(("delete", t, q))
        c = C()
        self.assertEqual(CodesMixin._archive_stale_students(c, {"g4-a"}, {"new"}), (1, 1))         # the unused old copy is archived, the one a parent already uses stays as it is
        self.assertEqual([x for x in c.calls if x[0] == "update"][0][:3], ("update", "students", "code=in.(old-free)"))
        self.assertEqual(list([x for x in c.calls if x[0] == "update"][0][3]), ["archived_at"])
        self.assertFalse([x for x in c.calls if x[0] == "delete"])                                   # nothing is ever deleted
        self.assertIn("archived_at=is.null", [x for x in c.calls if x[0] == "select" and x[1] == "students"][0][2])   # already archived ones are not archived again
        self.assertEqual(CodesMixin._archive_stale_students(C(), set(), set()), (0, 0))                 # a class without a local list is never emptied
