"""Behaviour notes and the seating chart (kept on the teacher's computer): the rules about who may be in them."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service


class Base(unittest.TestCase):
    def setUp(self):
        self.svc = Service(); self.svc.store = DataStore(tempfile.mkdtemp())
        self.svc.build_structure({"g4": ["A"]})
        self.svc.put_students("g4-a", ["سارة", "عمر", "هدى"])

    def code(self, fn, *a):
        with self.assertRaises(AppError) as e:
            fn(*a)
        return e.exception.code


class TestBehaviourNotes(Base):
    def save(self, **b):
        return self.svc.behavior_save({"room_id": "g4-a", "student": "سارة", "kind": "good", "note": "Helped", "date": "2026-10-28", **b})["note"]

    def test_a_note_is_tidied_kept_and_counted(self):
        n = self.save(note="  Helped   a classmate ")
        self.assertEqual(n["note"], "Helped a classmate")
        self.save(student="عمر", kind="concern", note="Late")
        out = self.svc.behavior_list("g4-a")
        self.assertEqual(out["counts"]["سارة"], {"good": 1, "concern": 0, "open": 0})
        self.assertEqual(out["counts"]["عمر"], {"good": 0, "concern": 1, "open": 1})
        self.assertEqual(out["counts"]["هدى"], {"good": 0, "concern": 0, "open": 0})

    def test_a_follow_up_is_closed_and_opened_again_but_only_a_concern_can_be_done(self):
        c = self.save(kind="concern", note="Talk to parents")
        self.assertTrue(self.svc.behavior_done(c["id"], True)["note"]["done"])
        self.assertEqual(self.svc.behavior_list("g4-a")["counts"]["سارة"]["open"], 0)
        self.assertFalse(self.svc.behavior_done(c["id"], False)["note"]["done"])
        g = self.save(note="Great")
        self.assertFalse(self.svc.behavior_done(g["id"], True)["note"]["done"])

    def test_editing_keeps_one_note_and_deleting_removes_it(self):
        n = self.save()
        self.save(id=n["id"], note="Helped twice")
        self.assertEqual([x["note"] for x in self.svc.behavior_list("g4-a")["notes"]], ["Helped twice"])
        self.svc.behavior_delete(n["id"])
        self.assertEqual(self.svc.behavior_list("g4-a")["notes"], [])

    def test_wrong_input_is_refused_and_nothing_is_saved(self):
        for bad, code in (({"student": "مجهول"}, "student_not_found"), ({"kind": "meh"}, "invalid_data"), ({"note": "  "}, "note_empty"), ({"date": "28/10"}, "invalid_data"),
                          ({"id": "ghost"}, "note_not_found"), ({"room_id": "g9-z"}, "room_not_found")):
            self.assertEqual(self.code(lambda: self.save(**bad)), code, bad)
        self.assertEqual(self.code(self.svc.behavior_done, "../x", True), "bad_id")
        self.assertEqual(self.code(self.svc.behavior_done, "ghost", True), "note_not_found")
        self.assertEqual(self.svc.behavior_list("g4-a")["notes"], [])

    def test_a_student_who_left_the_class_keeps_the_note_but_has_no_count(self):
        self.save()
        self.svc.put_students("g4-a", ["عمر", "هدى"])
        out = self.svc.behavior_list("g4-a")
        self.assertEqual(len(out["notes"]), 1)
        self.assertNotIn("سارة", out["counts"])


class TestSeating(Base):
    def test_default_chart_then_a_saved_one(self):
        first = self.svc.seating_get("g4-a")
        self.assertEqual((first["rows"], first["cols"], first["saved"]), (5, 6, False))
        out = self.svc.seating_save({"room_id": "g4-a", "rows": 2, "cols": 3, "seats": {"0-0": "سارة", "1-2": "عمر"}})
        self.assertEqual((out["rows"], out["cols"], out["seats"], out["saved"]), (2, 3, {"0-0": "سارة", "1-2": "عمر"}, True))

    def test_a_smaller_grid_drops_seats_outside_it_and_a_student_who_left_loses_the_seat(self):
        self.svc.seating_save({"room_id": "g4-a", "rows": 3, "cols": 3, "seats": {"0-0": "سارة", "2-2": "عمر"}})
        out = self.svc.seating_save({"room_id": "g4-a", "rows": 2, "cols": 2, "seats": {"0-0": "سارة", "2-2": "عمر"}})
        self.assertEqual(out["seats"], {"0-0": "سارة"})
        self.svc.put_students("g4-a", ["عمر", "هدى"])
        self.assertEqual(self.svc.seating_get("g4-a")["seats"], {})

    def test_wrong_input_is_refused(self):
        def save(**b):
            return lambda: self.svc.seating_save({"room_id": "g4-a", "rows": 2, "cols": 2, "seats": {}, **b})
        self.assertEqual(self.code(save(rows="x")), "invalid_data")
        self.assertEqual(self.code(save(rows=0)), "invalid_data")
        self.assertEqual(self.code(save(cols=13)), "invalid_data")
        self.assertEqual(self.code(save(seats={"a-b": "سارة"})), "invalid_data")
        self.assertEqual(self.code(save(seats={"0-0": "مجهول"})), "student_not_found")
        self.assertEqual(self.code(save(seats={"0-0": "سارة", "0-1": "سارة"})), "invalid_data")        # one seat each
        self.assertEqual(self.code(save(room_id="g9-z")), "room_not_found")
        self.assertFalse(self.svc.seating_get("g4-a")["saved"])


if __name__ == "__main__":
    unittest.main()
