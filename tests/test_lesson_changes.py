"""A teacher's one-day change (cancel, move, cover) is sent to the school server, so the families see it; undoing it removes it there too."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service

DAY = "2026-10-28"        # a Wednesday
SIGNED_IN = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="u1", refresh="r")


class FakeServer:
    def __init__(self):
        self.rows, self.calls, self.down, self.refuse = [], [], False, set()

    def delete(self, table, query):
        self.calls.append(("delete", table, query))
        if self.down:
            raise AppError("cloud_offline", "no internet", status=503)
        self.rows = [r for r in self.rows if r["day"] != DAY]

    def upsert(self, table, rows, on=""):
        self.calls.append(("upsert", table, rows))
        if self.down:
            raise AppError("cloud_offline", "no internet", status=503)
        for r in rows:
            if r["class_id"] in self.refuse:
                raise AppError("cloud_forbidden", "refused", status=403)
            self.rows.append(r)
        return rows


def _svc(srv):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.build_structure({"g4": ["A", "B"]})
    svc.put_settings({"teacher_name": "Mr T", "subject": "ICT"})
    svc.put_timetable({"grid": {"Wednesday": {"1": "g4-a", "2": "g4-b"}}})
    cfg = svc._cloud_cfg(); cfg.update(SIGNED_IN); svc._cloud_save(cfg)
    svc._cloud_client = lambda: srv
    return svc


def _override(svc, **ov):
    tt = svc.store.load_timetable(); tt.overrides = {DAY: ov} if ov else {}; svc.store.save_timetable(tt)


class TestLessonChanges(unittest.TestCase):
    def test_cancel_move_and_cover_are_sent_from_the_classes_point_of_view(self):
        srv = FakeServer(); svc = _svc(srv)
        _override(svc, cancel=["1", "2"], extra=[{"period": "3", "room_id": "g4-a", "kind": "moved", "from": "1", "note": ""},
                                                 {"period": "4", "room_id": "g4-a", "kind": "cover", "note": "for Mr X"}])
        out = svc.lesson_changes_push(DAY)
        self.assertEqual((out["sent"], out["rows"]), (True, 4))
        by = {(r["class_id"], r["period"], r["kind"]): r for r in srv.rows}
        self.assertEqual(set(by), {("g4-a", "1", "cancelled"), ("g4-b", "2", "cancelled"), ("g4-a", "3", "moved"), ("g4-a", "4", "cover")})
        self.assertEqual(by[("g4-a", "3", "moved")]["from_period"], "1")
        self.assertEqual((by[("g4-a", "4", "cover")]["note"], by[("g4-a", "4", "cover")]["subject"], by[("g4-a", "4", "cover")]["teacher_name"]), ("for Mr X", "ICT", "Mr T"))
        self.assertNotIn("teacher_id", by[("g4-a", "1", "cancelled")])           # the server fills in who it is

    def test_undoing_everything_removes_the_rows_there_too(self):
        srv = FakeServer(); svc = _svc(srv)
        _override(svc, cancel=["1"])
        svc.lesson_changes_push(DAY)
        self.assertEqual(len(srv.rows), 1)
        _override(svc)
        self.assertTrue(svc.lesson_changes_push(DAY)["sent"])
        self.assertEqual(srv.rows, [])

    def test_a_class_the_server_refuses_does_not_stop_the_others(self):
        srv = FakeServer(); srv.refuse = {"g4-b"}; svc = _svc(srv)
        _override(svc, cancel=["1", "2"])
        out = svc.lesson_changes_push(DAY)
        self.assertEqual((out["sent"], out["rows"], out["refused"]), (True, 1, 1))
        self.assertEqual([r["class_id"] for r in srv.rows], ["g4-a"])

    def test_no_internet_is_remembered_and_sent_at_the_next_sign_in_of_that_day(self):
        srv = FakeServer(); srv.down = True; svc = _svc(srv)
        _override(svc, cancel=["1"])
        self.assertEqual(svc.lesson_changes_push(DAY)["sent"], False)
        self.assertTrue(svc._lesson_pending_path().exists())
        srv.down = False
        import datetime as _d
        real = _d.date
        class Fixed(real):
            @classmethod
            def today(cls):
                return real.fromisoformat(DAY)
        from app.server import lesson_changes_service
        lesson_changes_service.date = Fixed
        try:
            svc.lesson_changes_retry()
        finally:
            lesson_changes_service.date = real
        self.assertEqual(len(srv.rows), 1)
        self.assertFalse(svc._lesson_pending_path().exists())

    def test_a_teacher_who_is_not_signed_in_sends_nothing_and_remembers_nothing(self):
        srv = FakeServer(); svc = _svc(srv)
        cfg = svc._cloud_cfg(); cfg.update(refresh=""); svc._cloud_save(cfg)
        _override(svc, cancel=["1"])
        self.assertEqual(svc.lesson_changes_push(DAY), {"sent": False, "reason": "not_signed_in"})
        self.assertEqual(srv.calls, [])
        self.assertFalse(svc._lesson_pending_path().exists())

    def test_every_change_of_today_goes_through_the_sender(self):
        srv = FakeServer(); svc = _svc(srv); seen = []
        svc.lesson_changes_after_change = seen.append
        svc.change_today({"action": "restore"})
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
