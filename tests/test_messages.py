"""The teacher's side of the conversations with the families, against a fake school server that keeps its rows in memory."""
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore

TH1, TH2, M1, M2, REP = ("00000000-0000-0000-0000-00000000000%d" % i for i in (1, 2, 3, 4, 5))
ROLE = {"v": "teacher"}


def make_db():
    return {
        "threads": [{"id": TH1, "kind": "parent_teacher", "teacher_id": "u1", "student_code": "s1", "last_at": "2026-11-20T10:00:00Z"}],
        "messages": [{"id": M1, "thread_id": TH1, "sender_id": "p9", "sender_role": "parent", "sender_name": "", "body": "Hello teacher", "hidden": False, "created_at": "2026-11-20T10:00:00Z"}],
        "students": [{"code": "s1", "display_name": "Ali", "class_id": "g4-a", "grade_id": "g4"}, {"code": "s2", "display_name": "Mona", "class_id": "g4-a", "grade_id": "g4"},
                     {"code": "k1", "display_name": "Kid", "class_id": "kg1-a", "grade_id": "kg1"}],
        "teacher_classes": [{"teacher_id": "u1", "class_id": "g4-a", "subject": "ICT", "teacher_name": "Mr T"}, {"teacher_id": "u1", "class_id": "kg1-a", "subject": "ICT", "teacher_name": "Mr T"}],
        "thread_reads": [], "message_reports": [{"id": REP, "message_id": M1, "reporter_id": "p9", "reason": "rude", "status": "open", "created_at": "2026-11-21T10:00:00Z"}],
    }


