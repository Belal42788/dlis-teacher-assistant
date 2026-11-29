"""The classes' own timetables: only the administration writes them; what is written is saved, what is emptied is removed."""
import unittest

import helpers
from app.core.errors import AppError


class FakeCloud:
    """Just enough of the school server: a table of rows per name."""
    def __init__(self):
        self.t = {"class_timetable": [], "students": [{"class_id": "g7-b"}, {"class_id": "g4-a"}], "teacher_classes": [{"subject": "Math", "teacher_name": "Mr A"}, {"subject": "ICT", "teacher_name": ""}]}
        self.calls = []

    def select(self, table, query="select=*"):
        rows = self.t[table]
        for part in query.split("&"):
            if part.startswith("class_id=eq."):
                rows = [r for r in rows if r.get("class_id") == part[len("class_id=eq."):]]
        return [dict(r) for r in rows]

    def upsert(self, table, rows, on_conflict=""):
        self.calls.append(("upsert", table, on_conflict))
        for row in rows:
            self.t[table] = [r for r in self.t[table] if (r["class_id"], r["day"], r["period"]) != (row["class_id"], row["day"], row["period"])] + [dict(row)]
        return rows

    def delete(self, table, query):
        self.calls.append(("delete", table, query))
        want = dict(p.split("=eq.") for p in query.split("&"))
        self.t[table] = [r for r in self.t[table] if any(r.get(k) != v for k, v in want.items())]


class TestClassTimetable(helpers.AiCase):
    def login(self, role):
        self.fake = FakeCloud()
        self.svc._cloud_client = lambda: self.fake
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role}

    def test_only_the_administration(self):
        for role in ("teacher", "parent", ""):
            self.login(role)
            for call in (lambda: self.svc.class_timetables_overview(), lambda: self.svc.class_timetable_get("g4-a"),
                         lambda: self.svc.class_timetable_save("g4-a", {"grid": {}})):
                with self.assertRaises(AppError) as c:
                    call()
                self.assertEqual(c.exception.code, "cloud_admin_only")
        self.assertEqual(self.fake.calls, [])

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


if __name__ == "__main__":
    unittest.main()
