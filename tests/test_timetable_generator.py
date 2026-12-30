"""The timetable draft: nobody is in two classes at once, a class has one lesson per place, a subject is spread over the week, what does not fit is reported (never hidden)."""
import unittest

import helpers
from app.core.errors import AppError
from app.server.timetable_generator import generate, names_of

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]
SECONDARY = [{"name": str(i), "start": f"{8 + i - 1:02d}:00", "end": f"{8 + i - 1:02d}:40"} for i in range(1, 7)]


def _all(made):
    return [(cid, r) for cid, rows in made["classes"].items() for r in rows]


def _teacher_clashes(made, span=lambda r: r["period"]):
    seen, clashes = {}, 0
    for cid, r in _all(made):
        for n in names_of(r["teacher"]):
            key = (n, r["day"], span(r))
            clashes += key in seen
            seen[key] = cid
    return clashes


class TestGenerator(unittest.TestCase):
    def test_a_plain_school_is_placed_completely_without_clashes(self):
        classes = ["g7-a", "g7-b", "g7-c"]
        periods = {c: SECONDARY for c in classes}
        needs = [{"class_id": c, "subject": s, "teacher": t, "lessons": n} for c in classes for s, t, n in (("Math", "Sara", 5), ("ICT", "Omar", 2), ("Art", "Nour", 1))]
        made = generate(needs, periods, DAYS)
        self.assertEqual(made["unplaced"], [])
        self.assertEqual(made["placed"], 24)
        self.assertEqual(_teacher_clashes(made), 0)                                           # Sara teaches 15 lessons in 30 places: never two classes at once
        for rows in made["classes"].values():
            self.assertEqual(len({(r["day"], r["period"]) for r in rows}), len(rows), "a place used twice in one class")
            math_days = [r["day"] for r in rows if r["subject"] == "Math"]
            self.assertEqual(sorted(math_days), sorted(set(math_days)), "five Math lessons on five different days")      # spread: one a day

    def test_a_subject_is_not_put_twice_on_a_day_even_when_the_other_day_is_busier(self):
        three = SECONDARY[:3]
        needs = [{"class_id": "g7-a", "subject": "Art", "teacher": "Zeina", "lessons": 3}, {"class_id": "g7-a", "subject": "Math", "teacher": "Yara", "lessons": 2}]
        for seed in range(12):
            made = generate(needs, {"g7-a": three}, ["Sunday", "Monday"], seed=seed)
            days = [r["day"] for r in made["classes"]["g7-a"] if r["subject"] == "Math"]
            self.assertEqual(sorted(days), ["Monday", "Sunday"], f"seed {seed}")

    def test_the_same_seed_gives_the_same_draft_and_another_seed_may_differ(self):
        periods = {"g7-a": SECONDARY, "g7-b": SECONDARY}
        needs = [{"class_id": c, "subject": "Math", "teacher": "Sara", "lessons": 4} for c in periods]
        self.assertEqual(generate(needs, periods, DAYS, seed=3), generate(needs, periods, DAYS, seed=3))
        self.assertNotEqual(generate(needs, periods, DAYS, seed=1)["classes"], generate(needs, periods, DAYS, seed=2)["classes"])

    def test_what_does_not_fit_is_reported(self):
        periods = {"g7-a": SECONDARY[:2], "g7-b": SECONDARY[:2]}                              # 2 periods x 5 days = 10 places for one teacher
        needs = [{"class_id": c, "subject": "Math", "teacher": "Sara", "lessons": 8} for c in periods]       # 16 lessons, but Sara can only be in one class at a time
        made = generate(needs, periods, DAYS)
        self.assertEqual(made["placed"], 10)
        self.assertEqual(sum(u["missing"] for u in made["unplaced"]), 6)
        self.assertEqual(_teacher_clashes(made), 0)

    def test_lessons_of_classes_left_as_they_are_count_for_the_teachers(self):
        fixed = [{"class_id": "g8-a", "day": d, "period": "1", "teacher": "sara ", "start_time": "08:00", "end_time": "08:40"} for d in DAYS]
        made = generate([{"class_id": "g7-a", "subject": "Math", "teacher": "Sara", "lessons": 3}], {"g7-a": SECONDARY}, DAYS, fixed)
        self.assertEqual(made["unplaced"], [])
        self.assertNotIn("1", {r["period"] for r in made["classes"]["g7-a"]})                 # period 1 is Sara's every day in the other class

    def test_clock_times_decide_not_the_period_number(self):
        """KG's lesson 3 is at 10:15, secondary's lesson 3 at 09:35: the same number is another moment, so one teacher can have both; the same clock is a clash."""
        kg = [{"name": "1", "start": "08:00", "end": "08:40"}, {"name": "2", "start": "08:40", "end": "09:20"}]
        later = [{"name": "1", "start": "08:40", "end": "09:20"}, {"name": "2", "start": "09:20", "end": "10:00"}]
        needs = [{"class_id": "kg1-a", "subject": "Art", "teacher": "Dina", "lessons": 1}, {"class_id": "g7-a", "subject": "Art", "teacher": "Dina", "lessons": 1}]
        made = generate(needs, {"kg1-a": kg, "g7-a": later}, ["Sunday"])
        self.assertEqual(made["unplaced"], [])
        self.assertEqual(_teacher_clashes(made, span=lambda r: (r["start"], r["end"])), 0)
        same = generate(needs, {"kg1-a": kg[:1], "g7-a": kg[:1]}, ["Sunday"])                  # one place, the same clock, one teacher: only one lesson fits
        self.assertEqual((same["placed"], sum(u["missing"] for u in same["unplaced"])), (1, 1))

    def test_two_teachers_in_one_cell_are_both_kept_free(self):
        periods = {"g7-a": SECONDARY[:1], "g7-b": SECONDARY[:1]}
        needs = [{"class_id": "g7-a", "subject": "Lab", "teacher": "Sara / Omar", "lessons": 1}, {"class_id": "g7-b", "subject": "Math", "teacher": "Omar", "lessons": 4}]       # Omar has 4 of the 5 days in g7-b: the lab (Sara + Omar) must take the fifth
        made = generate(needs, periods, DAYS)
        self.assertEqual(made["unplaced"], [])
        self.assertEqual(_teacher_clashes(made), 0)

    def test_a_lesson_without_a_teacher_is_placed_and_only_the_class_place_counts(self):
        made = generate([{"class_id": "g7-a", "subject": "Quran", "teacher": "", "lessons": 3}, {"class_id": "g7-b", "subject": "Quran", "teacher": "", "lessons": 3}], {"g7-a": SECONDARY, "g7-b": SECONDARY}, DAYS)
        self.assertEqual((made["placed"], made["unplaced"]), (6, []))

    def test_bad_needs_are_ignored_not_trusted(self):
        made = generate([{"class_id": "g7-a", "subject": "", "teacher": "x", "lessons": 3}, {"class_id": "g7-a", "subject": "Math", "lessons": "many"},
                         {"class_id": "g7-a", "subject": "Math", "lessons": 999}, {"class_id": "g7-a", "subject": "Art", "teacher": "x", "lessons": 1}], {"g7-a": SECONDARY}, DAYS)
        self.assertEqual([r["subject"] for r in made["classes"]["g7-a"]], ["Art"])


