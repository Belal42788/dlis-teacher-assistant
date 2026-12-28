"""Changes for ONE day (cancel, move, swap, cover, duties): what the teacher's Today page and his timetable end up as. These pin the behaviour down before the code is cut into smaller parts."""
import datetime as _d
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server import changes_service
from app.server.service import Service

DAY = "2026-10-28"        # a Wednesday
real = _d.date


class Fixed(real):
    @classmethod
    def today(cls):
        return real.fromisoformat(DAY)


class TestChangeToday(unittest.TestCase):
    def setUp(self):
        self.svc = Service(); self.svc.store = DataStore(tempfile.mkdtemp())
        self.svc.build_structure({"g4": ["A", "B", "C"]})
        self.svc.put_settings({"teacher_name": "T", "subject": "ICT"})
        self.svc.put_timetable({"grid": {"Wednesday": {"1": "g4-a", "2": "g4-b"}}})
        self.svc.put_calendar(self.svc.school_calendar())
        self._old = changes_service.date; changes_service.date = Fixed

    def tearDown(self):
        changes_service.date = self._old

    def ch(self, **b):
        return self.svc.change_today({"date": DAY, **b})

    def rooms(self, out=None):
        """What Today shows: {period: (room, kind)} for the lessons that run."""
        out = out or self.svc.today(DAY)
        return {s["period"]: (s["room_id"], s.get("kind", "")) for s in out["sessions"]}

    def overrides(self):
        return self.svc.store.load_timetable().overrides

    def code(self, **b):
        with self.assertRaises(AppError) as e:
            self.ch(**b)
        return e.exception.code

    def test_only_today_can_be_changed(self):
        self.assertEqual(self.code(action="cancel", period="1", date="2026-10-29"), "today_only")
        self.assertEqual(self.code(action="fly", period="1"), "invalid_data")
        self.assertEqual(self.code(action="cancel", period="99"), "bad_period")
        self.assertEqual(self.overrides(), {})

    def test_cancel_and_bring_it_back(self):
        out = self.ch(action="cancel", period="1")
        self.assertEqual(self.rooms(out), {"2": ("g4-b", "")})
        self.assertEqual(self.overrides()[DAY]["cancel"], ["1"])
        self.assertEqual(self.code(action="cancel", period="3"), "no_session")            # nothing there to cancel
        self.ch(action="uncancel", period="1")
        self.assertEqual(self.rooms(), {"1": ("g4-a", ""), "2": ("g4-b", "")})
        self.assertEqual(self.overrides(), {})                                             # nothing left of the day's change

    def test_cover_takes_a_free_period_only(self):
        self.ch(action="cover", period="3", room_id="g4-c", note="  for   Mr  Ali ")
        self.assertEqual(self.rooms()["3"], ("g4-c", "cover"))
        self.assertEqual(self.overrides()[DAY]["extra"][0]["note"], "for Mr Ali")          # spaces are tidied
        self.assertEqual(self.code(action="cover", period="3", room_id="g4-a"), "period_busy")
        self.assertEqual(self.code(action="cover", period="1", room_id="g4-c"), "period_busy")       # his own lesson is there
        self.assertEqual(self.code(action="cover", period="4", room_id="g9-z"), "room_not_found")

    def test_cancelled_period_can_be_covered_but_the_old_lesson_then_cannot_come_back(self):
        self.ch(action="cancel", period="1")
        self.ch(action="cover", period="1", room_id="g4-c")
        self.assertEqual(self.code(action="uncancel", period="1"), "period_busy")           # it would be double-booked

    def test_move_into_a_free_period_and_undo(self):
        self.ch(action="move", period="1", to="4")
        self.assertEqual(self.rooms(), {"2": ("g4-b", ""), "4": ("g4-a", "moved")})
        self.ch(action="uncancel", period="1")                                             # bringing it back undoes the move
        self.assertEqual(self.rooms(), {"1": ("g4-a", ""), "2": ("g4-b", "")})
        self.assertEqual(self.overrides(), {})

    def test_swap_two_lessons_and_undo_both_halves(self):
        self.ch(action="move", period="1", to="2")
        self.assertEqual(self.rooms(), {"1": ("g4-b", "moved"), "2": ("g4-a", "moved")})
        self.ch(action="uncancel", period="1")
        self.assertEqual(self.rooms(), {"1": ("g4-a", ""), "2": ("g4-b", "")})
        self.assertEqual(self.overrides(), {})

    def test_move_needs_a_lesson_and_another_period(self):
        self.assertEqual(self.code(action="move", period="3", to="4"), "no_session")
        self.assertEqual(self.code(action="move", period="1", to="1"), "bad_period")
        self.assertEqual(self.code(action="move", period="1", to="99"), "bad_period")

    def test_duties_and_restore(self):
        self.ch(action="cancel_duty", kind="break")
        self.assertEqual(self.overrides()[DAY]["cancel_duties"], ["break"])
        self.ch(action="cancel_duty", kind="break")                                        # twice is still once
        self.assertEqual(self.overrides()[DAY]["cancel_duties"], ["break"])
        self.assertEqual(self.code(action="cancel_duty", kind="lunch"), "invalid_data")
        self.ch(action="restore_duty", kind="break")
        self.assertEqual(self.overrides(), {})
        self.ch(action="cancel", period="1"); self.ch(action="cover", period="3", room_id="g4-c"); self.ch(action="cancel_duty", kind="late")
        self.ch(action="restore")                                                          # everything of the day, at once
        self.assertEqual((self.overrides(), self.rooms()), ({}, {"1": ("g4-a", ""), "2": ("g4-b", "")}))

    def test_old_changes_are_forgotten_but_recent_ones_stay(self):
        tt = self.svc.store.load_timetable()
        tt.overrides = {"2026-10-01": {"cancel": ["1"]}, "2026-10-20": {"cancel": ["2"]}}
        self.svc.store.save_timetable(tt)
        self.ch(action="cancel", period="1")
        self.assertEqual(sorted(self.overrides()), ["2026-10-20", DAY])                      # older than 14 days is gone


if __name__ == "__main__":
    unittest.main()
