"""«Change school» really changes it (M2), a sign-in that hears nothing says so (M3), an interrupted setup asks the school question again (M1)."""
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from helpers import AiCase
from app.core.cloud import Cloud
from app.core.errors import AppError


class TestChangeSchool(AiCase):
    def setUp(self):
        super().setUp()
        self.school = tempfile.mkdtemp()
        (Path(self.school) / "school_server.json").write_text(json.dumps({"url": "https://shipped.supabase.co", "key": "shipped-key", "school": "DLIS"}), encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"DLIS_SCHOOL_DATA": self.school})
        patch.start(); self.addCleanup(patch.stop)

    def test_the_address_shipped_with_the_app_is_used_until_the_teacher_leaves_the_school(self):
        c = self.svc.get_cloud()
        self.assertEqual((c["configured"], c["school"]), (True, "DLIS"))              # a teacher types nothing

    def test_after_change_school_the_shipped_address_is_not_supplied_again(self):
        self.svc.cloud_forget_school()
        c = self.svc.get_cloud()
        self.assertEqual((c["configured"], c["school"], c["mode"]), (False, "", ""))   # the join form shows: a code is asked for
        self.assertFalse(self.svc._cloud_cfg()["url"])

    def test_it_stays_changed_after_a_restart(self):
        self.svc.cloud_forget_school()
        fresh = type(self.svc)()
        fresh.store = self.svc.store
        self.assertFalse(fresh.get_cloud()["configured"])

    def test_joining_a_school_with_its_code_works_again_afterwards(self):
        self.svc.cloud_forget_school()
        import base64      # the code is made by an administration; here one is built by hand
        raw = json.dumps({"n": "Other", "u": "https://other.supabase.co", "k": "k2"}).encode()
        self.svc.cloud_join({"code": "DLIS-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")})
        c = self.svc.get_cloud()
        self.assertEqual((c["configured"], c["school"]), (True, "Other"))
        self.assertFalse(self.svc._cloud_cfg()["detached"])


class TestSlowServer(unittest.TestCase):
    def test_a_server_that_does_not_answer_in_time_is_told_apart_from_no_internet(self):
        c = Cloud("https://x.supabase.co", "k")
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")), self.assertRaises(AppError) as cm:
            c._call("GET", "/rest/v1/x")
        self.assertEqual((cm.exception.code, cm.exception.details.get("timeout")), ("cloud_offline", 12))
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError(TimeoutError("timed out"))), self.assertRaises(AppError) as cm:
            c._call("GET", "/rest/v1/x")
        self.assertEqual(cm.exception.details.get("timeout"), 12)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError(OSError("no route"))), self.assertRaises(AppError) as cm:
            c._call("GET", "/rest/v1/x")
        self.assertIsNone(cm.exception.details.get("timeout"))                         # a real «cannot reach» stays as it was


if __name__ == "__main__":
    unittest.main()
