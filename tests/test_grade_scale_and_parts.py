"""A bad grade scale is refused before saving, certificates for an empty class, and a part list sent in pieces."""
from unittest import mock
from helpers import AiCase
from app.core import results as R
from app.core.errors import AppError
from test_final_result import AdminFake


class TestGradeLabels(AiCase):
    def test_a_scale_is_checked_before_it_is_saved(self):
        good = R.validate_scale([{"min": "60", "ar": "ناجح", "en": "Pass"}, {"min": 0, "ar": "راسب", "en": "Fail"}, {"min": 90, "ar": "ممتاز", "en": ""}])
        self.assertEqual([(r["min"], r["en"]) for r in good], [(90, "ممتاز"), (60, "Pass"), (0, "Fail")])
        for bad in ([{"min": 90, "ar": "ممتاز"}, {"min": 60, "ar": "ناجح"}],                                 # nothing starts at 0
                    [{"min": 0, "ar": "ناجح"}, {"min": 75, "ar": "جيد"}, {"min": 75, "ar": "جيد جدًا"}],       # two at the same percentage
                    [], [{"min": 0, "ar": ""}], [{"min": "x", "ar": "a"}], [{"min": 120, "ar": "a"}, {"min": 0, "ar": "b"}],
                    [{"min": i, "ar": "x"} for i in range(11)]):
            with self.assertRaises(AppError, msg=str(bad)) as e:
                R.validate_scale(bad)
            self.assertEqual(e.exception.code, "scale_invalid")

    def test_saving_a_bad_scale_changes_nothing_on_the_server(self):
        f = AdminFake()
        with self.assertRaises(AppError):
            self.svc_run(f, lambda: self.svc.results_scale_put({"scale": [{"min": 90, "ar": "ممتاز"}, {"min": 60, "ar": "ناجح"}]}))
        self.assertFalse([c for c in f.calls if c[1] == "school_settings"])

    def svc_run(self, fake, fn):
        cfg = {"role": "admin", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return fn()

    def test_certificates_are_refused_for_a_class_with_no_results(self):
        f = AdminFake(); f.results = [r for r in f.results if r["student_code"] == "s9"]            # only another class has results
        with self.assertRaises(AppError) as e:
            self.svc_run(f, lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0}))
        self.assertEqual(e.exception.code, "results_none")


class TestPartsSentInPieces(AiCase):
    def test_a_part_sent_without_a_mark_keeps_the_mark_it_has_and_a_part_not_sent_is_taken_away(self):
        self.svc.grade_parts_put({"parts": [{"key": "behavior", "max": 12}, {"key": "homework", "max": 18}, {"key": "quiz", "max": 20}]})
        out = self.svc.grade_parts_put({"parts": [{"key": "homework"}, {"key": "quiz", "max": 25}]})["parts"]
        self.assertEqual({p["key"]: p["max"] for p in out}, {"homework": 18, "quiz": 25})
