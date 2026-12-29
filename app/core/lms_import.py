"""Reading an LMS grade file (rows of cells): which column holds the names, which the grades, what the maximum is, and which student each row is.
Pure rules on lists of text, so every odd file can be tried by a test; grades_service.grades_import only reads the file and writes the marks."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import gradeparts as GP
from .errors import AppError
from .people import num, pick_person


def detect_columns(rows: list[list[str]]) -> tuple[int, int]:
    """(name column, grade column) of a table whose first row is the heading. The heading words decide; when they say nothing, the columns that look like grades (numbers) and like names (text) do."""
    head, body = rows[0], rows[1:]
    name_c = next((i for i, c in enumerate(head) if re.search(r"name|student|اسم|الطالب|طالب", c, re.I)), None)
    grade_c = next((i for i, c in enumerate(head) if re.search(r"grade|score|mark|total|point|درج|المجموع|النتيجة", c, re.I)), None)
    if grade_c is None:
        width = max(len(r) for r in body)
        grade_c = next((i for i in range(width - 1, -1, -1) if sum(num(r[i]) is not None for r in body if i < len(r)) >= max(1, len(body) // 2)), None)
    if name_c is None:
        width = max(len(r) for r in body)
        name_c = next((i for i in range(width) if i != grade_c and sum(bool(r[i].strip()) and num(r[i]) is None for r in body if i < len(r)) >= max(1, len(body) // 2)), None)
    if name_c is None or grade_c is None:
        raise AppError("columns_not_found", "Could not find a student-name column and a grade column.", status=400)
    return name_c, grade_c


def detect_max(heading: str, given) -> int | float:
    """The grade's maximum: the one the teacher typed, else the number in the grade column's heading ("Total (20)", "Score/10"), else 0 (not known)."""
    if given and given > GP.MAX_MARK:
        raise AppError("grade_out_of_range", f"The maximum must be at most {GP.MAX_MARK}.", status=400)
    if given:
        return given
    m = re.search(r"[(/]\s*(\d+(?:\.\d+)?)\s*\)?\s*$", heading) or re.search(r"(\d+(?:\.\d+)?)", heading)
    mx = num(m.group(1)) if m else 0
    return 0 if mx and mx > GP.MAX_MARK else mx           # a number in the heading that cannot be a maximum (a year, a code): not taken as one


@dataclass
class Scores:
    marks: dict[int, float] = field(default_factory=dict)       # index of the student in the class list -> grade
    unmatched: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)


def match_scores(body: list[list[str]], name_c: int, grade_c: int, mx, names: list[str], english: list[str]) -> Scores:
    """Each row to a student of the class by name (Arabic or English). A row with a grade outside 0..max is reported as invalid and never taken; two students that fit are never guessed."""
    out = Scores()
    candidates = [(k, n) for k, n in enumerate(names)] + [(k, english[k]) for k in range(len(names)) if k < len(english) and english[k]]
    for r in body:
        if name_c >= len(r) or grade_c >= len(r) or not r[name_c].strip():
            continue
        score = num(r[grade_c])
        if score is None:
            continue
        who = r[name_c].strip()
        if score < 0 or score > (mx or GP.MAX_MARK):
            out.invalid.append(who); continue
        i, many = pick_person(candidates, r[name_c])
        if many:
            out.ambiguous.append(who); continue
        if i is None:
            out.unmatched.append(who); continue
        out.marks[i] = score
    return out
