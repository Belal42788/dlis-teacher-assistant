"""Batch M: the final result = each weekly part averaged on its own, turned into a mark out of 85, plus the 15 marks the teacher writes."""
from pathlib import Path
from unittest import mock

from helpers import AiCase
from app.core import gradeparts as GP
from app.core import results as R
from app.core.errors import AppError

P = {"behavior": 10, "attendance": 10, "classwork": 15, "homework": 15, "quiz": 20}


class TestResultArithmetic(AiCase):
    def test_every_part_is_averaged_on_its_own_then_scaled_to_85(self):
        weeks = [{"marks": {"A": {"behavior": 10, "classwork": 12, "homework": 15}}}, {"marks": {"A": {"behavior": 8, "classwork": 13, "homework": 9}}}]
        a = R.compute(weeks, ["A"], {"A": 14}, P)[0]
        self.assertEqual(a["parts"]["behavior"], 9); self.assertEqual(a["parts"]["classwork"], 12.5); self.assertEqual(a["parts"]["homework"], 12)
        self.assertEqual(a["term"], 71.19)                      # (9 + 12.5 + 12) / (10 + 15 + 15) * 85, rounded half up
        self.assertEqual((a["final"], a["total"]), (14, 85.19))
        self.assertEqual(a["label"]["ar"], "ممتاز")

    def test_parts_nobody_was_marked_on_are_left_out_but_a_missing_mark_counts_zero(self):
        weeks = [{"marks": {"A": {"behavior": 10, "quiz": 20}, "B": {"behavior": 10}}}]
        a, b = R.compute(weeks, ["A", "B"], {}, P)
        self.assertEqual(a["term"], 85)                          # behavior + quiz only: a class with no homework yet is not punished
        self.assertEqual(b["term"], 28.33)                       # B has no quiz mark where the class has one: 0 for it -> 10 / 30 * 85
        self.assertIsNone(a["total"])                             # no final mark yet: no total

    def test_an_absent_week_is_not_in_the_average_and_no_marks_means_no_result(self):
        weeks = [{"marks": {"A": {"behavior": 10}}}, {"marks": {}}, {"marks": {"A": {"behavior": 6}}}]
        a, c = R.compute(weeks, ["A", "C"], {}, P)
        self.assertEqual(a["parts"]["behavior"], 8)
        self.assertIsNone(c["term"])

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
    def __init__(self, released=False, sent_before=True):
        self.released, self.sent_before, self.calls = released, sent_before, []

    def select(self, table, q):
        if table == "results_release":
            return [{"class_id": "g4-a"}] if self.released else []
        if table == "results":
            return [{"student_code": "s1"}] if (self.released and self.sent_before) else []
        if table in ("school_settings", "class_timetable"):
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
        self.assertEqual((a["term"], a["final"], a["total"]), (74.8, 13.5, 88.3))     # (9 + 13) / (10 + 15) * 85
        self.assertIsNone(b["term"]); self.assertEqual(r["weeks"], 2)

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

    def test_a_subject_that_was_never_sent_gets_its_own_clear_message_when_the_class_is_already_published(self):
        fake = Fake(released=True, sent_before=False)
        with self.assertRaises(AppError) as e:
            self.upload(fake)
        self.assertEqual((e.exception.code, e.exception.status), ("results_released_new", 409))
        self.assertIn("not sent before", e.exception.message)
        self.assertFalse(fake.calls)                                   # nothing was written


