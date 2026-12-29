"""The rules for changing one day's lessons, tried straight on the pure function (no files, no clock)."""
import unittest

import helpers  # noqa: F401  (sets the import path)
from app.core.day_changes import apply_change, clean_override, is_empty
from app.core.errors import AppError

NAMES = ["1", "2", "3", "4"]
GRID = {"1": "g4-a", "2": "g4-b", "3": "", "4": "g5-a"}          # the normal Sunday
ROOMS = {"g4-a", "g4-b", "g5-a", "g6-a"}


def change(ov=None, **b):
    ov = clean_override(ov or {})
    apply_change(ov, GRID, NAMES, ROOMS, b)
    return ov


def refused(code, ov=None, **b):
    with unittest.TestCase().assertRaises(AppError) as cm:
        change(ov, **b)
    unittest.TestCase().assertEqual(cm.exception.code, code)


class TestDayChanges(unittest.TestCase):
    def test_cancel_a_lesson(self):
        self.assertEqual(change(action="cancel", period="1")["cancel"], ["1"])

    def test_cancelling_an_empty_period_or_twice_is_refused(self):
        refused("no_session", action="cancel", period="3")
        refused("no_session", change(action="cancel", period="1"), action="cancel", period="1")

    def test_a_period_that_does_not_exist_is_refused(self):
        refused("bad_period", action="cancel", period="9")
        refused("bad_period", action="cancel")

    def test_uncancel_brings_it_back(self):
        ov = change(action="cancel", period="1")
        self.assertEqual(change(ov, action="uncancel", period="1")["cancel"], [])

    def test_a_cover_lesson_goes_into_a_free_period_only(self):
        ov = change(action="cover", period="3", room_id="g6-a", note="  Mr  Ali \n cover ")
        self.assertEqual(ov["extra"], [{"period": "3", "room_id": "g6-a", "kind": "cover", "note": "Mr Ali cover"}])
        refused("period_busy", action="cover", period="1", room_id="g6-a")
        refused("room_not_found", action="cover", period="3", room_id="nowhere")

    def test_a_cover_note_is_cut_at_80_characters(self):
        self.assertEqual(len(change(action="cover", period="3", room_id="g6-a", note="x" * 200)["extra"][0]["note"]), 80)

    def test_moving_a_lesson_to_a_free_period(self):
        ov = change(action="move", period="1", to="3")
        self.assertEqual(ov["cancel"], ["1"])
        self.assertEqual(ov["extra"], [{"period": "3", "room_id": "g4-a", "kind": "moved", "note": "", "from": "1"}])

    def test_moving_onto_a_lesson_swaps_the_two(self):
        ov = change(action="move", period="1", to="2")
        self.assertEqual(sorted(ov["cancel"]), ["1", "2"])
        self.assertEqual(sorted((x["period"], x["room_id"], x["from"]) for x in ov["extra"]), [("1", "g4-b", "2"), ("2", "g4-a", "1")])

    def test_moving_needs_a_lesson_and_another_period(self):
        refused("no_session", action="move", period="3", to="1")
        refused("bad_period", action="move", period="1", to="1")
        refused("bad_period", action="move", period="1", to="9")

    def test_bringing_back_a_moved_lesson_undoes_the_move_and_the_other_half_of_a_swap(self):
        ov = change(action="move", period="1", to="2")
        back = change(ov, action="uncancel", period="1")
        self.assertEqual((back["cancel"], back["extra"]), ([], []))
        self.assertTrue(is_empty(back))

    def test_bringing_back_a_lesson_a_cover_took_the_place_of_is_refused(self):
        ov = change(action="cancel", period="1")
        ov = change(ov, action="cover", period="1", room_id="g6-a")
        refused("period_busy", ov, action="uncancel", period="1")

    def test_duties_are_cancelled_and_restored_once(self):
        ov = change(action="cancel_duty", kind="break")
        ov = change(ov, action="cancel_duty", kind="break")
        self.assertEqual(ov["cancel_duties"], ["break"])
        self.assertEqual(change(ov, action="restore_duty", kind="break")["cancel_duties"], [])
        refused("invalid_data", action="cancel_duty", kind="lunch")

    def test_an_unknown_change_is_refused(self):
        refused("invalid_data", action="teleport", period="1")

    def test_stored_values_of_any_kind_are_cleaned(self):
        ov = clean_override({"cancel": [1, 2], "extra": [{"period": 3}], "cancel_duties": ["late"]})
        self.assertEqual((ov["cancel"], ov["extra"], ov["cancel_duties"]), (["1", "2"], [{"period": 3}], ["late"]))
        self.assertFalse(is_empty(ov))


if __name__ == "__main__":
    unittest.main()
