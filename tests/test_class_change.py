"""A child who changes class (T1, T2 of the 13 December problems): the codes run moves the record instead of making a second one,
and one refused child never loses the rest of the class's marks."""
import tempfile
import unittest

import helpers  # noqa: F401  (the shared header: no real internet in tests)

from app.core.cloud import upsert_by_student
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service


class FakeServer:
    """Just enough of the school server for the codes run: students, codes, and a place that remembers what was sent."""

    def __init__(self):
        self.students: dict = {}
        self.sent: list = []

    def select(self, table, q):
        if table == "students":
            return [{"code": c, "display_name": r["display_name"], "display_name_en": "", "class_id": r["class_id"]} for c, r in self.students.items()
                    if f"class_id=eq.{r['class_id']}" in q or "class_id=in." in q and r["class_id"] in q]
        return []

    def upsert(self, table, rows, on=""):
        if table == "students":
            for r in rows:
                self.students[r["code"]] = {**self.students.get(r["code"], {}), **r}
        self.sent.append((table, rows))
        return rows

    def update(self, *a):
        return []


class TestStudentMovesClass(unittest.TestCase):
    def make(self, d):
        svc = Service(); svc.store = DataStore(d)
        svc._cloud_cfg = lambda: {"role": "admin", "uid": "a1"}
        srv = FakeServer(); svc._cloud_client = lambda: srv
        svc.build_structure({"g4": ["A", "B"]})
        return svc, srv

    def test_the_same_child_keeps_the_record_and_the_code(self):
        with tempfile.TemporaryDirectory() as d:
            svc, srv = self.make(d)
            svc.put_students("g4-a", ["علي حسن", "سارة عمر"]); svc.put_students("g4-b", ["منى سعيد"])
            svc.prepare_codes()
            code = {r["display_name"]: c for c, r in srv.students.items()}["سارة عمر"]
            self.assertEqual(len(srv.students), 3)
            svc.put_students("g4-a", ["علي حسن"]); svc.put_students("g4-b", ["منى سعيد", "سارة عمر"])      # the administration moves Sara to class B
            out = svc.prepare_codes()
            self.assertEqual(out["new"], 0)                                                      # no second record
            self.assertEqual(out["moved"], [{"name": "سارة عمر", "from": "g4-a", "to": "g4-b"}])
            self.assertEqual(len(srv.students), 3)
            self.assertEqual(srv.students[code]["class_id"], "g4-b")                              # the same code, now in the new class
            self.assertIsNone(srv.students[code]["archived_at"])
            self.assertEqual(svc.prepare_codes()["moved"], [])                                    # running it again moves nothing

    def test_a_clash_of_names_is_never_guessed(self):
        with tempfile.TemporaryDirectory() as d:
            svc, srv = self.make(d)
            svc.put_students("g4-a", ["علي حسن"]); svc.put_students("g4-b", ["علي حسن", "منى سعيد"])     # the same name in two classes: two different children
            svc.prepare_codes()
            svc.put_students("g4-a", [])                                                             # one of them leaves class A: nobody moved, nothing is moved
            out = svc.prepare_codes()
            self.assertEqual(out["moved"], [])
            self.assertEqual(out["new"], 0)


class RefusingServer:
    """Refuses (403) any request that carries the marks of the child 'sB', accepts everything else."""

    def __init__(self, students):
        self.students, self.calls, self.stored = students, [], []

    def select(self, table, q):
        if table == "students":
            return self.students
        return []

    def upsert(self, table, rows, on=""):
        self.calls.append(len(rows))
        if any(r["student_code"] == "sB" for r in rows):
            raise AppError("cloud_error", "new row violates row-level security policy (USING expression)", status=502, http=403)
        self.stored += rows
        return rows

    def delete(self, *a):
        return []


class TestOneRefusedChildDoesNotLoseTheClass(unittest.TestCase):
    def test_weekly_marks(self):
        with tempfile.TemporaryDirectory() as d:
            svc = Service(); svc.store = DataStore(d)
            svc._cloud_cfg = lambda: {"role": "teacher", "uid": "t1"}
            svc.build_structure({"g4": ["A"]}); svc.put_settings({"teacher_name": "Mr T", "subject": "ICT"})
            svc.put_students("g4-a", ["علي حسن", "سارة عمر", "منى سعيد"])
            srv = RefusingServer([{"code": "sA", "display_name": "علي حسن"}, {"code": "sB", "display_name": "سارة عمر"}, {"code": "sC", "display_name": "منى سعيد"}])
            svc._cloud_client = lambda: srv
            sheet = svc.grades_get("g4-a", 1, 1)
            key = sheet["parts"][0]["key"]
            svc.grades_put({"room_id": "g4-a", "trimester": 1, "week": 1, "rows": [{"name": s["name"], "marks": {key: 5}} for s in sheet["students"]]})
            out = svc.grades_upload({"room_id": "g4-a", "trimester": 1, "week": 1})
            self.assertEqual(out["refused"], ["سارة عمر"])                 # named, not lost in a vague error
            self.assertEqual({r["student_code"] for r in srv.stored}, {"sA", "sC"})      # the rest of the class was sent
            self.assertEqual(out["sent"], 2)


class TestUpsertByStudent(unittest.TestCase):
    def test_only_a_403_is_forgiven(self):
        class S(RefusingServer):
            def upsert(self, table, rows, on=""):
                if any(r["student_code"] == "sX" for r in rows):
                    raise AppError("cloud_error", "boom", status=502, http=500)
                return super().upsert(table, rows, on)
        srv = S([])
        with self.assertRaises(AppError) as cm:
            upsert_by_student(srv, "grades", [{"student_code": "sA"}, {"student_code": "sX"}])
        self.assertEqual(cm.exception.details["http"], 500)               # a broken server is still an error, it is not "refused children"
        ok = RefusingServer([])
        self.assertEqual(upsert_by_student(ok, "grades", [{"student_code": "sA"}, {"student_code": "sB"}, {"student_code": "sC"}]), ["sB"])
        self.assertEqual(ok.calls, [3, 1, 1, 1])                              # once for all, then one child at a time
        self.assertEqual(upsert_by_student(RefusingServer([]), "grades", []), [])
