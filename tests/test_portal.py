"""The family portal in a real browser against a fake school server (scripts/portal_check.py): a parent, a student, a phone, and a teacher turned away."""
import subprocess
import sys
import unittest
from pathlib import Path

import helpers  # noqa: F401  (the tests never reach the real internet)

ROOT = Path(__file__).resolve().parents[1]
try:
    import playwright  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


def run_check(case, script, ok_word):
    """Runs one of the browser check scripts. A machine without Playwright's browser skips it (that is not a defect of the program); any other failure is a real failure."""
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], cwd=ROOT, capture_output=True, text=True, timeout=280)
    if out.returncode != 0 and "Executable doesn't exist" in out.stderr:
        case.skipTest("Playwright's browser is not installed here (run: playwright install chromium)")
    case.assertEqual(out.returncode, 0, out.stdout[-1500:] + out.stderr[-2500:])
    case.assertIn(ok_word, out.stdout)


class TestPortal(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_portal_in_a_browser(self):
        run_check(self, "portal_check.py", "portal ok")

    def test_portal_files_are_all_there(self):
        for rel in ("index.html", "portal.css", "config.js", "js/main.js", "js/core.js", "js/data.js", "js/study.js", "js/talk.js", "js/i18n.js", "js/calendar.js", "js/fresh.js", "js/landing.js", "js/apply.js", "landing.css", "assets/logo.png", "assets/hero.jpg", "calendar.json",
                    "img/logo-mark.png", "img/logo.png", "fonts/Cairo-Regular.ttf", "fonts/Cairo-Bold.ttf"):
            self.assertTrue((ROOT / "portal" / rel).is_file(), rel)

    def test_every_portal_text_exists_in_both_languages(self):
        import re
        js = "".join((ROOT / "portal/js" / f).read_text(encoding="utf-8") for f in ("main.js", "study.js", "talk.js", "calendar.js", "landing.js", "apply.js"))
        text = (ROOT / "portal/js/i18n.js").read_text(encoding="utf-8")
        ar, en = text.split("const en = {")
        keys = lambda block: set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*):", block))
        used = set(re.findall(r"\bt\(\"([A-Za-z_][A-Za-z0-9_]*)\"\)", js))
        self.assertFalse(used - keys(ar), f"missing in Arabic: {used - keys(ar)}")
        self.assertFalse(used - keys(en), f"missing in English: {used - keys(en)}")
        self.assertFalse(keys(ar) ^ keys(en), f"Arabic and English differ: {keys(ar) ^ keys(en)}")

    def test_the_portal_calendar_matches_the_school_calendar(self):
        out = subprocess.run([sys.executable, str(ROOT / "scripts/make_portal_calendar.py"), "--check"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_the_portal_calendar_knows_which_grades_an_event_is_for(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from make_portal_calendar import build, grades_of
        self.assertEqual(grades_of("Book Week Middle School (G6 – G8)"), ["g6", "g7", "g8"])
        self.assertEqual(grades_of("Character Day Event (KG1 – G5)")[:2], ["kg1", "kg2"])
        self.assertIsNone(grades_of("Sports Day For All School"))
        cal = build()
        self.assertFalse([e for e in cal["events"] if "staff" in e["en"].lower()], "staff-only days must not reach the parents")
        self.assertTrue(all(h["ar"] for h in cal["holidays"]))

class TestClassTimetablePage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_class_timetables_in_a_browser(self):
        run_check(self, "class_timetable_check.py", "class timetable ok")



class TestCoverPage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_cover_page_in_a_browser(self):
        run_check(self, "cover_check.py", "cover ok")


if __name__ == "__main__":
    unittest.main()


class TestMessagesPage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_messages_page_in_a_browser(self):
        run_check(self, "messages_check.py", "messages ok")


class TestKeyboardAndContrast(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_keyboard_skip_link_focus_and_grid_arrows_in_a_browser(self):
        run_check(self, "keyboard_check.py", "keyboard ok")

    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_text_contrast_and_button_size_in_a_browser(self):
        run_check(self, "contrast_check.py", "contrast ok")


class TestGradesPage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_grades_sheet_and_class_list_in_a_browser(self):
        run_check(self, "grades_check.py", "grades ok")

    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_grades_grid_keys_absent_marks_and_side_panel_in_a_browser(self):
        run_check(self, "grades_design_check.py", "grades design ok")


class TestYearEndPage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_year_end_in_a_browser(self):
        run_check(self, "yearend_check.py", "yearend ok")


class TestSchoolImportPage(unittest.TestCase):
    @unittest.skipUnless(HAVE, "playwright is not installed")
    def test_school_import_in_a_browser(self):
        run_check(self, "school_import_check.py", "school import ok")
