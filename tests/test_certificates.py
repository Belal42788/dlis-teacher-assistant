"""Certificates and thank-you cards (Word files): every name once, in the right language, one page per student, cards four to a page."""
import tempfile
import unittest
import zipfile
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from docx import Document

from app.core import certificates as C
from app.core.errors import AppError


def _text(path: Path) -> str:
    d = Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for cell in row.cells:
                parts += [p.text for p in cell.paragraphs]
    return "\n".join(parts)


class TestCertificates(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def make(self, names, **kw):
        return C.write_certificates(self.dir / "c.docx", names, **kw)

    def test_one_page_per_student_with_the_wording_of_the_occasion(self):
        out = self.make(["Sara Ali", "Omar Hassan"], subject="ICT", school="DLIS", teacher="Mr T", when="28 Oct 2026")
        txt = _text(out)
        self.assertIn("Certificate of Excellence", txt)
        self.assertIn("outstanding achievement in ICT", txt)
        self.assertEqual((txt.count("Sara Ali"), txt.count("Omar Hassan")), (1, 1))
        self.assertTrue(all(x in txt for x in ("DLIS", "Mr T", "28 Oct 2026")))
        pages = [p for p in Document(str(out)).paragraphs if p.paragraph_format.page_break_before]
        self.assertEqual(len(pages), 1)                                                     # the second student starts a new page, the first does not

    def test_arabic_wording_has_no_he_or_she(self):
        txt = _text(self.make(["سارة"], lang="ar", subject="الحاسب"))
        self.assertIn("شهادة تفوّق", txt)
        self.assertIn("الحاسب", txt)
        self.assertIn("سارة", txt)

    def test_your_own_title_and_text_replace_the_wording(self):
        txt = _text(self.make(["Sara"], occasion="custom", title="Chess Champion", text="for winning the school chess cup"))
        self.assertIn("Chess Champion", txt)
        self.assertIn("for winning the school chess cup", txt)
        self.assertEqual(C.wording("custom", "en", "")[0], "")
        self.assertEqual(C.wording("nonsense", "xx", "Art")[0], "")                         # an unknown occasion is a custom one, an unknown language is English

    def test_cards_are_four_to_a_page_and_name_each_student(self):
        out = self.make([f"Student {i}" for i in range(5)], kind="card", occasion="thanks")
        d = Document(str(out))
        self.assertEqual(len(d.tables), 2)                                                  # 5 cards: a page of 4 and a page with 1
        txt = _text(out)
        self.assertTrue(all(f"Student {i}" in txt for i in range(5)))
        self.assertIn("Thank You", txt)

    def test_names_lose_the_spaces_around_them_and_empty_ones_are_ignored(self):
        txt = _text(self.make(["  Sara Ali ", "", "   "]))
        self.assertEqual(txt.count("Sara Ali"), 1)
        self.assertEqual(len([p for p in Document(str(self.dir / "c.docx")).paragraphs if p.paragraph_format.page_break_before]), 0)       # only one student: one page
        for none in ([], ["", " "]):
            with self.assertRaises(AppError) as e:
                self.make(none)
            self.assertEqual(e.exception.code, "no_names")

    def test_the_apps_font_is_packed_inside_the_file(self):
        out = self.make(["Sara"])
        with zipfile.ZipFile(out) as z:
            self.assertTrue(any("font" in n.lower() for n in z.namelist()))
        self.assertEqual(Document(str(out)).sections[0].orientation, 1)                    # landscape


if __name__ == "__main__":
    unittest.main()
