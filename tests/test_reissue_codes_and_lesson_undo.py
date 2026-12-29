"""A new parent code for one student, one teacher written two ways is one teacher, a teacher in two classes at once is warned about,
and a lesson cannot be 'un-cancelled' on top of another one."""
import json
from datetime import date
from unittest import mock

from helpers import AiCase
from datetime import datetime

from app.core.errors import AppError
from app.server.teacher_accounts_service import name_key, unique_names


class Fake:
    def __init__(self, rows=None):
        self.rows, self.calls = rows or [], []

    def select(self, table, q): return self.rows
    def upsert(self, table, rows, on): self.calls.append(("upsert", table, rows))
    def delete(self, table, q): self.calls.append(("delete", table, q))
    def update(self, table, q, row): self.calls.append(("update", table, q, row))


class TestReissueAndLessonUndo(AiCase):
    def patched(self, role, fake):
        return mock.patch.object(self.svc, "_cloud_cfg", return_value={"role": role}), mock.patch.object(self.svc, "_cloud_client", return_value=fake)

    def test_reissue_makes_a_new_code_and_removes_the_old_one(self):
        path = self.svc._codes_path()
        path.write_text(json.dumps({"g4-a|Omar Samy": {"student": "s2", "activation": "AAAA1111"}}), encoding="utf-8")
        fake = Fake()
        a, b = self.patched("admin", fake)
        with a, b:
            r = self.svc.reissue_parent_code({"room_id": "g4-a", "name": "Omar Samy"})
        new = r["code"].replace("-", "")
        self.assertNotEqual(new, "AAAA1111")
        self.assertEqual(fake.calls[0][:2], ("upsert", "activation_codes"))     # the new one is there before the old one goes
        self.assertEqual(fake.calls[0][2][0]["max_uses"], 2)
        self.assertEqual(fake.calls[1][0], "update")                                  # the new code is stamped: it works for one month from today
        self.assertIn(new, fake.calls[1][2])
        r0 = fake.calls[1][3]
        self.assertEqual((datetime.fromisoformat(r0["expires_at"]) - datetime.fromisoformat(r0["printed_at"])).days, 30)
        self.assertEqual(fake.calls[2][0], "delete"); self.assertIn("AAAA1111", fake.calls[2][2])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["g4-a|Omar Samy"]["activation"], new)

    def test_reissue_is_for_the_administration_and_for_students_with_a_code(self):
        a, b = self.patched("teacher", Fake())
        with a, b, self.assertRaises(AppError) as e:
            self.svc.reissue_parent_code({"room_id": "g4-a", "name": "Omar Samy"})
        self.assertEqual(e.exception.status, 403)
        a, b = self.patched("admin", Fake())
        with a, b, self.assertRaises(AppError) as e:
            self.svc.reissue_parent_code({"room_id": "g4-a", "name": "Nobody"})
        self.assertEqual(e.exception.code, "codes_not_ready")

    def test_one_teacher_written_two_ways_is_one_teacher(self):
        self.assertEqual(name_key("Sara  Emad"), name_key("sara emad"))
        self.assertEqual(name_key("مُحَمَّد علي"), name_key("محمد علي"))
        self.assertNotEqual(name_key("Sara Emad"), name_key("Sara Emad Ali"))
        self.assertEqual(unique_names(["Sara  Emad", "sara emad", "Omar Samy", " "]), ["Omar Samy", "Sara Emad"])

    def test_a_teacher_in_two_classes_at_the_same_time_is_reported(self):
        other = [{"class_id": "g5-a", "day": "Sunday", "period": "1", "teacher": "Sara Emad / Omar Samy"},
                 {"class_id": "g5-a", "day": "Sunday", "period": "2", "teacher": "Sara Emad"}]
        rows = [{"day": "Sunday", "period": "1", "teacher": "sara  emad"}, {"day": "Monday", "period": "2", "teacher": "Sara Emad"}]
        clashes = self.svc._teacher_clashes(Fake(other), "g4-a", rows)
        self.assertEqual([(x["day"], x["period"], x["class_id"]) for x in clashes], [("Sunday", "1", "g5-a")])
        self.assertEqual(self.svc._teacher_clashes(Fake(other), "g4-a", [{"day": "Sunday", "period": "1", "teacher": ""}]), [])

    def test_a_period_taken_by_another_lesson_cannot_be_uncancelled(self):
        day = date.today().strftime("%A")
        if day in ("Friday", "Saturday"):
            self.skipTest("weekend")
        self.svc.put_timetable({"grid": {day: {"1": "g4-a"}}})
        if not self.svc.today()["school_day"]:
            self.skipTest("holiday today")
        self.svc.change_today({"action": "cancel", "period": "1"})
        self.svc.change_today({"action": "cover", "period": "1", "room_id": "g4-a", "note": "x"})
        with self.assertRaises(AppError) as e:
            self.svc.change_today({"action": "uncancel", "period": "1"})
        self.assertEqual(e.exception.status, 409)

    def _day_with(self, grid_row):
        day = date.today().strftime("%A")
        if day in ("Friday", "Saturday"):
            self.skipTest("weekend")
        self.svc.build_structure({"g4": ["A", "B"]})                                  # two classes of the same grade: g4-a and g4-b
        self.svc.put_timetable({"grid": {day: grid_row}})
        if not self.svc.today()["school_day"]:
            self.skipTest("holiday today")

    def test_bringing_back_a_moved_lesson_undoes_the_move_and_never_doubles_it(self):
        self._day_with({"3": "g4-a"})
        self.svc.change_today({"action": "move", "period": "3", "to": "4"})
        self.assertEqual([(s["period"], s["room_id"]) for s in self.svc.today()["sessions"]], [("4", "g4-a")])
        out = self.svc.change_today({"action": "uncancel", "period": "3"})            # the greyed lesson's "Bring it back"
        self.assertEqual([(s["period"], s["room_id"]) for s in out["sessions"]], [("3", "g4-a")])
        self.assertEqual(out["cancelled"], []); self.assertFalse(out["changed"])

    def test_bringing_back_one_half_of_a_swap_restores_both_lessons(self):
        self._day_with({"3": "g4-a", "4": "g4-b"})
        self.svc.change_today({"action": "move", "period": "3", "to": "4"})
        self.assertEqual({(s["period"], s["room_id"]) for s in self.svc.today()["sessions"]}, {("4", "g4-a"), ("3", "g4-b")})
        out = self.svc.change_today({"action": "uncancel", "period": "3"})
        self.assertEqual({(s["period"], s["room_id"]) for s in out["sessions"]}, {("3", "g4-a"), ("4", "g4-b")})
        self.assertFalse(out["changed"])

    def test_a_plainly_cancelled_lesson_still_comes_back_alone(self):
        self._day_with({"3": "g4-a", "5": "g4-b"})
        self.svc.change_today({"action": "cancel", "period": "3"}); self.svc.change_today({"action": "cancel", "period": "5"})
        out = self.svc.change_today({"action": "uncancel", "period": "3"})
        self.assertEqual([(s["period"], s["room_id"]) for s in out["sessions"]], [("3", "g4-a")])
        self.assertEqual([c["period"] for c in out["cancelled"]], ["5"])

    def test_a_server_without_the_expiry_columns_keeps_working_and_other_failures_show(self):
        class Old(Fake):
            def __init__(self, err): super().__init__(); self.err = err
            def update(self, table, q, row): raise self.err
        old = AppError("cloud_error", "Could not find the 'printed_at' column of 'activation_codes' in the schema cache", status=502, http=400, server_code="PGRST204")
        self.svc._stamp_codes(Old(old), ["AAAA1111"])                        # an older schema.sql: no limit, nothing breaks
        with self.assertRaises(AppError):
            self.svc._stamp_codes(Old(AppError("cloud_error", "permission denied", status=502, http=403)), ["AAAA1111"])
        fake = Fake(); self.svc._stamp_codes(fake, [f"C{i:07d}" for i in range(130)])
        self.assertEqual([c[0] for c in fake.calls], ["update"] * 3)         # long lists go in pieces