class Fake(BaseHTTPRequestHandler):
    db: dict = {}
    seen: list = []
    nocol = False                  # a school server that has not had the file part of schema.sql: it does not know the column

    def log_message(self, *a): pass

    def _send(self, out, code=200):
        raw = json.dumps(out).encode(); self.send_response(code); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _rows(self, table, qs):
        rows = list(self.db.get(table, []))
        for col, vals in qs.items():
            v = vals[0]
            if v.startswith("eq."): rows = [r for r in rows if str(r.get(col)) == v[3:]]
            elif v.startswith("in."): rows = [r for r in rows if str(r.get(col)) in v[4:-1].split(",")]
            elif v.startswith("neq."): rows = [r for r in rows if str(r.get(col)) != v[4:]]
        return rows

    def do_GET(self):
        u = urllib.parse.urlparse(self.path); qs = urllib.parse.parse_qs(u.query); self.seen.append(("GET", self.path))
        if u.path == "/rest/v1/profiles": return self._send([{"role": ROLE["v"], "full_name": ""}])
        if self.nocol and "attachment_name" in u.query: return self._send({"code": "42703", "message": "column messages.attachment_name does not exist"}, 400)
        rows = self._rows(u.path.split("/rest/v1/")[1], qs)
        if "order" in qs and qs["order"][0].startswith("created_at"):
            rows.sort(key=lambda r: r["created_at"], reverse=qs["order"][0].endswith("desc"))
        self._send(rows)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"); self.seen.append(("POST", self.path, body))
        if "grant_type=password" in self.path: return self._send({"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "user": {"id": "u1"}})
        if not body: return self._send([], 201)
        table = self.path.split("/rest/v1/")[1].split("?")[0]; row = dict(body[0])
        if table == "threads": row.update(id=TH2, last_at="2026-11-24T09:00:00Z")
        if table == "messages" and row.get("id") and any(m["id"] == row["id"] for m in self.db["messages"]):
            return self._send({"code": "23505", "message": "duplicate key value violates unique constraint"}, 409)       # the same id twice: the server keeps the first
        if table == "messages": row.update(id=row.get("id") or "00000000-0000-0000-0000-0000000000aa", sender_id="u1", sender_role="teacher", sender_name="Mr T", hidden=False, created_at="2026-11-24T09:05:00Z")
        if table == "thread_reads": self.db["thread_reads"] = [r for r in self.db["thread_reads"] if r["thread_id"] != row["thread_id"]]
        self.db.setdefault(table, []).append(row); self._send([row], 201)

    def do_PATCH(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"); self.seen.append(("PATCH", self.path, body))
        u = urllib.parse.urlparse(self.path)
        for r in self._rows(u.path.split("/rest/v1/")[1], urllib.parse.parse_qs(u.query)): r.update(body)
        self._send({})


class TestMessages(unittest.TestCase):
    def setUp(self):
        from app.server.service import Service
        Fake.db, Fake.seen = make_db(), []
        # the hub's own worker polls every few seconds; here it asks once and then sleeps, so it cannot refresh the list at the same moment as a test does
        from unittest import mock
        for name in ("POLL_FAST", "POLL_SLOW"):
            p = mock.patch(f"app.server.msg_hub.{name}", 3600); p.start(); self.addCleanup(p.stop)
        self.srv = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.home = tempfile.TemporaryDirectory(); self._old_home = os.environ.get("DLIS_APP_HOME")      # the saved sign-in is one file per computer: never the real one
        os.environ["DLIS_APP_HOME"] = self.home.name
        self.tmp = tempfile.TemporaryDirectory(); self.svc = Service(); self.svc.store = DataStore(self.tmp.name)
        ROLE["v"] = "teacher"; self.svc.put_cloud({"url": f"http://127.0.0.1:{self.srv.server_port}", "key": "ANON"}); self.svc.cloud_login({"email": "t@x.com", "password": "pw"})

    def tearDown(self):
        hub = self.svc._hub(); hub.stop.set()
        if hub.worker:
            hub.worker.join(5)                    # the hub may be saving its copy to the folder this moment: wait for it before the folder is removed
        self.srv.shutdown(); self.srv.server_close()
        shutil.rmtree(self.tmp.name, ignore_errors=True)
        for d in (self.tmp, self.home):
            try:
                d.cleanup()
            except OSError:
                pass
        if self._old_home is None:
            os.environ.pop("DLIS_APP_HOME", None)
        else:
            os.environ["DLIS_APP_HOME"] = self._old_home

    def test_inbox_unread_and_reading(self):
        d = self.svc.msg_threads()
        self.assertEqual((d["connected"], d["unread"], len(d["threads"])), (True, 1, 1))
        th = d["threads"][0]
        self.assertEqual((th["student_name"], th["kind"], th["last_body"], th["unread"]), ("Ali", "parent_teacher", "Hello teacher", True))
        self.assertEqual(self.svc.msg_thread(TH1)["messages"][0]["mine"], False)
        self.svc.msg_read({"thread_id": TH1})
        self.assertEqual(self.svc.msg_unread(), {"unread": 0, "unread_msgs": 0, "reports": 0})                        # answered or read: no longer waiting
        self.svc.msg_send({"thread_id": TH1, "body": "  Thank you  "})
        sent = [s for s in Fake.seen if s[0] == "POST" and "/messages" in s[1]][0][2]
        self.assertEqual(sent, [{"thread_id": TH1, "body": "Thank you"}])               # trimmed, and nothing else (the server stamps who wrote it)
        self.assertTrue(self.svc.msg_thread(TH1)["messages"][-1]["mine"])

    def test_a_message_sent_again_with_the_same_id_is_stored_once(self):
        mid = "00000000-0000-0000-0000-0000000000bb"
        first = self.svc.msg_send({"thread_id": TH1, "body": "Once", "id": mid})["message"]
        self.assertEqual(first["id"], mid)
        again = self.svc.msg_send({"thread_id": TH1, "body": "Once", "id": mid})["message"]          # «try again» after an answer that was lost: it did arrive
        self.assertEqual((again["id"], again["body"], again["mine"]), (mid, "Once", True))
        self.assertEqual([m["body"] for m in Fake.db["messages"]].count("Once"), 1)
        self.assertEqual([m["id"] for m in self.svc.msg_thread(TH1)["messages"]].count(mid), 1)       # and the local copy shows it once

    def test_a_message_with_a_file_shows_the_file_name_and_an_old_server_still_works(self):
        Fake.db["messages"][0].update(body="", attachment_path=f"{TH1}/x.pdf", attachment_name="plan.pdf")
        got = self.svc.msg_thread(TH1)["messages"]
        self.assertEqual((got[0]["body"], got[0]["attachment_name"]), ("", "plan.pdf"))           # the desktop can say there is a file (it opens on the phone)
        Fake.nocol = True; self.addCleanup(setattr, Fake, "nocol", False)
        hub = self.svc._hub(); hub.msgs.clear(); hub.file_col = True
        self.assertEqual(self.svc.msg_thread(TH1)["messages"][0]["body"], "")                      # no column: the messages still come, without the file name
        self.assertFalse(hub.file_col)

    def test_an_id_that_belongs_to_somebody_elses_message_is_refused_and_a_bad_id_is_not_sent(self):
        with self.assertRaises(AppError) as e:
            self.svc.msg_send({"thread_id": TH1, "body": "Mine now", "id": M1})                       # M1 was written by a parent
        self.assertEqual(e.exception.code, "cloud_error")
        self.assertEqual(len(Fake.db["messages"]), 1)
        posts = len([s for s in Fake.seen if s[0] == "POST" and "/messages" in s[1]])
        with self.assertRaises(AppError) as e2:
            self.svc.msg_send({"thread_id": TH1, "body": "x", "id": "not-an-id"})
        self.assertEqual(e2.exception.code, "bad_value")
        self.assertEqual(len([s for s in Fake.seen if s[0] == "POST" and "/messages" in s[1]]), posts)

    def test_the_local_copy_notices_new_messages_counts_them_and_works_offline(self):
        d = self.svc.msg_threads()
        self.assertEqual((d["unread"], d["unread_msgs"], d["threads"][0]["unread_n"]), (1, 1, 1))
        hub = self.svc._hub()
        hub.stop.set(); hub.worker.join(5)                                                 # the worker finishes its first look at the server; from here on the test is the only one asking
        self.assertEqual(hub.notices(None)["events"], [])                                # what was there at the start is not a "new message"
        base = hub.seq
        Fake.db["messages"].append({"id": M2, "thread_id": TH1, "sender_id": "p9", "sender_role": "parent", "sender_name": "", "body": "Second", "hidden": False, "created_at": "2026-11-20T11:00:00Z"})
        Fake.db["threads"][0]["last_at"] = "2026-11-20T11:00:00Z"
        hub.tick()
        for _ in range(60):                       # the hub's own worker may be doing this very refresh at the same moment: give it a moment to finish
            n = hub.notices(base)
            if n["events"]:
                break
            threading.Event().wait(0.05)
        self.assertEqual([(e["kind"], e["title"], e["body"]) for e in n["events"]], [("msg", "Ali", "Second")])
        self.assertEqual((n["unread"], n["unread_msgs"]), (1, 2))                          # one conversation, two messages waiting
        self.assertEqual(self.svc.msg_threads()["threads"][0]["unread_n"], 2)
        self.assertEqual(len(self.svc.msg_thread(TH1)["messages"]), 2)
        Fake.seen.clear()
        self.svc.msg_read({"thread_id": TH1})                                              # local at once, the server is told in the background
        self.assertEqual(self.svc.msg_unread()["unread_msgs"], 0)
        for _ in range(40):
            if [s for s in Fake.seen if s[0] == "POST" and "thread_reads" in s[1]]:
                break
            threading.Event().wait(0.05)
        else:
            self.fail("the server was never told")
        # no internet: a new run of the program still shows the old messages from the copy on the disk
        hub.stop.set(); self.srv.shutdown(); self.srv.server_close()
        again = type(self.svc)(); again.store = self.svc.store
        d = again.msg_threads()
        self.assertEqual((d["connected"], len(d["threads"]), d["threads"][0]["last_body"]), (True, 1, "Second"))
        self.assertEqual([m["body"] for m in again.msg_thread(TH1)["messages"]], ["Hello teacher", "Second"])
        again._hub().stop.set()
        self.svc.cloud_logout()
        self.assertFalse(self.svc._hub()._path().exists())                                 # signing out removes the copy

    def test_an_empty_conversation_does_not_wait_for_the_server(self):
        made = self.svc.msg_start({"student_code": "s1", "kind": "student_teacher"})
        Fake.db["threads"][-1]["last_at"] = "2026-11-24T10:00:00Z"
        Fake.seen.clear()
        r = self.svc.msg_thread(made["id"])
        self.assertEqual((r["messages"], r["fresh"]), ([], True))
        # nothing asked for THIS conversation: there is nothing to load (the hub's own poll of the whole list, which may run at any moment, is not that)
        self.assertFalse([s for s in Fake.seen if "/messages" in s[1] and f"thread_id=eq.{made['id']}" in s[1]])

    def test_send_is_checked_before_it_leaves(self):
        for bad in ({"thread_id": TH1, "body": "   "}, {"thread_id": TH1, "body": "x" * 1001}, {"thread_id": "not-an-id", "body": "hi"}, {"thread_id": "1; drop", "body": "hi"}):
            with self.assertRaises(AppError):
                self.svc.msg_send(bad)
        self.assertFalse([s for s in Fake.seen if s[0] == "POST" and "/messages" in s[1]])

    def test_the_administration_writes_to_its_own_students_only(self):
        """The administration also teaches: it starts conversations with the classes it teaches, because the server lets nobody write to students that are not his."""
        cfg = self.svc._cloud_cfg(); cfg["role"] = "admin"; self.svc._cloud_save(cfg)
        Fake.seen.clear()
        self.svc.msg_students()
        asked = [p for m, p, *_ in Fake.seen if m == "GET" and "/rest/v1/teacher_classes?select=class_id,subject" in p]
        self.assertTrue(asked and all("teacher_id=eq." in p for p in asked), asked)

    def test_start_a_conversation_for_the_student_or_the_parents(self):
        d = self.svc.msg_students()
        cls = {c["class_id"]: c for c in d["classes"]}
        self.assertEqual([s["name"] for s in cls["g4-a"]["students"]], ["Ali", "Mona"])
        self.assertTrue(cls["g4-a"]["students"][0]["student_login"])
        self.assertFalse(cls["kg1-a"]["students"][0]["student_login"])                # KG children have no login of their own
        self.assertEqual(self.svc.msg_start({"student_code": "s1", "kind": "parent_teacher"}), {"id": TH1, "existing": True})
        made = self.svc.msg_start({"student_code": "s1", "kind": "student_teacher"})
        self.assertEqual(made["existing"], False)
        self.assertEqual(len(self.svc.msg_threads()["threads"]), 2)
        with self.assertRaises(AppError):
            self.svc.msg_start({"student_code": "s1", "kind": "everyone"})

    def test_only_the_administration_sees_reports(self):
        with self.assertRaises(AppError) as cm:
            self.svc.msg_reports()
        self.assertEqual(cm.exception.code, "cloud_admin_only")
        ROLE["v"] = "admin"; self.svc.cloud_login({"email": "a@x.com", "password": "pw"})
        r = self.svc.msg_reports()
        self.assertEqual((r["open"], r["reports"][0]["body"], r["reports"][0]["student_name"], r["reports"][0]["kind"]), (1, "Hello teacher", "Ali", "parent_teacher"))
        self.svc.msg_report_done(REP, {"hide": True})
        self.assertEqual((Fake.db["messages"][0]["hidden"], Fake.db["message_reports"][0]["status"]), (True, "done"))
        self.svc.msg_hide(M1, {"hidden": False}); self.assertFalse(Fake.db["messages"][0]["hidden"])
        self.assertEqual(self.svc.msg_reports()["open"], 0)

    def test_it_is_the_administration_without_the_conversations(self):
        ROLE["v"] = "it"; got = self.svc.cloud_login({"email": "it@x.com", "password": "pw"})
        self.assertEqual((got["role"], got["it"]), ("admin", True))                                    # everywhere else IT works as the administration
        self.assertEqual(json.loads((self.svc._cloud_path()).read_text(encoding="utf-8"))["role"], "it")   # and the saved file keeps what the server said
        self.assertEqual(self.svc.get_cloud()["it"], True)
        self.assertEqual(self.svc.cloud_code_make()["code"][:5], "DLIS-")                              # an administration-only action is open to it
        self.assertEqual(self.svc.msg_threads(), {"connected": False, "role": "admin", "threads": [], "unread": 0, "unread_msgs": 0})
        for call in (lambda: self.svc.msg_send({"thread_id": TH1, "body": "hi"}), lambda: self.svc.msg_thread(TH1), lambda: self.svc.msg_reports()):
            with self.assertRaises(AppError) as e:
                call()
            self.assertEqual(e.exception.code, "cloud_staff_only")
        ROLE["v"] = "teacher"; got = self.svc.cloud_login({"email": "t@x.com", "password": "pw"})       # another person signing in on the same computer
        self.assertEqual((got["role"], got["it"]), ("teacher", False))

    def test_signed_out_gets_an_empty_inbox(self):
        self.svc.cloud_logout()
        self.assertEqual(self.svc.msg_threads(), {"connected": False, "role": "", "threads": [], "unread": 0, "unread_msgs": 0})
        with self.assertRaises(AppError):
            self.svc.msg_send({"thread_id": TH1, "body": "hi"})


if __name__ == "__main__":
    unittest.main()
