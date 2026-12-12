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

class TestCalendarPublish(helpers.AiCase):
    """The administration (or IT) puts the official calendar on the school server as the current school year."""

    class Srv:
        def __init__(self, fail=None):
            self.calls, self.fail = [], fail

        def rpc(self, name, params=None):
            if self.fail:
                raise self.fail
            self.calls.append((name, params))
            return {"terms": len(params["p_calendar"]["terms"]), "holidays": len(params["p_calendar"]["holidays"]), "events": len(params["p_calendar"]["events"])}

    def login(self, role, server, it=False):
        self.svc._cloud_client = lambda: server
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role, "it": it, "email": "a@dlis.school"}

    def test_the_official_calendar_goes_up_as_the_current_year(self):
        s = self.Srv(); self.login("admin", s)
        r = self.svc.calendar_publish()
        self.assertEqual(r["label"], "2026-2027")
        self.assertEqual((s.calls[0][0], s.calls[0][1]["p_label"]), ("publish_school_year", "2026-2027"))
        cal = s.calls[0][1]["p_calendar"]
        self.assertEqual((len(cal["terms"]), r["terms"]), (3, 3))
        self.assertTrue(all("staff" not in e["en"].lower() for e in cal["events"]))                      # the families never get the staff-only days
        s2 = self.Srv(); self.login("admin", s2, it=True); self.assertEqual(self.svc.calendar_publish()["label"], "2026-2027")      # IT is the administration here

    def test_only_the_administration_and_an_old_server_say_so(self):
        for role in ("teacher", "parent", ""):
            self.login(role, self.Srv())
            with self.assertRaises(AppError) as e:
                self.svc.calendar_publish()
            self.assertEqual(e.exception.code, "cloud_admin_only")
        self.login("admin", self.Srv(AppError("cloud_error", "Could not find the function public.publish_school_year", status=502, http=404)))
        with self.assertRaises(AppError) as e:
            self.svc.calendar_publish()
        self.assertEqual((e.exception.code, e.exception.status), ("server_not_updated", 409))
        self.login("admin", self.Srv(AppError("cloud_error", "boom", status=502, http=500)))
        with self.assertRaises(AppError) as e:
            self.svc.calendar_publish()
        self.assertEqual(e.exception.code, "cloud_error")                                                # any other failure is shown as it is

    def test_what_the_administration_changed_is_what_goes_up_and_a_teacher_takes_it_as_it_is(self):
        cal = self.svc.get_calendar()
        cal["trimesters"][0]["end"] = "2026-12-20"
        cal["holidays"].append({"start": "2027-01-05", "end": "", "name": "Extra day / يوم إضافي"})
        self.svc.put_calendar(cal)                                                                      # (not connected here, so this person may edit)
        s = self.Srv(); self.login("admin", s)
        self.svc.calendar_publish()
        sent = s.calls[0][1]["p_calendar"]
        self.assertEqual(sent["terms"][0]["end"], "2026-12-20")
        self.assertIn({"start": "2027-01-05", "end": "2027-01-05", "en": "Extra day", "ar": "يوم إضافي"}, sent["holidays"])
        self.assertEqual(sent["app"]["trimesters"][0]["end"], "2026-12-20")
        # a second computer, connected to the school as a teacher, takes it and keeps its own notes
        t = helpers.AiCase(); t.setUp()
        try:
            me = t.svc
            me.put_calendar({**me.get_calendar(), "events": [{"date": "2026-11-02", "name": "My trip"}]})
            class Pull:
                def select(self, table, query):
                    return [{"label": "2026-2027", "calendar": sent}]
            me._cloud_client = lambda: Pull()
            cfg = me._cloud_cfg(); me._cloud_cfg = lambda: {**cfg, "url": "https://x.supabase.co", "key": "k", "mode": "online", "role": "teacher"}
            r = me.calendar_from_school()
            self.assertEqual((r["label"], r["terms"]), ("2026-2027", 3))
            got = me.get_calendar()
            self.assertEqual(got["trimesters"][0]["end"], "2026-12-20")
            self.assertEqual([e["name"] for e in got["events"]], ["My trip"])
            self.assertTrue(any(h["start"] == "2027-01-05" for h in got["holidays"]))
            Pull.select = lambda self, table, query: [{"label": "2026-2027", "calendar": {"year": "2026-2027", "terms": []}}]     # published by an older version: no app copy
            with self.assertRaises(AppError) as e:
                me.calendar_from_school()
            self.assertEqual((e.exception.code, e.exception.status), ("calendar_not_published", 409))
            Pull.select = lambda self, table, query: []
            with self.assertRaises(AppError) as e:
                me.calendar_from_school()
            self.assertEqual(e.exception.code, "calendar_not_published")
        finally:
            t.tearDown()


if __name__ == "__main__":
    unittest.main()
