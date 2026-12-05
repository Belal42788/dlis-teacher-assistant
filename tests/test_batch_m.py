"""Batch M: the final result = each weekly part averaged on its own, turned into a mark out of 85, plus the 15 marks the teacher writes."""
from unittest import mock

from helpers import AiCase
from app.core import results as R
from app.core.errors import AppError

P = {"behavior": 10, "attendance": 10, "classwork": 15, "homework": 15, "quiz": 20}


class TestResultArithmetic(AiCase):
    def test_every_part_is_averaged_on_its_own_then_scaled_to_85(self):
        weeks = [{"marks": {"A": {"behavior": 10, "classwork": 12, "homework": 15}}}, {"marks": {"A": {"behavior": 8, "classwork": 13, "homework": 9}}}]
        a = R.compute(weeks, ["A"], {"A": 14}, P)[0]
        self.assertEqual(a["parts"]["behavior"], 9); self.assertEqual(a["parts"]["classwork"], 12.5); self.assertEqual(a["parts"]["homework"], 12)
        self.assertEqual(a["out85"], 71.19)                      # (9 + 12.5 + 12) / (10 + 15 + 15) * 85, rounded half up
        self.assertEqual((a["final"], a["total"]), (14, 85.19))
        self.assertEqual(a["label"]["ar"], "ممتاز")

    def test_parts_nobody_was_marked_on_are_left_out_but_a_missing_mark_counts_zero(self):
        weeks = [{"marks": {"A": {"behavior": 10, "quiz": 20}, "B": {"behavior": 10}}}]
        a, b = R.compute(weeks, ["A", "B"], {}, P)
        self.assertEqual(a["out85"], 85)                          # behavior + quiz only: a class with no homework yet is not punished
        self.assertEqual(b["out85"], 28.33)                       # B has no quiz mark where the class has one: 0 for it -> 10 / 30 * 85
        self.assertIsNone(a["total"])                             # no final mark yet: no total

    def test_an_absent_week_is_not_in_the_average_and_no_marks_means_no_result(self):
        weeks = [{"marks": {"A": {"behavior": 10}}}, {"marks": {}}, {"marks": {"A": {"behavior": 6}}}]
        a, c = R.compute(weeks, ["A", "C"], {}, P)
        self.assertEqual(a["parts"]["behavior"], 8)
        self.assertIsNone(c["out85"])

    def test_rounding_is_half_up_and_labels_follow_the_scale(self):
        self.assertEqual(R.round_half_up(3.125), 3.13); self.assertEqual(R.round_half_up(2.675), 2.68)
        self.assertEqual([R.label_for(x)["en"] for x in (100, 85, 84.99, 75, 65, 50, 49.9, 0)], ["Excellent", "Excellent", "Very good", "Very good", "Good", "Pass", "Needs work", "Needs work"])
        self.assertIsNone(R.label_for(None))
        self.assertEqual(R.label_for(60, [{"min": 50, "ar": "ناجح", "en": "Pass"}, {"min": 0, "ar": "راسب", "en": "Fail"}])["ar"], "ناجح")

    def test_a_bad_scale_falls_back_to_the_default(self):
        self.assertEqual(R.clean_scale("nonsense"), R.DEFAULT_SCALE)
        self.assertEqual(R.clean_scale([{"min": "x", "ar": "a"}, {"min": 120, "ar": "b"}]), R.DEFAULT_SCALE)
        self.assertEqual(R.clean_scale([{"min": 60, "ar": "ناجح"}]), R.DEFAULT_SCALE)      # nothing starts at 0: somebody would get no label
        ok = R.clean_scale([{"min": 0, "ar": " راسب ", "en": ""}, {"min": 50, "ar": "ناجح", "en": "Pass"}])
        self.assertEqual([r["ar"] for r in ok], ["ناجح", "راسب"]); self.assertEqual(ok[1]["en"], "راسب")


class Fake:
    def __init__(self, released=False):
        self.released, self.calls = released, []

    def select(self, table, q):
        if table == "results_release":
            return [{"class_id": "g4-a"}] if self.released else []
        if table == "school_settings":
            return []
        return [{"code": "s1", "display_name": "Sara Ali Hassan"}, {"code": "s2", "display_name": "Omar Samy"}]

    def upsert(self, table, rows, on): self.calls.append(("upsert", table, rows))
    def delete(self, table, q): self.calls.append(("delete", table, q))


class TestResultsService(AiCase):
    def setUp(self):
        super().setUp()
        self.names = self.svc.get_students("g4-a")["names"]
        for week, marks in ((1, {"behavior": 10, "classwork": 12}), (2, {"behavior": 8, "classwork": 14})):
            self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": week, "rows": [{"name": self.names[0], "marks": marks}]})

    def upload(self, fake):
        cfg = {"role": "teacher", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return self.svc.results_upload({"room_id": "g4-a", "trimester": 0})

    def test_the_screen_shows_the_average_and_the_typed_final_mark(self):
        r = self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: "13,5", self.names[1]: ""}})
        a, b = r["students"]
        self.assertEqual((a["out85"], a["final"], a["total"]), (74.8, 13.5, 88.3))     # (9 + 13) / (10 + 15) * 85
        self.assertIsNone(b["out85"]); self.assertEqual(r["weeks"], 2)

    def test_a_final_mark_over_15_or_not_a_number_is_refused(self):
        for bad in ("16", "15.5", "-1", "abc", "nan"):
            with self.assertRaises(AppError, msg=bad):
                self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: bad}})

    def test_upload_sends_one_row_per_student_with_a_result_and_remembers_the_day(self):
        self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: 12}})
        fake = Fake()
        out = self.upload(fake)
        rows = next(c[2] for c in fake.calls if c[0] == "upsert")
        self.assertEqual(len(rows), 1); self.assertEqual((rows[0]["student_code"], rows[0]["final_score"], rows[0]["trimester"]), ("s1", 12, 0))
        self.assertEqual(out["sent"], 1)
        self.assertTrue(self.svc.results_get("g4-a", 0)["uploaded"])

    def test_nothing_is_sent_for_a_class_that_is_already_published(self):
        fake = Fake(released=True)
        with self.assertRaises(AppError) as e:
            self.upload(fake)
        self.assertEqual(e.exception.code, "results_released")
        self.assertFalse(fake.calls)
