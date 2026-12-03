"""Batch H: the sheets with codes and passwords stay private, a data folder never borrows another folder's sign-in,
Egypt's summer clock is the teacher's choice, and the greeting uses the title the teacher picked."""
import tempfile
import unittest

import helpers
from app.server.library_service import _private


class TestPrivateSheets(unittest.TestCase):
    def test_codes_and_passwords_sheets_cannot_be_shared(self):
        for name in ("Parent_Codes.docx", "Teacher_Accounts_20261201_1030.docx", "T1-W08_grading_sheet.docx"):
            self.assertTrue(_private(name), name)
        self.assertFalse(_private("T1-W08_revision.pdf"))


class TestSessionFollowsItsFolder(helpers.AiCase):
    def test_a_new_data_folder_does_not_keep_the_old_sign_in(self):
        self.svc._cloud_save({"url": "https://x.supabase.co", "key": "sb_publishable_abcdefghijklmnop", "email": "a@x.com", "refresh": "REFRESH-A"})
        first = self.svc._cloud_client()
        self.assertEqual(first.refresh, "REFRESH-A")
        other = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, other, True)
        self.svc.set_data_folder(other)
        self.svc._cloud_save({"url": "https://x.supabase.co", "key": "sb_publishable_abcdefghijklmnop", "email": "", "refresh": ""})
        second = self.svc._cloud_client()
        self.assertIsNot(second, first)
        self.assertEqual(second.refresh, "")


class TestSummerTime(helpers.AiCase):
    def stamp(self, mode, day):
        self.svc.put_settings({"summer_time": mode})
        return self.svc._stamp(day)

    def test_the_teacher_chooses(self):
        self.assertTrue(self.stamp("off", "2026-07-15").endswith("+02:00"))
        self.assertTrue(self.stamp("on", "2026-12-15").endswith("+03:00"))
        self.assertTrue(self.stamp("auto", "2026-12-15").endswith("+02:00"))
        self.assertTrue(self.stamp("auto", "2026-07-15").endswith(("+03:00", "+02:00")))     # follows the time-zone rules (or the winter offset when this computer has no zone data)

    def test_default_is_automatic_and_junk_is_ignored(self):
        self.assertEqual(self.svc.get_settings()["summer_time"], "auto")
        self.svc.put_settings({"summer_time": "nonsense"})
        self.assertEqual(self.svc.get_settings()["summer_time"], "auto")


class TestTitle(helpers.AiCase):
    def test_only_mr_or_ms_is_kept(self):
        self.assertEqual(self.svc.get_settings()["title"], "")
        self.assertEqual(self.svc.put_settings({"title": "ms"})["title"], "ms")
        self.assertEqual(self.svc.put_settings({"title": "dr"})["title"], "")


if __name__ == "__main__":
    unittest.main()
