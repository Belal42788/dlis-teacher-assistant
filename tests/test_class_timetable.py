"""The classes' own timetables: only the administration writes them; what is written is saved, what is emptied is removed."""
import unittest

import helpers
from app.core.errors import AppError


class FakeCloud:
    """Just enough of the school server: a table of rows per name."""
    def __init__(self):
        self.t = {"class_timetable": [], "students": [{"class_id": "g7-b"}, {"class_id": "g4-a"}], "teacher_classes": [{"subject": "Math", "teacher_name": "Mr A"}, {"subject": "ICT", "teacher_name": ""}],
                  "profiles": [{"id": "u-1", "full_name": ""}]}
        self.calls = []

    def select(self, table, query="select=*"):
        rows = self.t[table]
        for part in query.split("&"):
            if part.startswith("id=eq."):
                rows = [r for r in rows if r.get("id") == part[len("id=eq."):]]
            if part.startswith("class_id=eq."):
                rows = [r for r in rows if r.get("class_id") == part[len("class_id=eq."):]]
            if part.startswith("class_id=neq."):
                rows = [r for r in rows if r.get("class_id") != part[len("class_id=neq."):]]
        return [dict(r) for r in rows]

    def upsert(self, table, rows, on_conflict=""):
        self.calls.append(("upsert", table, on_conflict))
        for row in rows:
            self.t[table] = [r for r in self.t[table] if (r["class_id"], r["day"], r["period"]) != (row["class_id"], row["day"], row["period"])] + [dict(row)]
        return rows

    def update(self, table, query, row):
        self.calls.append(("update", table, query))
        want = dict(p.split("=eq.") for p in query.split("&"))
        for r in self.t[table]:
            if all(r.get(k) == v for k, v in want.items()):
                r.update(row)

    def delete(self, table, query):
        self.calls.append(("delete", table, query))
        want = dict(p.split("=eq.") for p in query.split("&"))
        self.t[table] = [r for r in self.t[table] if any(r.get(k) != v for k, v in want.items())]