class TestGradeParts(AiCase):
    def setUp(self):
        super().setUp()
        self.names = self.svc.get_students("g4-a")["names"]

    def put(self, parts, **more):
        """Changes on top of the school's five parts (what the settings box sends back): a part given by key replaces that one, the others are added."""
        base = [{"key": p["key"], "max": p["max"]} for p in GP.default_parts()]
        by = {x["key"]: x for x in parts if x.get("key")}
        merged = [by.get(b["key"], b) for b in base] + [x for x in parts if not x.get("key") or x["key"] not in {b["key"] for b in base}]
        return self.svc.grade_parts_put({"parts": merged, **more})["parts"]

    def test_every_part_can_be_taken_away_but_not_the_last_one(self):
        out = self.svc.grade_parts_put({"parts": [{"key": "behavior"}, {"key": "quiz", "max": 30}]})["parts"]
        self.assertEqual([(p["key"], p["max"]) for p in out], [("behavior", 10), ("quiz", 30)])
        self.assertEqual([p["key"] for p in self.svc.grades_get("g4-a", 0, 1)["parts"]], ["behavior", "quiz"])
        with self.assertRaises(AppError):
            self.svc.grade_parts_put({"parts": []})
        self.assertEqual(len(self.svc._parts()), 2)                              # the refused save changed nothing

    def test_taking_a_part_away_that_has_marks_needs_a_confirmation(self):
        self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": 1, "rows": [{"name": self.names[0], "marks": {"quiz": 18, "behavior": 9}}]})
        with self.assertRaises(AppError) as e:
            self.svc.grade_parts_put({"parts": [{"key": "behavior"}]})
        self.assertEqual(e.exception.code, "part_has_marks")
        self.assertEqual([(x["key"], x["marks"]) for x in e.exception.details["parts"]], [("quiz", 1)])
        self.assertEqual(len(self.svc._parts()), 5)                              # nothing was taken away yet
        self.svc.grade_parts_put({"parts": [{"key": "behavior"}], "confirm_drop": True})
        r = self.svc.results_get("g4-a", 0)["students"][0]
        self.assertEqual(r["parts"], {"behavior": 9})                            # the taken-away part no longer counts

    def test_the_five_school_parts_are_there_by_default(self):
        p = self.svc.grades_get("g4-a", 0, 1)["parts"]
        self.assertEqual([(x["key"], x["max"], x["builtin"]) for x in p], [("behavior", 10, True), ("attendance", 10, True), ("classwork", 15, True), ("homework", 15, True), ("quiz", 20, True)])

    def test_a_part_can_be_added_and_its_mark_changed_and_the_marks_are_kept(self):
        p = self.put([{"key": "quiz", "max": "25"}, {"key": "", "label": " Monthly  exam ", "max": 30}])
        self.assertEqual([x["max"] for x in p if x["key"] == "quiz"], [25])
        extra = [x for x in p if not x["builtin"]]
        self.assertEqual((extra[0]["label"], extra[0]["max"]), ("Monthly exam", 30))
        key = extra[0]["key"]
        self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": 1, "rows": [{"name": self.names[0], "marks": {key: 28, "quiz": 24}}]})
        self.assertEqual(self.svc.grades_get("g4-a", 0, 1)["students"][0]["marks"], {key: 28, "quiz": 24})
        with self.assertRaises(AppError):                                      # 31 is over its 30
            self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": 1, "rows": [{"name": self.names[0], "marks": {key: 31}}]})
        self.assertEqual([x["key"] for x in self.svc.grades_get("g4-a", 0, 1)["parts"]][-1], key)
        again = self.put([{"key": x["key"], "max": x["max"], "label": x["label"]} for x in p])        # saving the same list keeps the same part (same key)
        self.assertEqual([x["key"] for x in again], [x["key"] for x in p])

    def test_a_part_cannot_be_made_smaller_than_a_mark_already_written(self):
        self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": 1, "rows": [{"name": self.names[0], "marks": {"quiz": 18}}]})
        with self.assertRaises(AppError) as e:
            self.put([{"key": "quiz", "max": 15}])
        self.assertEqual(e.exception.code, "part_has_bigger_marks")
        self.assertEqual([x["max"] for x in self.svc.grades_get("g4-a", 0, 1)["parts"] if x["key"] == "quiz"], [20])

    def test_bad_parts_are_refused(self):
        for bad in ([{"key": "", "label": "", "max": 10}], [{"key": "", "label": "Quiz", "max": 10}], [{"key": "", "label": "A", "max": 0}],
                    [{"key": "", "label": "A", "max": 101}], [{"key": "", "label": "A", "max": "x"}], [{"key": "", "label": "A", "max": 5}, {"key": "", "label": "a", "max": 5}],
                    [{"key": "", "label": f"P{i}", "max": 5} for i in range(8)], [{"key": "", "label": "Total", "max": 5}]):
            with self.assertRaises(AppError, msg=str(bad)):
                self.put(bad)

    def test_the_final_result_counts_an_extra_part_with_its_own_mark(self):
        key = next(x["key"] for x in self.put([{"key": "", "label": "Monthly exam", "max": 30}]) if not x["builtin"])
        for week, marks in ((1, {"behavior": 10, key: 15}), (2, {"behavior": 10, key: 30})):
            self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": week, "rows": [{"name": self.names[0], "marks": marks}]})
        r = self.svc.results_get("g4-a", 0)
        self.assertEqual([p["key"] for p in r["parts"]], ["behavior", key])
        self.assertEqual(r["students"][0]["term"], 69.06)     # (10 + 22.5) / (10 + 30) * 85, half up


