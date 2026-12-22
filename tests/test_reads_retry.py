"""A read that dropped is asked again (M21); week-plan lists sent in the wrong shape are refused (M17)."""
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.cloud import Cloud
from app.core.errors import AppError
from app.core.store import DataStore


def cloud():
    c = Cloud("https://x.supabase.co", "sb_publishable_abcdefghijklmnop", refresh_token="R")
    c.retry_wait = 0
    c.access, c.access_until = "AT", 9e12
    return c


class TestReadRetry(unittest.TestCase):
    def test_a_read_cut_off_twice_works_the_third_time(self):
        c = cloud()
        c._call = mock.Mock(side_effect=[AppError("cloud_offline", "cut", status=502), AppError("cloud_offline", "cut", status=502), [{"code": "A"}]])
        self.assertEqual(c.select("students", "select=code"), [{"code": "A"}])
        self.assertEqual(c._call.call_count, 3)

    def test_three_cuts_say_so(self):
        c = cloud()
        c._call = mock.Mock(side_effect=AppError("cloud_offline", "cut", status=502))
        with self.assertRaises(AppError):
            c.select("students", "select=code")
        self.assertEqual(c._call.call_count, 3)

    def test_a_timeout_is_asked_only_once_more(self):
        c = cloud()
        c._call = mock.Mock(side_effect=AppError("cloud_offline", "slow", status=502, timeout=12))
        with self.assertRaises(AppError):
            c.select("students", "select=code")
        self.assertEqual(c._call.call_count, 2)

    def test_a_refusal_is_never_asked_again(self):
        c = cloud()
        c._call = mock.Mock(side_effect=AppError("cloud_error", "no", status=502, http=403))
        with self.assertRaises(AppError):
            c.select("students", "select=code")
        self.assertEqual(c._call.call_count, 1)

    def test_a_long_read_retries_each_page_on_its_own(self):
        c = cloud(); pages = []
        def call(method, path, body=None, **kw):
            pages.append(path)
            if len(pages) == 2:
                raise AppError("cloud_offline", "cut", status=502)
            return [{"code": str(i)} for i in range(1000 if "offset=0" in path else 5)]
        c._call = call
        rows = c.select("students", "select=code&limit=2000")
        self.assertEqual(len(rows), 1005)
        self.assertEqual(len(pages), 3)

    def test_a_write_is_never_repeated(self):
        c = cloud()
        c._call = mock.Mock(side_effect=AppError("cloud_offline", "cut", status=502))
        with self.assertRaises(AppError):
            c.upsert("grades", [{"a": 1}])
        self.assertEqual(c._call.call_count, 1)


class TestWeekPlanShape(unittest.TestCase):
    def test_objects_in_the_lists_are_refused_not_turned_into_text(self):
        from app.server.service import Service
        with tempfile.TemporaryDirectory() as d:
            svc = Service(); svc.store = DataStore(d)
            svc.build_structure({"kg1": ["A"]})
            base = {"room_id": "kg1-a", "trimester": 0, "week": 8}
            for name, bad in (("quiz_alerts", [{"title": "Quiz", "date": "2026-12-30"}]), ("homework", [{"x": 1}]), ("material", [["a", "b"]]), ("quiz_alerts", 5)):
                with self.assertRaises(AppError) as cm:
                    svc.save_parent_week({**base, name: bad})
                self.assertEqual(cm.exception.code, "bad_week_plan")
            ok = svc.save_parent_week({**base, "quiz_alerts": ["Unit test | 2026-12-30", "Spelling"]})
            self.assertEqual([a["date"] for a in ok["quiz_alerts"]], ["2026-12-30", ""])
