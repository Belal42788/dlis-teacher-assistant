"""The Word / Excel / text files the program writes, compared with a saved copy of what they looked like (tests/golden/docs/*.txt) when this test was written.

A change in how a file comes out (a word, a bold, a size, a colour, a shaded cell, a row) fails here, whatever moved inside documents.py.
When a change is MEANT, run once with  UPDATE_GOLDEN=1  and read the difference in git before committing it.
"""
import csv
import difflib
import os
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core import documents as D

GOLDEN = Path(__file__).resolve().parent / "golden" / "docs"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _par(p, ind, out):
    f = p.paragraph_format
    out.append(f"{ind}P style={getattr(p.style, 'name', None)} align={p.alignment} indent={f.left_indent} before={f.space_before} after={f.space_after} bidi={p._p.pPr is not None and p._p.pPr.find(W + 'bidi') is not None} pictures={len(p._p.findall('.//' + W + 'drawing'))}")
    for r in p.runs:
        c = r.font.color.rgb if r.font.color is not None and r.font.color.type is not None else None
        out.append(f"{ind}  R {r.text!r} bold={r.bold} italic={r.italic} underline={r.underline} size={r.font.size} font={r.font.name} color={c}")


def _body(parent_el, parent, ind, out):
    for el in parent_el:
        if el.tag == W + "p":
            _par(Paragraph(el, parent), ind, out)
        elif el.tag == W + "tbl":
            t = Table(el, parent)
            out.append(f"{ind}TABLE style={getattr(t.style, 'name', None)} rows={len(t.rows)} borders={el.find(W + 'tblPr/' + W + 'tblBorders') is not None}")
            for i, row in enumerate(t.rows):
                for j, cell in enumerate(row.cells):
                    shade = cell._tc.find(W + "tcPr/" + W + "shd")
                    width = cell._tc.find(W + "tcPr/" + W + "tcW")
                    out.append(f"{ind}  CELL {i},{j} fill={None if shade is None else shade.get(W + 'fill')} width={None if width is None else width.get(W + 'w')}")
                    _body(cell._tc, cell, ind + "    ", out)


def dump_docx(path) -> str:
    doc = Document(str(path))
    out = []
    for s, sec in enumerate(doc.sections):
        out.append(f"SECTION {s} margins={sec.left_margin},{sec.right_margin}")
        _body(sec.header._element, sec.header, "  HEADER ", out)
    _body(doc.element.body, doc, "", out)
    out.append(f"IMAGES {sorted(len(r.target_part.blob) for r in doc.part.rels.values() if 'image' in r.reltype)}")
    return "\n".join(out) + "\n"


def dump_xlsx(path) -> str:
    from openpyxl import load_workbook
    ws = load_workbook(path).active
    out = [f"SHEET {ws.title} rtl={ws.sheet_view.rightToLeft} freeze={ws.freeze_panes} merged={sorted(map(str, ws.merged_cells.ranges))}"]
    out += [f"WIDTH {k}={v.width}" for k, v in sorted(ws.column_dimensions.items())]
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None or c.fill.fgColor.rgb not in ("00000000", None):
                out.append(f"{c.coordinate} {c.value!r} bold={c.font.b} color={c.font.color.rgb if c.font.color else None} fill={c.fill.fgColor.rgb} border={c.border.left.style}")
    return "\n".join(out) + "\n"


QUIZ_TEXT = """1. What is a computer?
a) A machine
b) A fruit
c) A planet
Answer: a
2. [tf] The sun is cold.
a) True
b) False
Answer: b
3. Match the words
cat = animal
car = vehicle
rose = flower
4. Fill the blank: The ____ is the brain of the computer.
Answer: CPU
5. Explain why we back up files.
Answer: To avoid losing them.
6. ما هي عاصمة مصر؟
أ) القاهرة
ب) الإسكندرية
Answer: A
"""


class TestGoldenFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def check(self, name: str, text: str):
        f = GOLDEN / f"{name}.txt"
        if os.environ.get("UPDATE_GOLDEN"):
            f.write_text(text, encoding="utf-8")
        self.assertTrue(f.is_file(), f"no saved copy for {name}: run with UPDATE_GOLDEN=1 once")
        want = f.read_text(encoding="utf-8")
        if text != want:
            diff = "".join(list(difflib.unified_diff(want.splitlines(1), text.splitlines(1), "saved", "now", n=1))[:60])
            self.fail(f"{name} comes out differently:\n{diff}")

    def docx(self, name, kind, filler, ctx):
        out = self.tmp / f"{name}.docx"
        filler(D.template_path(kind), out, ctx)
        self.check(name, dump_docx(out))
        return out

    def test_lesson_plan(self):
        self.docx("lesson_plan", "lesson_plan", D.fill_lesson_plan, {
            "term": 1, "week": 5, "subject": "ICT", "teacher": "Mr Bilal", "grade_label": "Grade 4 A", "date_range": "11/10 - 15/10", "length": "45 min",
            "content": {"topic": "Algorithms", "objectives": "Know what an algorithm is\nWrite one", "sunday": "Intro\nExamples", "monday": "Practice", "tuesday": "",
                        "wednesday": "Quiz", "thursday": "", "practice_pages": "p. 12-14", "activities": "Game\nPair work", "resources": "Slides",
                        "differentiation": "Extra sheet", "assessment": "Exit ticket", "reflection": "Went well\x00"},
            "day_dates": {"Sunday": "11/10", "Monday": "12/10", "Tuesday": "13/10"}, "day_notes": {"Thursday": "Holiday: Armed Forces Day"}, "teach_days": ["Sunday", "Monday", "Wednesday", "Thursday"]})

    def test_lesson_plan_with_nothing_filled(self):
        self.docx("lesson_plan_empty", "lesson_plan", D.fill_lesson_plan, {"term": 2, "week": 1})

    def test_trimester_plan_with_more_weeks_than_rows(self):
        weeks = [{"number": i, "from": f"{i}/9", "to": f"{i + 4}/9", "note": "Holiday" if i == 3 else "", "lesson": f"Unit {i}\nPart B" if i % 2 else ""} for i in range(1, 16)]
        self.docx("trimester_plan_long", "trimester_plan", D.fill_trimester_plan, {"trimester": 1, "subject": "ICT", "grade_label": "4", "academic_year": "2026-2027", "textbooks": "Our book", "weeks": weeks})

    def test_trimester_plan_with_fewer_weeks_than_rows(self):
        self.docx("trimester_plan_short", "trimester_plan", D.fill_trimester_plan, {"trimester": 2, "subject": "Math", "grade_label": "KG 1", "academic_year": "2026-2027", "weeks": [{"number": 1, "from": "1/1", "to": "5/1", "lesson": "Numbers"}]})

    def test_quiz_with_every_kind_of_question_and_the_answer_key(self):
        qs = D.parse_quiz(QUIZ_TEXT)
        self.docx("quiz_key", "quiz", D.fill_quiz, {"subject": "ICT", "grade_label": "4", "trimester": 1, "week": 3, "number": 2, "questions": qs, "with_answers": True})
        self.docx("quiz_plain_kg", "quiz", D.fill_quiz, {"subject": "ICT", "grade_label": "KG 2", "trimester": 1, "week": 3, "number": 1, "questions": qs[:2], "with_answers": False})
        self.docx("quiz_version_b", "quiz", D.fill_quiz, {"subject": "ICT", "grade_label": "4", "trimester": 1, "week": 3, "number": 2, "questions": D.shuffled_version(qs), "with_answers": True})

    def test_quiz_texts(self):
        qs = D.parse_quiz(QUIZ_TEXT)
        lines = [repr(q) for q in qs] + ["--- back to text"] + [D.question_to_text(q, i) for i, q in enumerate(qs, 1)]
        self.check("quiz_parsed", "\n".join(lines) + "\n")
        self.check("quiz_gift", D.quiz_to_gift(qs, "Unit 1 quiz"))
        self.check("quiz_forms", D.quiz_to_forms_script(qs, "Unit 1 quiz"))
        self.check("quiz_shuffled", "\n".join(repr(q) for q in D.shuffled_version(qs, seed=3)) + "\n")

    def test_grading_sheet(self):
        names = [f"Student {i}" for i in range(1, 36)]
        self.docx("grading_sheet", "grading_sheet", D.fill_grading_sheet, {"term": 1, "week": 4, "date": "20/10", "subject": "ICT", "grade_label": "4 A", "students": names,
                                                                          "full": ["behavior", "quiz", "homework"], "absent": [1, 3]})
        self.docx("grading_sheet_blank", "grading_sheet", D.fill_grading_sheet, {"term": 1, "week": 4, "students": names[:3]})

    def test_grade_tables(self):
        for name, ext in (("grade_table_xlsx", "xlsx"), ("grade_table_xlsx_arabic", "xlsx")):
            names = ["Sara Ali", "Omar Samy"] if "arabic" not in name else ["سارة علي", "عمر سامي"]
            out = self.tmp / f"{name}.{ext}"
            D.write_grade_table(out, names, subject="ICT", label="4 A", term=1, week=2, full_mark=10, absent=[1])
            self.check(name, dump_xlsx(out))
        out = self.tmp / "g.csv"
        D.write_grade_table(out, ["Sara Ali", "Omar Samy"], full_mark=5, absent=[0])
        with open(out, encoding="utf-8-sig", newline="") as f:
            self.check("grade_table_csv", "\n".join(repr(r) for r in csv.reader(f)) + "\n")

    def test_revision_sheet(self):
        ctx = {"grade_label": "4", "trimester": 1, "week": 3, "title": "Unit 2", "words": [("CPU", "the brain"), ("RAM", "memory"), ("Disk", "storage")],
               "points": ["Save often", "Use a strong password"], "questions": [("What is a CPU?", "Processor"), ("Name an input device", "")], "with_answers": True}
        self.docx("revision", "revision", D.fill_revision, ctx)
        self.docx("revision_whole_kg", "revision", D.fill_revision, {**ctx, "grade_label": "KG 1", "week": 0, "with_answers": False, "points": [], "words": []})
        self.check("revision_parsed", repr([D.parse_revision_text(t, k) for t, k in (("1. CPU: brain\n- RAM = memory\nplain", "words"), ("* a\n2) b", "points"), ("Q1? | A1\nQ2?", "questions"))]) + "\n")

    def test_cover_sheet_for_a_substitute(self):
        lessons = [{"period": 2, "start": "09:00", "end": "09:45", "room": "Grade 4 A", "students": 24, "topic": "Algorithms", "objectives": "Know it", "activities": "Game",
                    "slides": 12, "last_topic": "Loops", "last_slide": 5, "last_total": 12, "remember": "Ahmed needs a front seat"},
                   {"period": 5, "start": "", "end": "", "room": "Grade 5 B", "students": 20, "topic": ""}]
        self.docx("cover_sheet", "revision", D.fill_cover, {"date": "Sunday 25 October", "teacher": "Mr Bilal", "subject": "ICT", "lessons": lessons})

    def test_revision_pack_cover_and_the_two_joined(self):
        cover = self.docx("revision_cover", "revision_cover", D.fill_revision_cover, {"academic_year": "2026-2027", "grade_label": "4", "subject": "ICT", "teacher": "Mr Bilal", "department": "",
                                                                                      "trimester": 2, "rows": [("Unit 1", "Lesson 1", "1-5"), ("Unit 2", "Lesson 2", "6-9")]})
        self.docx("revision_cover_many_rows", "revision_cover", D.fill_revision_cover, {"trimester": 1, "rows": [("U", f"L{i}", "1") for i in range(9)]})
        body = self.tmp / "body.docx"
        D.fill_revision(D.template_path("revision"), body, {"grade_label": "4", "trimester": 2, "week": 0, "title": "All", "points": ["One"]})
        joined = self.tmp / "joined.docx"
        D.put_cover_first(cover, body, joined)
        self.check("revision_joined", dump_docx(joined))

    def test_plain_document(self):
        out = self.tmp / "plain.docx"
        text = "TITLE LINE:\n- first point\n• second point\nplain line\n\nName | Mark\n--- | ---\nSara | 10\nOmar | 9\nمرحبا بكم في المدرسة\nSummary:\nbye\x00"
        D.write_plain_doc(out, "Notes for week 3", text, {"school": "DLIS", "subject": "ICT", "teacher": "Mr Bilal", "logo": str(D.paths.resources_dir() / "logo.png")})
        self.check("plain_doc", dump_docx(out))


if __name__ == "__main__":
    unittest.main()
