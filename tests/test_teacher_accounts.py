"""Teacher accounts: made from the names in the class timetables, only by the administration, and never lost half-way."""
import unittest

import helpers
from app.core.errors import AppError
from app.server.teacher_accounts_service import email_for, new_password


class FakeServer:
    def __init__(self, fail_after=None, exists=()):
        self.users, self.fail_after, self.exists = [], fail_after, set(exists)
        self.t = {"class_timetable": [{"teacher": "Sara Emad"}, {"teacher": "Ahmed / Ahmed Abdelnaser"}, {"teacher": "Hoda Art"}, {"teacher": ""}],
                  "profiles": [{"id": "old", "full_name": "hoda  art", "role": "teacher"}], "updates": []}
        self.url, self.key = "https://x.supabase.co", "k"

    def select(self, table, query="select=*"):
        return [dict(r) for r in self.t[table]]

    def update(self, table, query, row):
        self.t["updates"].append((table, query, row))

    def signup(self, email, password):
        if self.fail_after is not None and len(self.users) >= self.fail_after:
            raise AppError("cloud_rate_limited", "slow down", status=429)
        if email in self.exists:
            raise AppError("cloud_user_exists", "taken", status=409)
        self.users.append((email, password))
        return f"id-{len(self.users)}"


class TestTeacherAccounts(helpers.AiCase):
    def login(self, role, server):
        self.server = server
        self.svc._cloud_client = lambda: server
        self.svc._cloud_anon = lambda c: server
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role, "email": "admin@dlis.school"}

    def test_names_and_emails(self):
        self.assertEqual(email_for("Sara Emad", "dlis.school", set()), "sara.emad@dlis.school")
        self.assertEqual(email_for("Sara Emad", "dlis.school", {"sara.emad@dlis.school"}), "sara.emad2@dlis.school")
        self.assertEqual(email_for("سارة", "dlis.school", set()), "teacher@dlis.school")
        self.assertEqual(len(new_password()), 10)
        self.assertNotIn("l", new_password() + "l"[:0])   # the alphabet has no look-alike letters

    def test_overview_marks_who_has_an_account(self):
        self.login("admin", FakeServer())
        o = self.svc.teacher_accounts_overview()
        self.assertEqual(o["teachers"], [{"name": "Ahmed", "has_account": False}, {"name": "Ahmed Abdelnaser", "has_account": False},
                                         {"name": "Hoda Art", "has_account": True}, {"name": "Sara Emad", "has_account": False}])
        self.assertEqual(o["domain"], "dlis.school")                                # suggested from the administrator's own email

    def test_create_makes_accounts_marks_them_and_writes_the_sheet(self):
        s = FakeServer(); self.login("admin", s)
        r = self.svc.teacher_accounts_create({"domain": "dlis.school"})
        self.assertEqual((r["created"], r["left"], r["skipped"]), (3, 0, []))
        self.assertEqual([u[0] for u in s.users], ["ahmed@dlis.school", "ahmed.abdelnaser@dlis.school", "sara.emad@dlis.school"])   # Hoda Art already had one
        self.assertEqual(s.t["updates"][0], ("profiles", "id=eq.id-1", {"role": "teacher", "full_name": "Ahmed"}))
        self.assertTrue(r["path"].endswith(".docx"))
        from docx import Document
        cells = [c.text for row in Document(r["path"]).tables[0].rows for c in row.cells]
        self.assertIn("sara.emad@dlis.school", cells); self.assertIn(s.users[2][1], cells)        # the password is on the sheet
        self.assertEqual(self.svc.teacher_accounts_create({"domain": "dlis.school", "names": ["Nobody"]})["created"], 0)

    def test_server_stops_half_way_the_sheet_still_has_whoever_was_made(self):
        s = FakeServer(fail_after=1); self.login("admin", s)
        r = self.svc.teacher_accounts_create({"domain": "dlis.school"})
        self.assertEqual((r["created"], r["left"], r["stopped"]), (1, 2, "cloud_rate_limited"))
        self.assertTrue(r["path"])

    def test_an_email_that_is_taken_is_skipped_not_fatal(self):
        s = FakeServer(exists={"ahmed@dlis.school"}); self.login("admin", s)
        r = self.svc.teacher_accounts_create({"domain": "dlis.school"})
        self.assertEqual((r["created"], [x["name"] for x in r["skipped"]]), (2, ["Ahmed"]))

    def test_only_the_administration_and_a_valid_ending(self):
        self.login("teacher", FakeServer())
        with self.assertRaises(AppError) as c:
            self.svc.teacher_accounts_create({"domain": "dlis.school"})
        self.assertEqual(c.exception.code, "cloud_admin_only")
        self.login("admin", FakeServer())
        for bad in ("", "nodot", "a b.com", "x@y.com"):
            with self.assertRaises(AppError):
                self.svc.teacher_accounts_create({"domain": bad})
        self.assertEqual(self.server.users, [])


if __name__ == "__main__":
    unittest.main()
