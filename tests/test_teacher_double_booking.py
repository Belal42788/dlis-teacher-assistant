"""A teacher booked in two places at once: clock times decide, period numbers only when there are no times."""
from helpers import AiCase
from test_results_publishing import TeacherCase


class CF:
    def __init__(self, rows): self.rows = rows
    def select(self, table, q): return list(self.rows)


class TestOneTeacherTwoPlaces(AiCase):
    def clashes(self, mine, others):
        return type(self.svc)._teacher_clashes(CF(others), "g4-a", mine)

    def test_two_lessons_that_overlap_on_the_clock_clash_even_with_different_period_numbers(self):
        mine = [{"day": "Sunday", "period": "4", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "sara  emad", "start_time": "10:30", "end_time": "11:10"}]
        self.assertEqual([(c["class_id"], c["period"]) for c in self.clashes(mine, other)], [("kg1-a", "3")])

    def test_the_same_period_number_on_a_different_clock_is_not_a_clash(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "09:30", "end_time": "10:10"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        self.assertEqual(self.clashes(mine, other), [])

    def test_without_clock_times_the_period_number_decides_as_before(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "", "end_time": ""}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "Sara Emad"}, {"class_id": "g5-a", "day": "Sunday", "period": "4", "teacher": "Sara Emad"},
                 {"class_id": "g6-a", "day": "Monday", "period": "3", "teacher": "Sara Emad"}]
        self.assertEqual([c["class_id"] for c in self.clashes(mine, other)], ["kg1-a"])

    def test_back_to_back_lessons_do_not_clash(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "4", "teacher": "Sara Emad", "start_time": "10:55", "end_time": "11:35"}]
        self.assertEqual(self.clashes(mine, other), [])


# TeacherCase is imported only so its module-level helpers stay shared; it adds no tests here
del TeacherCase
