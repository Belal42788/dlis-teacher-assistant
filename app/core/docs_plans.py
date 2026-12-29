"""The plan documents: lesson plan, trimester plan and the weekly grading sheet (Word), and the class grade table (Excel / CSV)."""
from __future__ import annotations

import copy
import re
from pathlib import Path

from docx import Document
from docx.shared import Pt

from .docx_helpers import _cell, _clean, _scrub, _template_font, add_after_label, add_block, fill_cell, save_to, set_par

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]


def fill_lesson_plan(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: term, week, subject, teacher, grade_label, date_range, length, content{...}, day_dates{Sunday:'06/09'},
    day_notes{Sunday:'Holiday: ...'}, teach_days[...] (days this grade has a lesson; the others say 'No session')."""
    ctx = _scrub(ctx)
    doc = Document(str(template))
    raw = ctx.get("content")
    c = {k: _clean(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    for r in doc.paragraphs[0].runs:
        if "Lesson Plan" in r.text:
            r.text = re.sub(r"\(Term.*?\)", f"(Term {ctx.get('term', '')} Week {ctx.get('week', '')})", r.text)

    t0 = doc.tables[0]
    add_after_label(_cell(t0, 1, 0).paragraphs[0], _clean(ctx.get("subject")))
    add_after_label(_cell(t0, 1, 1).paragraphs[0], _clean(ctx.get("teacher")))
    add_after_label(_cell(t0, 2, 0).paragraphs[0], _clean(ctx.get("grade_label")))
    add_after_label(_cell(t0, 2, 1).paragraphs[0], _clean(ctx.get("date_range")))
    add_after_label(_cell(t0, 3, 0).paragraphs[0], _clean(c.get("topic")))
    add_after_label(_cell(t0, 3, 1).paragraphs[0], _clean(ctx.get("length")))

    fill_cell(_cell(doc.tables[1], 1, 0), c.get("objectives", ""))

    # table 2: row 1..5 = Sunday..Thursday (one cell each), row 6 = practice book pages
    structure = doc.tables[2]
    dates = ctx.get("day_dates") or {}
    notes = ctx.get("day_notes") or {}
    teach = ctx.get("teach_days")
    for i, day in enumerate(DAYS):
        cell = _cell(structure, 1 + i, 0)
        if dates.get(day):
            label_text = cell.paragraphs[0].text
            r = cell.paragraphs[0].add_run(f"{'' if label_text.endswith(' ') else ' '}({dates[day]})")
            r.bold = False
            r.font.name = "Segoe UI"
            r.font.size = Pt(8.5)
            r.underline = False
        text = _clean(c.get(day.lower()))
        if not text:
            if notes.get(day):
                text = f"{notes[day]}"
            elif teach is not None and day not in teach:
                text = "No session"
        add_block(cell, text)
    pages = _clean(c.get("practice_pages"))
    if pages:
        add_after_label(_cell(structure, 6, 0).paragraphs[0], pages)

    fill_cell(_cell(doc.tables[3], 1, 0), c.get("activities", ""))
    fill_cell(_cell(doc.tables[4], 1, 0), c.get("resources", ""))
    fill_cell(_cell(doc.tables[5], 1, 0), c.get("differentiation", ""))
    fill_cell(_cell(doc.tables[6], 1, 0), c.get("assessment", ""))
    fill_cell(_cell(doc.tables[7], 1, 0), c.get("reflection", ""))
    for t_i in (1, 3, 4, 5, 6, 7):
        _template_font(_cell(doc.tables[t_i], 1, 0))
    return save_to(doc, out)


def fill_trimester_plan(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: trimester(number), subject, grade_label, academic_year, textbooks, weeks=[{number,from,to,note,lesson}]"""
    ctx = _scrub(ctx)
    doc = Document(str(template))
    for p in doc.paragraphs:
        t = p.text.strip()
        if t.startswith("Trimester"):
            set_par(p, f"Trimester {ctx.get('trimester', '')} Plan")
        elif t.startswith("Department"):
            set_par(p, f"Department: {_clean(ctx.get('subject'))}")
        elif t.startswith("Grade"):
            set_par(p, f"Grade ( {_clean(ctx.get('grade_label'))} )")
        elif t.startswith("Academic Year"):
            set_par(p, f"Academic Year: {_clean(ctx.get('academic_year'))}")
        elif set(t) == {"_"} and ctx.get("textbooks"):
            set_par(p, ctx["textbooks"])
    table = doc.tables[0]
    weeks = ctx.get("weeks") or []
    body_rows = table.rows[1:]
    while len(body_rows) < len(weeks):  # more weeks than the template has rows: copy the last row
        table._tbl.append(copy.deepcopy(body_rows[-1]._tr))
        body_rows = table.rows[1:]
    for i, row in enumerate(body_rows):
        if i >= len(weeks):
            table._tbl.remove(row._tr)
            continue
        w = weeks[i]
        left = row.cells[0].paragraphs
        set_par(left[0], f"Week {w['number']}")
        if len(left) > 1:
            set_par(left[1], f"From {w['from']} to {w['to']}")
        lesson = "\n".join(x for x in (_clean(w.get("lesson")), f"[{w['note']}]" if w.get("note") else "") if x)
        fill_cell(row.cells[1], lesson)
    return save_to(doc, out)


# The school's sheet: five daily boxes for each part. The full mark of a part is shared equally between its five boxes.
GRADE_PARTS = {"behavior": (2, 2), "attendance": (7, 2), "classwork": (12, 3), "homework": (17, 3), "quiz": (22, 20)}   # part -> (first column, mark per box)
GRADE_TOTALS = {"behavior": 10, "attendance": 10, "classwork": 15, "homework": 15, "quiz": 20}


def fill_grading_sheet(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: term, week, date, subject, grade_label, students(list of names),
    optional full(list of parts to fill with the full mark: behavior, attendance, classwork, homework, quiz) and absent(list of student indexes left empty)"""
    ctx = _scrub(ctx)
    doc = Document(str(template))
    for cell in doc.tables[0].rows[0].cells:
        if "Term" in cell.text and "Week" in cell.text:
            text = (cell.text.replace("Term ____", f"Term {ctx.get('term', '')}")
                    .replace("Week _____", f"Week {ctx.get('week', '')}")
                    .replace("Date ________", f"Date {ctx.get('date', '')}")
                    .replace("Subject ______________", f"Subject {_clean(ctx.get('subject'))}")
                    .replace("Grade level ____", f"Grade level {_clean(ctx.get('grade_label'))}"))
            set_par(cell.paragraphs[0], text)
            break
    table = doc.tables[1]
    students = ctx.get("students") or []
    while len(table.rows) - 1 < len(students):
        table._tbl.append(copy.deepcopy(table.rows[-1]._tr))
    for i, row in enumerate(table.rows[1:]):
        if i >= len(students):
            break
        set_par(row.cells[0].paragraphs[0], str(i + 1))
        set_par(row.cells[1].paragraphs[0], students[i])
        if i in set(ctx.get("absent") or []):
            continue                                             # the absent student's marks stay empty for the teacher
        for part in ctx.get("full") or []:
            first, each = GRADE_PARTS[part]
            boxes = 1 if part == "quiz" else 5
            for c in range(first, first + boxes):
                set_par(row.cells[c].paragraphs[0], str(each))
    return save_to(doc, out)


def write_grade_table(out: Path, names: list, subject: str = "", label: str = "", term: int = 0, week: int = 0, full_mark=None, absent=()) -> Path:
    """A plain on-screen table (Excel or CSV) with the class list and an empty grade column, to copy into the LMS."""
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = [[i + 1, _scrub({"n": n})["n"], ("" if (full_mark is None or i in set(absent)) else full_mark)] for i, n in enumerate(names)]
    if out.suffix.lower() == ".csv":
        import csv
        with open(out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(["#", "Student", "Grade"]); w.writerows(rows)
        return out
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    wb = Workbook(); ws = wb.active; ws.title = "Grades"
    ws.sheet_view.rightToLeft = any("\u0600" <= c <= "\u06FF" for n in names for c in n)
    ws.append([f"{_clean(subject)} - {_clean(label)} - Term {term} Week {week}"]); ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A1:C1"); ws.append(["#", "Student", "Grade"])
    line = Side(style="thin", color="B8C4CE")
    for c in ws[2]:
        c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="2F82A8"); c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for c in row:
            c.border = Border(left=line, right=line, top=line, bottom=line)
    ws.column_dimensions["A"].width = 6; ws.column_dimensions["B"].width = 38; ws.column_dimensions["C"].width = 12
    ws.freeze_panes = "A3"; wb.save(out)
    return out
