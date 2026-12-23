import unittest
from datetime import date

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core import paths
from app.core.academic import AcademicCalendar
from app.core.models import Calendar, Trimester, Grade, Period, Room, Stage, Structure, Timetable
from app.core.timetable import sessions_on


class TestStageTimes(unittest.TestCase):
    def test_the_same_lesson_number_is_at_the_time_of_its_stage(self):
        """In KG the break is after lesson 2 and in primary after lesson 3, so lesson 4 is not at 10:15 for them."""
        bell = paths.bell_schedule()
        structure = Structure(stages=[Stage(id="kg", name="KG"), Stage(id="primary", name="Primary"), Stage(id="high_school", name="High")],
                              grades=[Grade(id="kg1", name="KG1", stage_id="kg"), Grade(id="g4", name="G4", stage_id="primary"), Grade(id="g10", name="G10", stage_id="high_school")],
                              rooms=[Room(id="kg1-a", grade_id="kg1", name="KG1 A"), Room(id="g4-a", grade_id="g4", name="G4 A"), Room(id="g10-a", grade_id="g10", name="G10 A")])
        tt = Timetable(periods=[Period(**p) for p in bell["periods"]], grid={"Sunday": {"3": "kg1-a", "4": "g4-a"}, "Monday": {"4": "g10-a", "3": "g4-a"}})
        cal = AcademicCalendar(Calendar(trimesters=[Trimester(name="T1", start="2026-09-01", end="2026-12-31")]), ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"])
        sun = {s["period"]: s for s in sessions_on(date(2026, 11, 29), tt, cal, structure, bell["stages"])}      # a Sunday
        self.assertEqual((sun["3"]["start"], sun["3"]["end"]), ("10:15", "10:55"))      # KG lesson 3 comes after the KG break
        self.assertEqual((sun["4"]["start"], sun["4"]["end"]), ("10:55", "11:35"))      # primary lesson 4 comes after the primary break
        mon = {s["period"]: s for s in sessions_on(date(2026, 11, 30), tt, cal, structure, bell["stages"])}
        self.assertEqual((mon["4"]["start"], mon["4"]["end"]), ("10:15", "10:55"))      # high school keeps the main schedule
        self.assertEqual((mon["3"]["start"], mon["3"]["end"]), ("09:35", "10:15"))      # primary lesson 3 is before its break
        # without stage times (an older caller) nothing changes
        old = {s["period"]: s for s in sessions_on(date(2026, 11, 29), tt, cal, structure)}
        self.assertEqual(old["4"]["start"], "10:15")

    def test_a_lesson_at_another_time_is_shown_as_the_period_of_that_time_with_the_class_number_as_a_note(self):
        """A KG lesson that is lesson 3 for the class but happens at 10:15 is the teacher's period 4: the screen shows 4 and says «for them 3»."""
        bell = paths.bell_schedule()
        structure = Structure(stages=[Stage(id="kg", name="KG"), Stage(id="high_school", name="High")],
                              grades=[Grade(id="kg1", name="KG1", stage_id="kg"), Grade(id="g10", name="G10", stage_id="high_school")],
                              rooms=[Room(id="kg1-a", grade_id="kg1", name="KG1 A"), Room(id="g10-a", grade_id="g10", name="G10 A")])
        tt = Timetable(periods=[Period(**p) for p in bell["periods"]], grid={"Sunday": {"3": "kg1-a", "1": "g10-a"}})
        cal = AcademicCalendar(Calendar(trimesters=[Trimester(name="T1", start="2026-09-01", end="2026-12-31")]), ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"])
        sun = {s["period"]: s for s in sessions_on(date(2026, 11, 29), tt, cal, structure, bell["stages"])}
        self.assertEqual((sun["3"]["shown_period"], sun["3"]["class_period"]), ("4", "3"))
        self.assertNotIn("shown_period", sun["1"])                                                   # a lesson at the main time says nothing extra
        self.assertNotIn("shown_period", {s["period"]: s for s in sessions_on(date(2026, 11, 29), tt, cal, structure)}["3"])      # no own bell given: no note

    def test_the_school_times_match_the_real_class_timetables(self):
        """The stage lists have 8 lessons like the main one, in order, never overlapping, and the break sits where it says."""
        bell = paths.bell_schedule()
        for sid, spec in bell["stages"].items():
            self.assertEqual([p["name"] for p in spec["periods"]], [p["name"] for p in bell["periods"]], sid)
            hm = lambda x: int(x[:2]) * 60 + int(x[3:])
            ends = [hm(p["end"]) for p in spec["periods"]]
            starts = [hm(p["start"]) for p in spec["periods"]]
            self.assertTrue(all(a >= b for a, b in zip(starts[1:], ends)), sid)
            after = int(spec["break"]["after"])
            self.assertEqual(spec["periods"][after - 1]["end"], spec["break"]["start"], sid)
            self.assertEqual(spec["periods"][after]["start"], spec["break"]["end"], sid)


if __name__ == "__main__":
    unittest.main()