class FakeCloud:
    def __init__(self):
        self.t = {"class_timetable": [{"class_id": "g8-a", "day": "Sunday", "period": "1", "subject": "Math", "teacher": "Sara", "start_time": "08:15", "end_time": "08:55"}],
                  "students": [{"class_id": "g7-a"}], "teacher_classes": [{"class_id": "g7-a", "subject": "Math", "teacher_name": "Sara"}],
                  "class_subjects": [{"class_id": "g7-a", "subject": "Art", "owner_name": "Nour"}]}

    def select(self, table, query=""):
        return [dict(r) for r in self.t[table]]


class TestGeneratorPages(helpers.AiCase):
    def login(self, role):
        self.fake = FakeCloud()
        self.svc._cloud_client = lambda: self.fake
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role, "uid": "u-1"}

    def test_only_the_administration(self):
        self.login("teacher")
        with self.assertRaises(AppError) as c:
            self.svc.class_timetables_generator_info()
        self.assertEqual(c.exception.code, "cloud_admin_only")
        with self.assertRaises(AppError):
            self.svc.class_timetables_generate({"needs": [{"class_id": "g7-a", "subject": "Math", "lessons": 1}]})

    def test_the_starting_numbers_come_from_what_the_school_already_has(self):
        self.login("admin")
        info = self.svc.class_timetables_generator_info()
        byid = {c["id"]: c for c in info["classes"]}
        self.assertEqual(byid["g8-a"]["subjects"], [{"subject": "Math", "teacher": "Sara", "lessons": 1}])
        self.assertEqual(byid["g7-a"]["subjects"], [{"subject": "Art", "teacher": "Nour", "lessons": 0}, {"subject": "Math", "teacher": "Sara", "lessons": 0}])      # known, no lessons yet

    def test_a_draft_is_in_the_import_format_keeps_other_classes_and_writes_nothing(self):
        self.login("admin")
        made = self.svc.class_timetables_generate({"needs": [{"class_id": "g7-a", "subject": "Math", "teacher": "Sara", "lessons": 5}]})
        rows = made["classes"]["g7-a"]
        self.assertEqual((len(rows), made["unplaced"]), (5, []))
        self.assertTrue(all({"day", "period", "subject", "teacher", "start", "end"} <= set(r) for r in rows))
        self.assertNotIn(("Sunday", "1"), {(r["day"], r["period"]) for r in rows if r["teacher"] == "Sara" and r["start"] == "08:15"})      # Sara is busy then in g8-a
        self.assertEqual(len(self.fake.t["class_timetable"]), 1)                                 # nothing was saved
        for bad in (None, {}, {"needs": []}, {"needs": [{"class_id": "../x", "subject": "Math", "lessons": 1}]}, {"needs": "x"}):
            with self.assertRaises(AppError):
                self.svc.class_timetables_generate(bad)


if __name__ == "__main__":
    unittest.main()
