"""The pure decisions behind the end of the year, the LMS grade file and the uploads to the school server: plain data in, answer out, no files, no server."""
import unittest
from types import SimpleNamespace as NS

import helpers  # noqa: F401  (sets the import path and cuts the internet)
from app.core.errors import AppError
from app.core.lms_import import detect_columns, detect_max, match_scores
from app.core.people import num, pick_person
from app.core.upload_plans import plan_results_upload, plan_week_upload
from app.core.yearend_plan import fate, next_of, plan_year_end, safe_label, server_refusal, server_summary


def room(i, name=None):
    return NS(id=i, name=name or i, grade_id=i.rsplit("-", 1)[0])


class TestYearEnd(unittest.TestCase):
    def test_next_class(self):
        self.assertEqual(next_of("g4", "g4-b"), ("g5", "g5-b"))
        self.assertIsNone(next_of("g12", "g12-a"))
        self.assertIsNone(next_of("nope", "nope-a"))

    def test_fate(self):
        self.assertEqual(fate("g4", "g4-a", {"g5-a"}), "moves")
        self.assertEqual(fate("g4", "g4-a", set()), "elsewhere")
        self.assertEqual(fate("g12", "g12-a", {"g12-a"}), "graduated")
        self.assertEqual(fate("g4", "g4-a", {"g5-a"}, leaving=True), "left")

    def test_plan(self):
        rooms = [room("g4-a", "4A"), room("g5-a", "5A"), room("g12-a", "12A")]
        lists = {"g4-a": [{"name": "سارة"}, {"name": "علي"}], "g5-a": [{"name": "منى"}], "g12-a": [{"name": "هدى"}]}
        mapping = {"g4-a|سارة": {"student": "C1"}, "g4-a|علي": {"student": "C2"}, "g12-a|هدى": {"student": "C3"}, "g5-a|منى": {"student": "C4"}}
        p = plan_year_end(rooms, lists, {"g4-a": {"علي"}}, mapping)
        self.assertEqual([s["name"] for s in p.new_lists["g5-a"]], ["سارة"])
        self.assertEqual(p.new_lists["g4-a"], [])
        self.assertEqual(p.new_lists["g12-a"], [])
        self.assertEqual(p.report, {"moved": 1, "left": 1, "graduated": 1, "elsewhere": 1})
        self.assertEqual(sorted(p.removed), ["C2", "C3"])
        self.assertIn("g5-a|سارة", p.new_map)
        self.assertNotIn("g4-a|سارة", p.new_map)
        self.assertIn("g6-a|منى", p.new_map)                       # class g6-a does not exist here: the code still follows
        self.assertEqual(p.new_lists["g6-a"], [{"name": "منى"}])
        self.assertEqual(sorted(m["code"] for m in p.moved), ["C1", "C4"])
        self.assertEqual(p.left_rows, [["4A", "علي", "left"], ["12A", "هدى", "graduated"]])
        self.assertIn("g4-a|سارة", mapping)                         # the input is not changed

    def test_label_and_server_answers(self):
        self.assertEqual(safe_label("2025 / 2026"), "2025_2026")
        self.assertEqual(safe_label(""), "year")
        e = server_refusal(AppError("x", "already done on the server", status=400))
        self.assertEqual(e.code, "yearend_done")
        e = server_refusal(AppError("x", "boom", status=500))
        self.assertEqual((e.code, e.status), ("yearend_server_failed", 502))
        e = server_refusal(AppError("x", "run_year_end missing", status=404, http=404))
        self.assertEqual(e.code, "server_not_updated")
        s = server_summary({"moved": 3, "graduated": 2, "left_school": 1, "stayed": 1, "stayed_classes": ["g4-b", "zzz"], "marks": {"a": 5, "b": None}}, 4, 1)
        self.assertEqual((s["removed"], s["files"], s["files_failed"], s["marks_archived"]), (3, 3, 1, 5))
        self.assertEqual(s["stayed_classes"][0]["id"], "g4-b")
        self.assertEqual(s["stayed_classes"][1]["name"], "zzz")


