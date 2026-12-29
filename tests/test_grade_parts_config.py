"""Nothing is fixed at 85 / 15 / 100 - the marks come from app/core/school_config.py (the school's, or one subject's own),
every part of the weekly sheet can be taken away, and the result certificate prints the parts as columns with each subject's own maximum."""
import re
import unittest
from pathlib import Path
from unittest import mock

from helpers import AiCase  # noqa: F401  (the shared header: no real internet in tests)
from test_results_publishing import Server, TeacherCase

from app.core import result_certificate as RC
from app.core import results as R
from app.core import school_config as SC
from app.core.errors import AppError
from app.core.paths import resources_dir


class TestSchoolConfig(unittest.TestCase):
    def test_the_school_file_is_consistent(self):
        self.assertEqual(SC.check(), [])

    def test_check_says_what_is_wrong(self):
        with mock.patch.object(SC, "FINAL_MAX", 0), mock.patch.object(SC, "PARTS", SC.PARTS + [dict(SC.PARTS[0])]):
            bad = " ".join(SC.check())
        self.assertIn("FINAL_MAX", bad); self.assertIn("key twice", bad)

    def test_a_subject_with_its_own_maximum_is_found_however_it_is_written(self):
        with mock.patch.dict(SC.SUBJECT_MAX, {"Art": {"term_max": 30, "final_max": 30}}):
            for typed in ("Art", " art ", "التربية الفنية", "ART"):
                self.assertEqual(R.limits(typed), (30, 30), typed)
            self.assertEqual(R.limits("Math"), (SC.TERM_MAX, SC.FINAL_MAX))


class TestMarksFollowTheConfig(TeacherCase):
    def test_by_default_it_is_the_85_and_15_of_the_school(self):
        r = self.svc.results_get("g4-a", 0)
        self.assertEqual((r["term_of"], r["final_of"], r["total_of"]), (85, 15, 100))
        a = r["students"][0]
        self.assertEqual((a["term"], a["final"], a["total"], a["total_max"]), (74.8, 12.0, 86.8, 100))

    def test_without_a_term_maximum_the_term_work_is_the_plain_sum_of_the_parts(self):
        with mock.patch.object(SC, "TERM_MAX", None):
            r = self.svc.results_get("g4-a", 0)
        self.assertEqual((r["term_of"], r["total_of"]), (25, 40))                       # behavior 10 + classwork 15 are the parts that were marked
        a = r["students"][0]
        self.assertEqual((a["term"], a["total"]), (22, 34))                            # 9 + 13, no conversion
        self.assertEqual(a["label"]["en"], "Excellent")                                 # 34 / 40 = 85 %

    def test_the_final_exam_can_have_any_maximum(self):
        with mock.patch.object(SC, "FINAL_MAX", 30):
            self.assertEqual(self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: "30"}})["students"][0]["total"], 104.8)
            with self.assertRaises(AppError):
                self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: "31"}})
            self.assertEqual(self.svc.results_get("g4-a", 0)["total_of"], 115)

    def test_a_subject_with_its_own_maximum_is_worked_out_on_it(self):
        with mock.patch.dict(SC.SUBJECT_MAX, {"ICT": {"term_max": 30, "final_max": 30}}):
            r = self.svc.results_get("g4-a", 0)
            a = r["students"][0]
            self.assertEqual((r["term_of"], r["final_of"], r["total_of"]), (30, 30, 60))
            self.assertEqual((a["term"], a["total"], a["total_max"]), (26.4, 38.4, 60))   # 22 / 25 * 30, then + the typed 12
            self.assertEqual(a["label"]["en"], "Pass")                                    # 38.4 / 60 = 64 %: the labels are percentages
            srv = Server(); self.upload(srv)
        row = srv.results[0]
        self.assertEqual((row["avg_score"], row["avg_max"], row["final_max"]), (26.4, 30, 30))

    def test_an_upload_carries_the_maximums_and_the_parts_for_the_certificate(self):
        srv = Server(); self.upload(srv)
        row = srv.results[0]
        self.assertEqual((row["avg_max"], row["final_max"]), (85, 15))
        self.assertEqual(row["parts"], [{"k": "behavior", "ar": "السلوك", "en": "Behavior", "v": 9, "m": 10}, {"k": "classwork", "ar": "أعمال الصف", "en": "Classwork", "v": 13, "m": 15}])

    def test_a_server_that_does_not_know_the_new_columns_is_told_so(self):
        class Old(Server):
            def upsert(self, table, rows, on=""):
                raise AppError("cloud_error", "column not found", status=502, http=400, server_code="PGRST204")
        with self.assertRaises(AppError) as e:
            self.upload(Old())
        self.assertEqual(e.exception.code, "server_not_updated")

    def test_a_label_is_a_percentage_of_the_subjects_own_total(self):
        self.assertEqual(R.label_for(47, None, 60)["en"], "Very good")                   # 78 %
        self.assertEqual(R.label_for(47, None)["en"], "Needs work")                      # the same 47 out of 100
        self.assertIsNone(R.label_for(None, None, 60))