class AdminFake:
    def __init__(self):
        self.calls, self.release = [], []
        self.students = [{"code": "s1", "class_id": "g4-a", "display_name": "سارة علي", "display_name_en": "Sara Ali"}, {"code": "s2", "class_id": "g4-a", "display_name": "عمر سامي", "display_name_en": ""},
                         {"code": "s9", "class_id": "g5-a", "display_name": "x", "display_name_en": ""}]
        self.results = [{"student_code": "s1", "subject": "ICT", "avg_score": 70.5, "final_score": 12}, {"student_code": "s2", "subject": "ICT", "avg_score": 60, "final_score": None},
                        {"student_code": "s1", "subject": "Math", "avg_score": 80, "final_score": 10}, {"student_code": "s9", "subject": "ICT", "avg_score": 99, "final_score": 1}]

    def select(self, table, q):
        if table == "students":
            import re
            want = re.search(r"class_id=eq\.([^&]+)", q)
            return [s for s in self.students if not want or s["class_id"] == want.group(1)]
        if table == "results":
            return list(self.results)
        if table == "results_release":
            return list(self.release)
        return []

    def upsert(self, table, rows, on):
        self.calls.append(("upsert", table, rows))
        if table == "results_release":
            self.release = [{"released_at": "2026-12-05T00:00:00Z"}]

    def delete(self, table, q):
        self.calls.append(("delete", table, q))
        if table == "results_release":
            self.release = []


class TestResultsAdmin(AiCase):
    def run_with(self, fake, fn, role="admin"):
        cfg = {"role": role, "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return fn()

    def test_only_the_administration_can_do_any_of_it(self):
        for fn in (lambda: self.svc.results_admin_overview("g4-a", 0), lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}),
                   lambda: self.svc.results_scale_put({"scale": []}), lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0}), lambda: self.svc.results_admin_classes()):
            with self.assertRaises(AppError) as e:
                self.run_with(AdminFake(), fn, role="teacher")
            self.assertEqual(e.exception.status, 403)

    def test_the_overview_counts_only_this_class_and_says_how_much_is_complete(self):
        o = self.run_with(AdminFake(), lambda: self.svc.results_admin_overview("g4-a", 0))
        self.assertEqual(o["students"], 2)
        self.assertEqual([(s["subject"], s["students"], s["complete"]) for s in o["subjects"]], [("ICT", 2, 1), ("Math", 1, 1)])      # s9 is in another class
        self.assertFalse(o["released"])

    def test_publishing_and_taking_back(self):
        f = AdminFake()
        o = self.run_with(f, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True, "confirm_incomplete": True}))     # s2's ICT is not complete: the administration confirms
        self.assertTrue(o["released"])
        sent = next(c for c in f.calls if c[0] == "upsert")[2]
        self.assertEqual([{k: v for k, v in r.items() if k != "scale"} for r in sent], [{"class_id": "g4-a", "trimester": 0}])
        self.assertEqual(sent[0]["scale"][0]["min"], 85)                                       # the labels of the day it is published stay with the class
        o = self.run_with(f, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": False}))
        self.assertFalse(o["released"])

    def test_nothing_can_be_published_before_any_teacher_sent_results(self):
        f = AdminFake(); f.results = []
        with self.assertRaises(AppError) as e:
            self.run_with(f, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}))
        self.assertEqual(e.exception.code, "results_none")
        with self.assertRaises(AppError):
            self.run_with(AdminFake(), lambda: self.svc.results_release({"class_id": "../x", "trimester": 0, "release": True}))

    def test_the_scale_is_tidied_before_it_is_saved(self):
        f = AdminFake()
        self.run_with(f, lambda: self.svc.results_scale_put({"scale": [{"min": "60", "ar": "ناجح", "en": "Pass"}, {"min": 0, "ar": "راسب", "en": "Fail"}]}))
        saved = next(c for c in f.calls if c[0] == "upsert" and c[1] == "school_settings")[2][0]["value"]
        self.assertEqual([r["min"] for r in saved], [60, 0])

    def test_certificates_are_not_printed_before_the_academic_year_is_set(self):
        cal = self.svc.store.load_calendar(); cal.academic_year = ""; self.svc.store.save_calendar(cal)
        with self.assertRaises(AppError) as e:
            self.run_with(AdminFake(), lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0, "lang": "ar"}))
        self.assertEqual(e.exception.code, "year_not_set")

    def test_the_certificates_have_a_page_per_student_with_every_subject(self):
        out = self.run_with(AdminFake(), lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0, "lang": "ar"}))
        self.assertEqual((out["students"], out["subjects"]), (2, 2))
        page = Path(out["path"]).read_text(encoding="utf-8")
        self.assertEqual(page.count('<section class="sheet">'), 2)
        self.assertIn("سارة علي", page); self.assertIn("تكنولوجيا المعلومات", page)          # a known subject in Arabic
        self.assertIn("82.5", page); self.assertIn("جيد جدًا", page); self.assertNotIn(">99<", page)   # s9 (another class) is not there
        self.assertTrue(out["path"].endswith(".html"))
