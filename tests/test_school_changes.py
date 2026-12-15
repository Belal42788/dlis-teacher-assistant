"""A teacher who works with a school is told what the administration changed, and takes it with one button. Nobody else is told anything."""
import re
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.core.structure_service import build_from_selection
from app.server.service import Service

CONNECTED = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="u1")


class FakeServer:
    def __init__(self):
        self.rows = []                                   # {"id", "kind"}
        self.down = False
        self.asked = []

    def add(self, *kinds):
        for k in kinds:
            self.rows.append({"id": len(self.rows) + 1, "kind": k})

    def select(self, table, query="select=*"):
        self.asked.append((table, query))
        if self.down:
            raise AppError("cloud_offline", "no internet", status=503)
        if table != "school_changes":
            return []
        gt = re.search(r"id=gt\.(\d+)", query)
        rows = [r for r in self.rows if not gt or r["id"] > int(gt.group(1))]
        if "order=id.desc" in query:
            rows = sorted(rows, key=lambda r: -r["id"])
        return rows[:int(re.search(r"limit=(\d+)", query).group(1))]


def _svc(srv, **cloud):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": "ICT"})
    cfg = svc._cloud_cfg(); cfg.update(cloud); svc._cloud_save(cfg)
    svc._cloud_client = lambda: srv
    return svc


class TestSchoolChanges(unittest.TestCase):
    def test_a_computer_that_never_looked_is_offered_the_schools_data_once(self):
        srv = FakeServer(); srv.add("students", "timetable", "calendar")
        svc = _svc(srv, **CONNECTED)
        first = svc.school_changes()
        self.assertEqual((first["active"], first["kinds"], first["first"]), (True, ["timetable", "calendar"], True))   # its own copy may be last year's; a names-only change is not worth a notice
        took = []
        svc.timetable_from_school = lambda apply=False, pick="": took.append(apply) or {"applied": True, "lessons": 1}
        svc.calendar_from_school = lambda: {}
        svc.school_changes_apply(None)
        self.assertEqual(took, [True])
        again = svc.school_changes()
        self.assertEqual((again["kinds"], again["first"]), ([], False))
        srv.add("timetable")
        self.assertEqual(svc.school_changes()["kinds"], ["timetable"])

    def test_a_computer_that_never_looked_holds_back_its_old_classes_until_it_took_the_school_timetable(self):
        srv = FakeServer(); srv.add("year_end")
        pushed = []
        srv.insert = lambda table, row: pushed.append(row)
        srv.upsert = lambda *a, **k: pushed.append(a)
        svc = _svc(srv, **CONNECTED)
        self.assertTrue(svc.cloud_sync_classes()["held"])
        self.assertEqual(pushed, [])

    def test_many_changes_become_one_notice_per_kind_with_the_count(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("calendar", "timetable", "timetable", "students", "year_end")
        n = svc.school_changes()
        self.assertEqual(n["kinds"], ["timetable", "calendar", "students", "year_end"])        # always in the same order
        self.assertEqual((n["changes"], n["upto"]), (5, 5))

    def test_dismissing_clears_it_and_only_newer_changes_come_back(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("timetable")
        n = svc.school_changes()
        svc.school_changes_seen(n["upto"])
        self.assertEqual(svc.school_changes()["kinds"], [])
        srv.add("calendar")
        self.assertEqual(svc.school_changes()["kinds"], ["calendar"])
        with self.assertRaises(AppError):
            svc.school_changes_seen("x")

    def test_nobody_but_a_connected_teacher_is_told(self):
        srv = FakeServer(); srv.add("timetable")
        for cloud in (dict(CONNECTED, role="admin"), dict(CONNECTED, role="it"), dict(CONNECTED, mode="offline"), dict(CONNECTED, role="parent"), {}):
            svc = _svc(srv, **cloud)
            self.assertEqual(svc.school_changes(), {"active": False, "kinds": [], "changes": 0, "upto": 0, "first": False}, cloud)
        self.assertEqual(srv.asked, [])                                                         # and the server is not even asked

    def test_a_server_that_is_down_or_not_updated_gives_no_notice_and_no_error(self):
        srv = FakeServer(); srv.add("timetable")
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("calendar"); srv.down = True
        self.assertFalse(svc.school_changes()["active"])
        srv.down = False
        self.assertEqual(svc.school_changes()["kinds"], ["calendar"])                           # nothing was lost while it was down

    def test_update_now_takes_the_timetable_and_the_calendar_and_clears_the_notice(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("timetable", "calendar", "students")
        took = []
        svc.timetable_from_school = lambda apply=False, pick="": took.append(("tt", apply)) or {"applied": True, "lessons": 3}
        svc.calendar_from_school = lambda: took.append(("cal",)) or {"terms": 3}
        out = svc.school_changes_apply(None)
        self.assertEqual(took, [("tt", True), ("cal",)])
        self.assertEqual(out["timetable"]["lessons"], 3)
        self.assertEqual(svc.school_changes()["kinds"], [])

    def test_only_what_changed_is_taken(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("students")
        took = []
        svc.timetable_from_school = lambda apply=False, pick="": took.append("tt")
        svc.calendar_from_school = lambda: took.append("cal")
        svc.school_changes_apply(None)
        self.assertEqual(took, [])                                                              # information only: nothing is pulled, the notice is cleared

    def test_a_closed_year_takes_the_new_timetable_and_holds_the_old_one_back(self):
        srv = FakeServer()
        pushed = []
        srv.insert = lambda table, row: pushed.append(row)
        srv.upsert = lambda *a, **k: pushed.append(a)
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        svc.store.save_timetable(svc.store.load_timetable().model_copy(update={"grid": {"Sunday": {"1": "g4-a"}}}))
        svc.store.save_structure(build_from_selection({"g4": ["A"]}, svc.store.load_structure()))      # a connected teacher cannot build classes by hand
        srv.add("year_end")
        held = svc.cloud_sync_classes()                                                        # last year's local copy must not go up
        self.assertTrue(held["held"])
        self.assertEqual(pushed, [])
        took = []
        svc.timetable_from_school = lambda apply=False, pick="": took.append(apply) or {"applied": True, "lessons": 2}
        svc.school_changes_apply(None)
        self.assertEqual(took, [True])                                                         # the school's timetable replaced the old one
        self.assertNotIn("held", svc.cloud_sync_classes())                                    # and now the sync goes on

    def test_a_failed_update_keeps_the_notice(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("timetable")

        def boom(apply=False, pick=""):
            raise AppError("cloud_offline", "no internet", status=503)
        svc.timetable_from_school = boom
        with self.assertRaises(AppError):
            svc.school_changes_apply(None)
        self.assertEqual(svc.school_changes()["kinds"], ["timetable"])

    def test_a_calendar_the_school_has_not_published_is_not_a_failure(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("calendar")

        def none():
            raise AppError("calendar_not_published", "not yet", status=409)
        svc.calendar_from_school = none
        svc.school_changes_apply(None)
        self.assertEqual(svc.school_changes()["kinds"], [])

    def test_two_teachers_on_one_computer_do_not_share_what_they_have_seen(self):
        srv = FakeServer()
        svc = _svc(srv, **CONNECTED); svc.school_changes_seen(len(srv.rows))     # this computer has looked before
        srv.add("timetable"); svc.school_changes_seen(1)
        cfg = svc._cloud_cfg(); cfg.update(uid="u2"); svc._cloud_save(cfg)
        self.assertEqual(svc.school_changes()["kinds"], ["timetable"])                          # u2 never looked on this computer: offered the school's data once, u1 having seen it changes nothing for u2


if __name__ == "__main__":
    unittest.main()