class TestClassTimetable(helpers.AiCase):
    def login(self, role):
        self.fake = FakeCloud()
        self.svc._cloud_client = lambda: self.fake
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role, "uid": "u-1"}

    def test_only_the_administration(self):
        for role in ("teacher", "parent", ""):
            self.login(role)
            for call in (lambda: self.svc.class_timetables_overview(), lambda: self.svc.class_timetable_get("g4-a"),
                         lambda: self.svc.class_timetable_save("g4-a", {"grid": {}})):
                with self.assertRaises(AppError) as c:
                    call()
                self.assertEqual(c.exception.code, "cloud_signed_out" if role == "" else "cloud_admin_only")   # signed out says "not connected", others "administration only"
        self.assertEqual(self.fake.calls, [])

    def test_kg_and_primary_lessons_use_their_own_stage_times(self):
        """KG's break is after lesson 2 and primary's after lesson 3: the same lesson number sits at another clock time than in middle and high school."""
        self.login("admin")
        self.svc.class_timetable_save("kg1-a", {"grid": {"Sunday": {"3": {"subject": "Art", "teacher": "Mr A"}}}})
        self.svc.class_timetable_save("g1-a", {"grid": {"Sunday": {"4": {"subject": "Art", "teacher": "Mr B"}}}})
        self.svc.class_timetable_save("g8-a", {"grid": {"Sunday": {"3": {"subject": "Art", "teacher": "Mr C"}, "4": {"subject": "Art", "teacher": "Mr C"}}}})
        times = {(r["class_id"], r["period"]): (r["start_time"], r["end_time"]) for r in self.fake.t["class_timetable"]}
        self.assertEqual(times[("kg1-a", "3")], ("10:15", "10:55"))                    # not 09:35-10:15, which is KG's break
        self.assertEqual(times[("g1-a", "4")], ("10:55", "11:35"))                     # not 10:15-10:55, which is the primary break
        self.assertEqual((times[("g8-a", "3")], times[("g8-a", "4")]), (("09:35", "10:15"), ("10:15", "10:55")))   # middle and high keep the main schedule
        got = self.svc.class_timetable_get("kg1-a")["times"]
        self.assertEqual((got["2"], got["3"], got["4"]), ({"start": "08:55", "end": "09:35"}, {"start": "10:15", "end": "10:55"}, {"start": "10:55", "end": "11:35"}))

    def test_the_clash_check_follows_the_real_clock(self):
        self.login("admin")
        self.svc.class_timetable_save("g8-a", {"grid": {"Sunday": {"3": {"subject": "ICT", "teacher": "Bilal"}, "4": {"subject": "ICT", "teacher": "Bilal"}}}})
        # KG1 period 3 is 10:15-10:55: it clashes with Grade 8 period 4 (10:15-10:55) and NOT with Grade 8 period 3 (09:35-10:15)
        r = self.svc.class_timetable_save("kg1-a", {"grid": {"Sunday": {"3": {"subject": "ICT", "teacher": "Bilal"}}}})
        self.assertEqual([(x["period"], x["class_name"]) for x in r["clashes"]], [("4", "Grade 8 A")])

    def test_old_rows_with_the_wrong_clock_are_reported_by_looking_and_fixed_only_on_request(self):
        """Reading the timetables never writes (a GET that rewrote the database was the KG1 gap); the administration's button does the fixing."""
        self.login("admin")
        self.fake.t["class_timetable"] = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "subject": "Art", "teacher": "", "start_time": "09:35", "end_time": "10:15"},
                                          {"class_id": "kg1-a", "day": "Monday", "period": "3", "subject": "Art", "teacher": "", "start_time": "09:35", "end_time": "10:15"},
                                          {"class_id": "g8-a", "day": "Sunday", "period": "3", "subject": "Art", "teacher": "", "start_time": "09:35", "end_time": "10:15"}]
        o = self.svc.class_timetables_overview()
        self.assertEqual((o["stale_times"], o["stale_rows"]), (1, 1))                      # one class, one period (both days share it)
        self.assertEqual({r["start_time"] for r in self.fake.t["class_timetable"]}, {"09:35"})      # opening the page changed nothing
        self.assertEqual(self.svc.class_timetables_fix_times(), {"fixed": 1})
        self.assertEqual({(r["class_id"], r["day"]): r["start_time"] for r in self.fake.t["class_timetable"]}, {("kg1-a", "Sunday"): "10:15", ("kg1-a", "Monday"): "10:15", ("g8-a", "Sunday"): "09:35"})
        o = self.svc.class_timetables_overview()
        self.assertEqual((o["stale_times"], self.svc.class_timetables_fix_times()), (0, {"fixed": 0}))
        self.login("teacher")
        with self.assertRaises(AppError):
            self.svc.class_timetables_fix_times()

    def test_the_class_knows_where_its_break_is(self):
        self.login("admin")
        self.assertEqual({k: self.svc.class_timetable_get(c)["break"]["after"] for k, c in (("kg", "kg1-a"), ("primary", "g4-a"), ("middle", "g8-a"))}, {"kg": "2", "primary": "3", "middle": "4"})
        self.assertEqual(self.svc.class_timetable_get("kg1-a")["break"], {"after": "2", "start": "09:35", "end": "10:15"})

    def test_the_import_puts_every_lesson_on_its_own_class_clock_and_says_so(self):
        """KG1 B period 3 given the middle-school 09:35-10:15 would sit inside KG's break; it is stored at 10:15-10:55 and reported."""
        self.login("admin")
        f = {"classes": {"kg1-b": [{"day": "Sunday", "period": "3", "subject": "Art", "teacher": "Hala", "start": "09:35", "end": "10:15"},
                                   {"day": "Sunday", "period": "1", "subject": "Play", "teacher": "Hala", "start": "08:15", "end": "08:55"},
                                   {"day": "Monday", "period": "4", "subject": "Art", "teacher": "Hala"}]}}
        r = self.svc.class_timetables_import(f)
        self.assertEqual([(x["day"], x["period"], x["given"], x["own"]) for x in r["adjusted"]], [("Sunday", "3", "09:35–10:15", "10:15–10:55")])     # only the one that was wrong
        got = {(x["day"], x["period"]): (x["start_time"], x["end_time"]) for x in self.fake.t["class_timetable"] if x["class_id"] == "kg1-b"}
        self.assertEqual(got, {("Sunday", "3"): ("10:15", "10:55"), ("Sunday", "1"): ("08:15", "08:55"), ("Monday", "4"): ("10:55", "11:35")})
        self.assertEqual(r["clashes"], [])

    def test_overview_lists_every_class_with_students_and_suggestions(self):
        self.login("admin")
        o = self.svc.class_timetables_overview()
        self.assertEqual([c["id"] for c in o["classes"]], ["g4-a", "g7-b"])            # the app's own class and the server's, in school order
        self.assertEqual(o["classes"][1]["name"], "Grade 7 B")
        self.assertEqual(o["periods"][0], {"name": "1", "start": "08:15", "end": "08:55"})
        self.assertEqual(o["days"], ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"])
        self.assertEqual(o["teachers"], ["Mr A"]); self.assertEqual(o["subjects"][:2], ["Math", "ICT"])

    def test_save_then_read_back_and_emptied_lessons_go(self):
        self.login("admin")
        r = self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": " Math ", "teacher": "Mr A"}, "2": {"subject": "Art", "teacher": ""}}, "Monday": {"1": {"subject": "", "teacher": "x"}}}})
        self.assertEqual((r["saved"], r["removed"]), (2, 0))
        got = self.svc.class_timetable_get("g4-a")
        self.assertEqual(got["grid"]["Sunday"]["1"], {"subject": "Math", "teacher": "Mr A"})
        self.assertNotIn("Monday", got["grid"])                                         # an empty subject is not a lesson
        self.assertEqual(self.fake.t["class_timetable"][0]["start_time"], "08:15")      # the times come from the bell schedule
        r = self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": "Math"}}}})
        self.assertEqual((r["saved"], r["removed"]), (1, 1))
        self.assertEqual([(x["day"], x["period"]) for x in self.fake.t["class_timetable"]], [("Sunday", "1")])
        self.svc.class_timetable_save("g4-a", {"grid": {}})                             # saving an empty grid clears the class
        self.assertEqual(self.fake.t["class_timetable"], [])

    def test_other_classes_are_not_touched(self):
        self.login("admin")
        self.svc.class_timetable_save("g7-b", {"grid": {"Sunday": {"1": {"subject": "Science"}}}})
        self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": "Math"}}}})
        self.svc.class_timetable_save("g4-a", {"grid": {}})
        self.assertEqual([x["class_id"] for x in self.fake.t["class_timetable"]], ["g7-b"])

    def test_bad_input_is_refused_before_anything_is_written(self):
        self.login("admin")
        for cid, grid in (("g4-a", {"Funday": {"1": {"subject": "x"}}}), ("g4-a", {"Sunday": {"99": {"subject": "x"}}}), ("../x", {}), ("g4-a", None)):
            with self.assertRaises(AppError):
                self.svc.class_timetable_save(cid, {"grid": grid})
        self.assertEqual(self.fake.calls, [])

    def test_import_loads_many_classes_with_their_own_times(self):
        self.login("admin")
        self.svc.class_timetable_save("g4-a", {"grid": {"Monday": {"1": {"subject": "Old"}}}})
        f = {"classes": {"g4-a": [{"day": "Sunday", "period": "3", "subject": "Math", "teacher": "Sara Emad", "start": "09:35", "end": "10:15"},
                                   {"day": "Sunday", "period": "4", "subject": ""}],
                         "kg2-a": [{"day": "Thursday", "period": "8", "subject": "Science", "teacher": "Eman Adel / Reham Mohamed", "start": "13:40", "end": "14:15"}]}}
        r = self.svc.class_timetables_import(f)
        self.assertEqual((r["classes"], r["lessons"], r["clashes"], r["no_teacher"]), (2, 2, [], []))
        got = self.svc.class_timetable_get("g4-a")
        self.assertEqual(got["grid"], {"Sunday": {"3": {"subject": "Math", "teacher": "Sara Emad"}}})   # the class was replaced as a whole
        self.assertEqual(got["times"]["3"], {"start": "09:35", "end": "10:15"})
        self.assertEqual(self.svc.class_timetable_get("kg2-a")["grid"]["Thursday"]["8"]["teacher"], "Eman Adel / Reham Mohamed")

    def test_import_checks_everything_first(self):
        self.login("admin")
        good = [{"day": "Sunday", "period": "1", "subject": "Math"}]
        for bad in ({}, {"classes": {}}, {"classes": {"../x": good}}, {"classes": {"g4-a": good, "g5-a": [{"day": "Funday", "period": "1", "subject": "x"}]}},
                    {"classes": {"g4-a": [{"day": "Sunday", "period": "1", "subject": "x", "start": "8am"}]}}, {"classes": {"g4-a": "no"}},
                    {"classes": {"g4-a": [{"day": "Sunday", "period": "1", "subject": "x", "start": "09:00", "end": "08:00"}]}},       # ends before it starts
                    {"classes": {"g4-a": good + [{"day": "Sunday", "period": "1", "subject": "Again"}]}},                              # two lessons in one slot
                    {"classes": {"g4-a": [{"day": "Sunday", "period": "42", "subject": "x"}]}}, {"classes": {"g4-a": [{"day": "Friday", "period": "1", "subject": "x"}]}},   # outside the grid the administration sees
                    {"classes": {"g4-a": good, "g5-a": []}}, {"classes": {"g5-a": [{"day": "Sunday", "period": "1", "subject": ""}]}}):   # an empty class would wipe the real one
            with self.assertRaises(AppError):
                self.svc.class_timetables_import(bad)
        self.assertEqual(self.fake.calls, [])                                               # one bad class: nothing at all is written
        self.login("teacher")
        with self.assertRaises(AppError) as c:
            self.svc.class_timetables_import({"classes": {"g4-a": good}})
        self.assertEqual(c.exception.code, "cloud_admin_only")

    def test_import_reports_a_double_booked_teacher_and_a_lesson_without_one(self):
        """T7: the same two mistakes the single-class editor warns about, caught in the file too (the lessons are still saved: the administration decides)."""
        self.login("admin")
        self.svc.class_timetable_save("g6-a", {"grid": {"Monday": {"2": {"subject": "Art", "teacher": "Hala Fouad"}}}})      # a class the file does not touch
        f = {"classes": {"g4-a": [{"day": "Sunday", "period": "1", "subject": "Math", "teacher": "Hala Fouad"}, {"day": "Monday", "period": "2", "subject": "Art", "teacher": "Hala Fouad"}],
                         "g4-b": [{"day": "Sunday", "period": "1", "subject": "Math", "teacher": "hala  fouad"}],
                         "g5-a": [{"day": "Monday", "period": "1", "subject": "Science", "teacher": ""}]}}
        r = self.svc.class_timetables_import(f)
        self.assertEqual((r["classes"], r["lessons"]), (3, 4))                                                               # nothing was refused
        self.assertEqual(sorted((x["day"], x["period"], x["class_name"], x["other_name"]) for x in r["clashes"]),
                         [("Monday", "2", "Grade 4 A", "Grade 6 A"), ("Sunday", "1", "Grade 4 A", "Grade 4 B")])           # inside the file, and against a class that was not in it
        self.assertEqual(r["clash_count"], 2)
        self.assertEqual([(x["class_name"], x["day"], x["period"], x["subject"]) for x in r["no_teacher"]], [("Grade 5 A", "Monday", "1", "Science")])

    def test_a_teacher_written_into_two_classes_at_once_is_told_not_dropped(self):
        """T7: her timetable holds one class per slot, so the first stays, both classes come with her, and the collision is reported."""
        self.login("teacher")
        row = lambda c, d, p, subj, teacher: {"class_id": c, "day": d, "period": p, "subject": subj, "teacher": teacher, "start_time": "", "end_time": ""}
        self.fake.t["class_timetable"] = [row("g4-b", "Sunday", "1", "Math", "Hala Fouad"), row("g4-a", "Sunday", "1", "Math", "Hala Fouad"), row("g4-a", "Monday", "2", "Math", "Hala Fouad")]
        self.fake.t["profiles"][0]["full_name"] = "Hala Fouad"
        r = self.svc.timetable_from_school(True)
        self.assertEqual((r["lessons"], r["classes"]), (2, ["g4-a", "g4-b"]))
        self.assertEqual([(x["day"], x["period"], x["class_name"], x["other_name"]) for x in r["collisions"]], [("Sunday", "1", "Grade 4 A", "Grade 4 B")])
        self.assertEqual(self.svc.get_timetable()["grid"]["Sunday"]["1"], "g4-a")
        self.assertEqual({x["id"] for x in self.svc.get_structure()["rooms"]} >= {"g4-a", "g4-b"}, True)

    def test_two_administrators_on_the_same_class_the_second_is_refused(self):
        """T8: the editor says which version it loaded; a save that finds another one writes nothing."""
        self.login("admin")
        a = self.svc.class_timetable_get("g4-a")
        b = self.svc.class_timetable_get("g4-a")                                                    # the second administrator opened the same class
        self.assertEqual(a["version"], b["version"])
        r = self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": "Math", "teacher": "Sara"}}}, "base": a["version"]})
        self.assertNotEqual(r["version"], a["version"])
        with self.assertRaises(AppError) as c:
            self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": "Art", "teacher": "Omar"}}}, "base": b["version"]})
        self.assertEqual((c.exception.code, c.exception.status), ("changed_meanwhile", 409))
        self.assertEqual(self.svc.class_timetable_get("g4-a")["grid"]["Sunday"]["1"]["subject"], "Math")   # the first one's work is still there
        again = self.svc.class_timetable_get("g4-a")                                                # after looking at theirs, the second can save
        self.svc.class_timetable_save("g4-a", {"grid": {"Sunday": {"1": {"subject": "Art", "teacher": "Omar"}}}, "base": again["version"]})
        self.assertEqual(self.svc.class_timetable_get("g4-a")["grid"]["Sunday"]["1"]["subject"], "Art")
        self.svc.class_timetable_save("g4-a", {"grid": {"Monday": {"1": {"subject": "X"}}}})        # an old caller that sends no version is not checked

    def test_teacher_takes_her_timetable_from_the_class_timetables(self):
        self.login("teacher")
        row = lambda c, d, p, subj, teacher: {"class_id": c, "day": d, "period": p, "subject": subj, "teacher": teacher, "start_time": "", "end_time": ""}
        self.fake.t["class_timetable"] = [row("g1-a", "Sunday", "1", "Math", "Sara Emad"), row("g2-a", "Monday", "3", "Science", "Sara Emad / Ahmed"),
                                          row("g3-a", "Sunday", "2", "Math", "Sara"), row("kg2-a", "Tuesday", "8", "Art", "Hoda Art"), row("g1-a", "Sunday", "9", "x", "Sara Emad")]
        self.fake.t["profiles"][0]["full_name"] = "sara  EMAD ali"                    # the longest written name the account name begins with, spaces and case ignored
        before = self.svc.get_timetable()["grid"]
        r = self.svc.timetable_from_school()
        self.assertEqual((r["lessons"], r["matched"], r["classes"], r["applied"]), (2, ["Sara Emad"], ["g1-a", "g2-a"], False))
        self.assertEqual(self.svc.get_timetable()["grid"], before)                      # a preview changes nothing
        self.assertTrue(self.svc.timetable_from_school(True)["applied"])
        tt = self.svc.get_timetable()
        self.assertEqual(tt["grid"], {"Sunday": {"1": "g1-a"}, "Monday": {"3": "g2-a"}})   # period 9 is not in the bell, so it is left out
        self.assertEqual({r["id"] for r in self.svc.get_structure()["rooms"]} >= {"g1-a", "g2-a"}, True)
        self.fake.t["profiles"][0]["full_name"] = "Hoda"                                 # «Hoda» is not «Hoda Art»
        self.assertEqual(self.svc.timetable_from_school()["lessons"], 0)
        self.fake.t["profiles"][0]["full_name"] = "Bilal Abdelnasser"                    # the sheet says «Belal»: nothing matches, so the closest names are offered
        self.fake.t["class_timetable"].append(row("g3-b", "Wednesday", "2", "Math", "Belal"))
        r = self.svc.timetable_from_school()
        self.assertEqual((r["lessons"], r["candidates"][0]), (0, "Belal"))
        r = self.svc.timetable_from_school(False, "Belal")                               # the teacher picks their own spelling
        self.assertEqual((r["lessons"], r["matched"], r["classes"]), (1, ["Belal"], ["g3-b"]))
        self.assertEqual(self.svc.timetable_from_school(False, "Nobody")["lessons"], 0)  # a name that is not in the sheet is ignored
        self.login("parent")
        with self.assertRaises(AppError) as c:
            self.svc.timetable_from_school()
        self.assertEqual(c.exception.code, "cloud_staff_only")


if __name__ == "__main__":
    unittest.main()