class TestLmsImport(unittest.TestCase):
    def test_columns_by_heading(self):
        self.assertEqual(detect_columns([["Student", "Total (20)"], ["a", "5"]]), (0, 1))
        self.assertEqual(detect_columns([["الدرجة", "اسم الطالب"], ["5", "a"]]), (1, 0))

    def test_columns_by_content(self):
        rows = [["x", "y"], ["سارة", "7"], ["علي", "9"]]
        self.assertEqual(detect_columns(rows), (0, 1))

    def test_columns_missing(self):
        with self.assertRaises(AppError) as c:
            detect_columns([["x", "y"], ["1", "2"], ["3", "4"]])
        self.assertEqual(c.exception.code, "columns_not_found")

    def test_max(self):
        self.assertEqual(detect_max("Total (20)", 0), 20)
        self.assertEqual(detect_max("Score/10", None), 10)
        self.assertEqual(detect_max("Total (20)", 15), 15)         # what the teacher typed wins
        self.assertEqual(detect_max("Grade", 0), 0)
        self.assertEqual(detect_max("Grades 2026", 0), 0)          # a year is not a maximum
        with self.assertRaises(AppError):
            detect_max("x", 5000)

    def test_match(self):
        names = ["سارة محمد علي", "محمد أحمد", "محمد أحمد حسن"]
        body = [["سارة محمد علي", "8"], ["Sara", "x"], ["غريب تماما", "3"], ["محمد أحمد", "9"], ["سارة محمد علي", "99"], ["", "5"], ["Hidden", "-1"], ["Mona Ali", "4"]]
        r = match_scores(body, 0, 1, 10, names, ["Sara M Ali", "", ""])
        self.assertEqual(r.marks, {0: 8, 1: 9})
        self.assertEqual(r.invalid, ["سارة محمد علي", "Hidden"])
        self.assertEqual(r.unmatched, ["غريب تماما", "Mona Ali"])
        two = match_scores([["محمد أحمد", "5"]], 0, 1, 10, ["محمد أحمد علي", "محمد أحمد حسن"], [])
        self.assertEqual(two.ambiguous, ["محمد أحمد"])

    def test_numbers(self):
        self.assertEqual(num("7,5"), 7.5)
        self.assertIsNone(num("nan"))
        self.assertEqual(num("1e999"), 1e18)
        self.assertIsNone(num("abc"))
        self.assertEqual(pick_person([("a", "محمد أحمد")], "محمد أحمد"), ("a", False))


class TestUploadPlans(unittest.TestCase):
    theirs = [{"code": "A", "display_name": "سارة محمد"}, {"code": "B", "display_name": "علي حسن"}, {"code": "C", "display_name": "منى سعيد"}, {"code": "D", "display_name": "منى سعيد"}]

    def test_week(self):
        sheet = {"lms_max": 20, "parts": [{"key": "hw", "label": "Homework", "max": 5}, {"key": "q", "label": "Quiz", "max": 10}],
                 "students": [{"name": "سارة محمد", "marks": {"hw": 4, "lms": 15}}, {"name": "علي حسن", "marks": {}}, {"name": "منى سعيد", "marks": {"hw": 1}},
                              {"name": "غريب", "marks": {"hw": 1}}, {"name": "سارة محمد", "marks": {"old": 3}}]}
        p = plan_week_upload(sheet, self.theirs, [], "Math", 1, 2)
        self.assertEqual([(r["student_code"], r["item"], r["score"], r["max_score"]) for r in p.rows], [("A", "Homework", 4, 5), ("A", "Total", 15, 20)])
        self.assertEqual(p.gone, ["B", "A"])                       # no marks / only a deleted part's marks
        self.assertEqual(p.ambiguous, ["منى سعيد"])
        self.assertEqual(p.missing, ["غريب"])
        self.assertEqual(p.kept, {("Homework", "Total"): ["A"]})
        self.assertEqual(p.name_of, {"A": "سارة محمد"})
        self.assertEqual((p.rows[0]["trimester"], p.rows[0]["week"], p.rows[0]["subject"]), (1, 2, "Math"))

    def test_results(self):
        stu = [{"name": "سارة محمد", "term": 8, "final": 9, "term_max": 10, "final_max": 20}, {"name": "علي حسن", "term": None, "final": None, "term_max": 0, "final_max": 20},
               {"name": "غريب", "term": 1, "final": 1, "term_max": 10, "final_max": 20}, {"name": "منى سعيد", "term": 1, "final": 1, "term_max": 10, "final_max": 20}]
        p = plan_results_upload(stu, self.theirs, [], "Math", 2, 40, [{"k": 1}], lambda parts, s: [s["name"]])
        self.assertEqual(p.gone, ["B"])
        self.assertEqual((p.missing, p.ambiguous), (["غريب"], ["منى سعيد"]))
        self.assertEqual(p.rows, [{"student_code": "A", "trimester": 2, "subject": "Math", "avg_score": 8, "final_score": 9, "avg_max": 10, "final_max": 20, "parts": ["سارة محمد"]}])
        late = plan_results_upload([{"name": "علي حسن", "term": None, "final": 5, "term_max": 0, "final_max": 20}], self.theirs, [], "Math", 1, 40, [], lambda parts, s: [])
        self.assertEqual((late.no_average, late.rows[0]["avg_max"]), (["علي حسن"], 40))


if __name__ == "__main__":
    unittest.main()
