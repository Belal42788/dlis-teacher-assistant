"""Batch J: what the teacher clears reaches the parents' portal, a grade outside its range never gets in, nothing crashes on 'inf', and a sheet nobody received is not 'uploaded'."""
import base64
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError


class Fake:
    def __init__(self, students):
        self.students, self.calls = students, []

    def select(self, table, q): return self.students
    def upsert(self, table, rows, on): self.calls.append(("upsert", rows))
    def delete(self, table, q): self.calls.append(("delete", q))


class TestGradesBatchJ(AiCase):
    base = {"room_id": "g4-a", "trimester": 0, "week": 3}

    def upload(self, students):
        fake = Fake(students)
        with mock.patch.object(self.svc, "_cloud_cfg", return_value={"role": "teacher"}), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return self.svc.grades_upload(self.base), fake

    def test_a_class_with_no_students_is_refused_not_reported_as_sent(self):
        self.svc.put_students("g4-a", [])
        with self.assertRaises(AppError) as cm:
            self.upload([{"code": "s1", "display_name": "x"}])
        self.assertEqual(cm.exception.code, "no_students")

    def test_a_cleared_mark_is_removed_from_the_portal(self):
        names = self.svc.get_students("g4-a")["names"]
        server = [{"code": "s1", "display_name": names[0]}]
        self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"behavior": 5, "quiz": 10}}]})
        self.upload(server)
        self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"behavior": 5}}]})          # the quiz mark is cleared
        _res, fake = self.upload(server)
        deletes = [c[1] for c in fake.calls if c[0] == "delete"]
        self.assertEqual(len(deletes), 1)
        self.assertIn("student_code=in.(s1)", deletes[0])
        self.assertIn("item=not.in.(", deletes[0]); self.assertIn("Behavior", deletes[0]); self.assertNotIn("Quiz", deletes[0])

    def test_a_sheet_nobody_received_is_not_marked_uploaded(self):
        names = self.svc.get_students("g4-a")["names"]
        self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"behavior": 5}}]})
        res, _ = self.upload([{"code": "s9", "display_name": "A Totally Different Child"}])
        self.assertEqual(res["sent"], 0)
        self.assertEqual(self.svc.grades_get("g4-a", 0, 3)["uploaded"], "")

    def test_infinite_values_are_a_range_error_not_a_crash(self):
        names = self.svc.get_students("g4-a")["names"]
        for bad in ("1e999", "inf", "-inf", "Infinity"):
            with self.assertRaises(AppError):
                self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"behavior": bad}}]})
        self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"behavior": "nan"}}]})      # not a number: just empty
        self.assertEqual(self.svc.grades_get("g4-a", 0, 3)["students"][0]["marks"], {})

    def test_an_lms_mark_with_no_typed_maximum_still_has_a_ceiling(self):
        names = self.svc.get_students("g4-a")["names"]
        with self.assertRaises(AppError) as cm:
            self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"lms": 500}}]})
        self.assertEqual(cm.exception.code, "grade_out_of_range")
        with self.assertRaises(AppError):
            self.svc.grades_put({**self.base, "lms_max": 5000, "rows": []})                      # the maximum itself is bounded too
        self.svc.grades_put({**self.base, "rows": [{"name": names[0], "marks": {"lms": 100}}]})
        csv_text = "Student Name,Grade\nSara Ali Hassan,500\n"
        r = self.svc.grades_import({**self.base, "filename": "lms.csv", "data_b64": base64.b64encode(csv_text.encode()).decode()})
        self.assertEqual((r["imported"], len(r["invalid"])), (0, 1))
        with self.assertRaises(AppError):
            self.svc.grades_import({**self.base, "max": 5000, "filename": "lms.csv", "data_b64": base64.b64encode(csv_text.encode()).decode()})

    def test_the_lms_file_cannot_bring_in_grades_outside_the_range(self):
        csv_text = "Student Name,Grade (10)\nSara Ali Hassan,999\nOmar Samy,-5\nMona Adel,inf\n"
        r = self.svc.grades_import({**self.base, "filename": "lms.csv", "data_b64": base64.b64encode(csv_text.encode()).decode()})
        self.assertEqual(r["imported"], 0)
        self.assertEqual(len(r["invalid"]), 3)
        self.assertEqual([s["marks"].get("lms") for s in r["students"]][:2], [None, None])