CODE = "ZQ-CODE-77"


def sample(extra_subject_max=False):
    parts = [{"k": "behavior", "ar": "السلوك", "en": "Behavior", "v": 9, "m": 10}, {"k": "quiz", "ar": "اختبار قصير", "en": "Quiz", "v": 18.5, "m": 20}]
    rows = {(CODE, "Math"): {"term": 63, "term_max": 70, "final": 28, "final_max": 30, "parts": parts},
            (CODE, "Art"): {"term": 23, "term_max": 30 if extra_subject_max else 70, "final": 24, "final_max": 30, "parts": parts[:1]}}
    return dict(class_label="Grade 4 A", class_id="g4-a", trimester="T1", tri_index=0, year="2026-2027", students=[{"code": CODE, "name": "Sara Ali"}], subjects=["Math", "Art"], rows=rows,
                scale=None, resources=resources_dir())


class TestCertificate(unittest.TestCase):
    def test_the_font_and_the_logo_are_in_the_page_once_however_many_students(self):
        kw = sample(); kw["students"] = [{"code": f"c{i}", "name": f"S{i}"} for i in range(5)]
        kw["rows"] = {(f"c{i}", sub): v for i in range(5) for (_c, sub), v in sample()["rows"].items()}
        page = RC.build(lang="ar", **kw)
        self.assertEqual(page.count("@font-face"), 2)                                    # Regular and Bold, once
        self.assertEqual(page.count("data:image/png;base64,"), 1)
        self.assertEqual(page.count('<section class="sheet">'), 5)
        self.assertLess(len(page), 1_200_000)

    def test_arabic_is_all_arabic_and_the_student_code_is_never_printed(self):
        page = RC.build(lang="ar", **sample())
        for word in ("شهادة نتيجة", "الفصل الدراسي الأول", "اسم الطالب", "أعمال الترم", "النهائي", "المجموع", "التقدير", "مدرس المادة", "مدير المدرسة", "المتوسط العام", SC.SCHOOL_NAME_AR, "السلوك"):
            self.assertIn(word, page)
        self.assertNotIn("ZQ-CODE", page)
        self.assertIn('dir="rtl"', page); self.assertIn("DLIS-2026-G4A-T1-001", page)

    def test_the_number_is_different_for_every_class_of_the_school(self):
        a, b = sample(), dict(sample(), class_label="Grade 7 A", class_id="g7-a")
        na = set(re.findall(r"DLIS-\d{4}-[A-Z0-9]+-T1-\d{3}", RC.build(lang="en", **a)))
        nb = set(re.findall(r"DLIS-\d{4}-[A-Z0-9]+-T1-\d{3}", RC.build(lang="en", **b)))
        self.assertEqual((na, nb), ({"DLIS-2026-G4A-T1-001"}, {"DLIS-2026-G7A-T1-001"}))

    def test_english_is_all_english_and_the_grade_follows_the_percentage_not_the_language(self):
        en, ar = RC.build(lang="en", **sample()), RC.build(lang="ar", **sample())
        for word in ("Result Certificate", "First Trimester", "Student name", "Term work", "Subject Teacher", "Overall average", "Behavior"):
            self.assertIn(word, en)
        self.assertNotIn("شهادة", en); self.assertIn('dir="ltr"', en)
        self.assertEqual(re.findall(r'<span class="pill[^"]*">([^<]*)</span>', en)[:2], ["Excellent", "Needs work"])     # Math 91 %, Art 47 %
        self.assertEqual(re.findall(r'<span class="pill[^"]*">([^<]*)</span>', ar)[:2], ["ممتاز", "ضعيف"])

    def test_the_header_carries_the_maximum_while_all_subjects_share_it(self):
        page = RC.build(lang="en", **sample())
        self.assertIn('<th class="">Behavior<span class="m">/10</span>', page.replace("\n", ""))
        self.assertNotIn('<span class="of', page.split("<tbody>")[1].split("</tbody>")[0].split("Art")[0])      # Math's cells are clean

    def test_as_soon_as_one_subject_has_its_own_maximum_the_maximum_moves_beside_each_mark(self):
        page = RC.build(lang="en", **sample(True))
        body = page.split("<tbody>")[1].split("</tbody>")[0]
        self.assertIn('63<span class="of ltr">/ 70</span>', body); self.assertIn('23<span class="of ltr">/ 30</span>', body)
        self.assertNotIn('Term work<span class="m">', page)                                                       # no maximum in that header any more
        self.assertIn('Behavior<span class="m">/10</span>', page)                                                 # the part columns still share theirs
        self.assertTrue("84.7 / 100" in page.replace("\n", ""))                                                    # (91 % + 78.3 %) / 2: percentages, so the two weigh the same

    def test_each_part_is_a_column_and_a_subject_without_it_shows_a_dash(self):
        page = RC.build(lang="en", **sample())
        head = page.split("<thead>")[1].split("</thead>")[0]
        self.assertEqual([x for x in re.findall(r"<th[^>]*>([A-Za-z ]+)", head)], ["Subject", "Behavior", "Quiz", "Term work", "Final", "Total", "Grade"])
        art = [r for r in page.split("<tbody>")[1].split("</tr>") if ">Art<" in r][0]
        self.assertIn("—", art)                                                                                   # Art has no quiz mark

    def test_everything_from_the_server_is_escaped(self):
        kw = sample()
        kw["students"] = [{"code": "x", "name": "<b>Bad</b>"}]
        kw["rows"] = {("x", "Math"): {"term": 5, "term_max": 10, "final": 5, "final_max": 10, "parts": [{"k": "a", "ar": "<script>alert(1)</script>", "en": "<img src=x onerror=y>", "v": 1, "m": 2}]}}
        kw["subjects"] = ["<i>Math</i>"]; kw["rows"] = {("x", "<i>Math</i>"): kw["rows"][("x", "Math")]}
        page = RC.build(lang="en", **kw)
        self.assertNotIn("<script>alert", page); self.assertNotIn("<img src=x", page); self.assertNotIn("<b>Bad", page); self.assertNotIn("<i>Math", page)

    def test_damaged_part_data_is_ignored_not_fatal(self):
        kw = sample()
        kw["rows"][(CODE, "Math")]["parts"] = [{"k": "a"}, "x", None, {"k": "b", "m": "0", "v": 1}, {"k": "c", "m": 5, "v": "abc"}]
        self.assertIn("Math", RC.build(lang="en", **kw))

    def test_many_parts_switch_to_the_compact_page_and_the_colours_are_the_logos(self):
        kw = sample()
        many = [{"k": f"p{i}", "ar": f"جزء {i}", "en": f"Part {i}", "v": 1, "m": 5} for i in range(10)]
        kw["rows"] = {k: {**v, "parts": many} for k, v in kw["rows"].items()}
        page = RC.build(lang="en", **kw)
        self.assertIn("font-size:7.4pt", page)
        for colour in SC.COLORS.values():
            self.assertIn(colour, page)
        for gone in ("#3487BE", "#7CB82A", "#2a2a72"):
            self.assertNotIn(gone.lower(), page.lower())

    def test_a_student_with_no_result_gets_a_page_that_says_so(self):
        kw = sample(); kw["rows"] = {}
        self.assertIn("No results", RC.build(lang="en", **kw))

    def test_the_font_and_logo_files_named_in_the_config_exist(self):
        self.assertTrue(Path(resources_dir() / SC.CERT_FONT_BOLD).exists() and Path(resources_dir() / SC.CERT_LOGO).exists())


if __name__ == "__main__":
    unittest.main()
