"""The sheets with codes and passwords stay private, and a data folder never borrows another folder's sign-in."""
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
