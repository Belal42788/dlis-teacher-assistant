"""The columns of the week follow-up: the administration's for a connected teacher (he cannot change them), his own when he works alone, and what the administration sees."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service
from app.server.weekly_service import clean_columns

CONNECTED = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="u1")
ADMIN = dict(url="https://x.supabase.co", key="k", mode="online", role="admin", uid="a1")


class Server:
    def __init__(self, cols=None):
        self.cols = cols if cols is not None else [{"key": "attendance", "label_ar": "حضور", "label_en": "Attendance", "position": 0},
                                                   {"key": "c1", "label_ar": "ورقة", "label_en": "Paper", "position": 1}]
        self.status, self.down, self.deleted = [], False, []

    def select(self, table, query=""):
        if self.down:
            raise AppError("cloud_offline", "down", status=503)
        return {"followup_columns": self.cols, "teacher_status": self.status}.get(table, [])

    def upsert(self, table, rows, on_conflict=""):
        if table == "followup_columns":
            self.cols = [dict(r) for r in rows]
        else:
            self.status.append(rows[0])
        return rows

    def delete(self, table, query):
        self.deleted.append(query)


def _svc(role_cfg=None, srv=None):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": "ICT"})
    svc.build_structure({"g4": ["A"]})
    if role_cfg:
        cfg = svc._cloud_cfg(); cfg.update(role_cfg); svc._cloud_save(cfg)
    svc._cloud_client = lambda: srv
    return svc


class TestColumns(unittest.TestCase):
    def test_a_connected_teacher_gets_the_administrations_columns_and_cannot_change_them(self):
        svc = _svc(CONNECTED, Server())
        w = svc.get_weekly(0, 1)
        self.assertEqual(([c["key"] for c in w["columns"]], w["source"], w["locked"], w["total"]), (["attendance", "c1"], "school", True, 2))
        svc.set_weekly({"trimester": 0, "week": 1, "grade_id": "g4", "task": "c1", "state": "done"})
        self.assertEqual(svc.get_weekly(0, 1)["done"], 1)
        with self.assertRaises(AppError) as e:
            svc.set_weekly_columns({"columns": [{"ar": "x", "en": "x"}]})
        self.assertEqual(e.exception.code, "school_managed")
        with self.assertRaises(AppError):                                       # a column the administration does not have cannot be marked
            svc.set_weekly({"trimester": 0, "week": 1, "grade_id": "g4", "task": "quiz_sent", "state": "done"})

    def test_a_tick_on_the_sheet_does_not_wait_for_the_school_server(self):
        """Every tick used to ask the school server for the columns twice (once to check the column, once to draw the answer): the sheet felt slow on a normal connection."""
        srv = Server(); asked = []
        real = srv.select
        srv.select = lambda table, query="": (asked.append(table), real(table, query))[1]
        svc = _svc(CONNECTED, srv)
        svc.get_weekly(0, 1)                                                      # opening the page reads the columns once
        asked.clear()
        for state in ("done", "no", "wait"):
            self.assertEqual(svc.set_weekly({"trimester": 0, "week": 1, "grade_id": "g4", "task": "c1", "state": state})["rows"][0]["states"]["c1"], state)
        self.assertEqual(asked, [])                                               # three ticks, no question to the server
        srv.cols = srv.cols[:1]                                                   # the administration removed a column: the next time the page is opened it is read again
        self.assertEqual(svc.get_weekly(0, 1)["tasks"], ["attendance"])

    def test_when_the_server_cannot_be_reached_the_last_copy_is_used(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        svc.get_weekly(0, 1)
        srv.down = True
        w = svc.get_weekly(0, 1)
        self.assertEqual(([c["key"] for c in w["columns"]], w["stale"], w["locked"]), (["attendance", "c1"], True, True))
        fresh = _svc(CONNECTED, srv)                                             # never seen the administration's: the standard ones, read-only
        w = fresh.get_weekly(0, 1)
        self.assertEqual((w["source"], w["stale"], len(w["columns"])), ("default", True, 8))

    def test_a_teacher_alone_chooses_his_own_columns(self):
        svc = _svc()
        w = svc.set_weekly_columns({"columns": [{"ar": "ورقة", "en": "Sheet"}, {"key": "x1", "ar": "", "en": "Quiz"}, {"ar": "", "en": ""}], "trimester": 0, "week": 1})
        self.assertEqual([c["ar"] for c in w["columns"]], ["ورقة", "Quiz"])
        self.assertEqual(w["columns"][1]["key"], "x1")
        self.assertEqual(w["total"], 2)
        self.assertEqual(svc.get_weekly(0, 1)["columns"], w["columns"])           # kept
        self.assertEqual(len(svc.set_weekly_columns({"reset": True, "trimester": 0, "week": 1})["columns"]), 8)

    def test_columns_are_cleaned(self):
        out = clean_columns([{"key": "A b!", "ar": "  one  ", "en": ""}, {"key": "ab", "ar": "two"}, {"key": "ab", "ar": "dup"}])
        self.assertEqual([c["ar"] for c in out], ["one", "two", "dup"])
        self.assertEqual(len({c["key"] for c in out}), 3)                           # repeated keys are made new
        self.assertEqual(out[0]["en"], "one")
        for bad in ([], [{"ar": ""}], "x"):
            with self.assertRaises(AppError):
                clean_columns(bad)
        with self.assertRaises(AppError):
            clean_columns([{"ar": str(i)} for i in range(21)])

    def test_the_administration_sets_the_columns_for_everyone(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        out = svc.followup_columns_save({"columns": [{"key": "attendance", "ar": "حضور", "en": "Attendance"}, {"ar": "جديد", "en": "New"}]})
        self.assertEqual(len(out["columns"]), 2)
        self.assertEqual([c["position"] for c in srv.cols], [0, 1])
        self.assertTrue(srv.deleted[0].startswith("key=not.in.(attendance,"))
        self.assertEqual(len(svc.followup_columns_save({"reset": True})["columns"]), 8)
        with self.assertRaises(AppError):
            svc.followup_columns_save({"columns": []})

    def test_a_teacher_cannot_set_the_schools_columns(self):
        svc = _svc(CONNECTED, Server())
        for call in (lambda: svc.followup_columns_save({"columns": [{"ar": "x"}]}), svc.followup_columns_get):
            with self.assertRaises(AppError) as e:
                call()
            self.assertEqual(e.exception.code, "cloud_admin_only")

    def test_what_the_teacher_sends_follows_the_columns_and_the_administration_sees_them(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        svc.coverage = lambda: {"state": "in_term", "trimester": 0, "week": 1, "rows": []}
        svc.push_status()
        row = srv.status[0]
        self.assertEqual(set(row["items"][0]["states"]), {"attendance", "c1"})
        self.assertEqual(row["total"], 2)
        admin = _svc(ADMIN, srv)
        admin._calendar_service = lambda: type("C", (), {"position": lambda self, d: {"state": "none"}})()
        seen = admin.staff_status()
        self.assertEqual([c["key"] for c in seen["columns"]], ["attendance", "c1"])
        self.assertEqual(len(seen["rows"]), 1)


if __name__ == "__main__":
    unittest.main()
