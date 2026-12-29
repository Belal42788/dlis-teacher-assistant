"""The four DLIS Word templates (lesson plan, trimester plan, quiz, grading sheet) and the other documents the program writes: the one door to them.

The templates have no placeholders, so each filler knows where things live (which table, which cell) and keeps the template's own fonts and layout:
it only adds text next to labels or into empty cells. The fillers are in docs_plans.py and docs_handouts.py, the quiz text tools in quiz_text.py,
the small Word helpers in docx_helpers.py; this file lists which template is which and re-exports them all, so callers use `documents` only.
tests/test_docs_golden.py keeps a saved copy of every file as it should come out.
"""
from __future__ import annotations

from pathlib import Path

from . import paths
from .docs_handouts import fill_cover, fill_quiz, fill_revision, fill_revision_cover, parse_revision_text, put_cover_first, write_plain_doc
from .docs_plans import DAYS, GRADE_PARTS, GRADE_TOTALS, fill_grading_sheet, fill_lesson_plan, fill_trimester_plan, write_grade_table
from .docx_helpers import _clean, _save
from .errors import AppError
from .quiz_text import QUESTION_TYPES, parse_quiz, question_to_text, quiz_to_forms_script, quiz_to_gift, shuffled_version

__all__ = ["DAYS", "GRADE_PARTS", "GRADE_TOTALS", "QUESTION_TYPES", "TEMPLATES", "_clean", "_save", "fill_cover", "fill_grading_sheet", "fill_lesson_plan", "fill_quiz",
           "fill_revision", "fill_revision_cover", "fill_trimester_plan", "paths", "parse_quiz", "parse_revision_text", "put_cover_first", "question_to_text",
           "quiz_to_forms_script", "quiz_to_gift", "shuffled_version", "template_path", "write_grade_table", "write_plain_doc"]

TEMPLATES = {
    "lesson_plan": "Lesson_Plan_Temp.docx",
    "trimester_plan": "Trimester_Plan_Template.docx",
    "quiz": "Quiz_Template_v2.docx",
    "grading_sheet": "Grading_Sheet_Template.docx",
    "revision": "quiz_Template.docx",
    "revision_cover": "Revision_Cover_Template.docx",
}


def template_path(kind: str) -> Path:
    name = TEMPLATES.get(kind)
    f = paths.resources_dir() / name if name else None
    if not f or not f.is_file():
        raise AppError("template_missing", f"Template not found: {kind}", status=500)
    return f
