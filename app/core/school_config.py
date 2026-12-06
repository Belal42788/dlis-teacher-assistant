"""THE PLACE TO ADAPT THE PROGRAM TO A SCHOOL. Edit this file (and nothing else) to change the school's names, its marks and its certificate colours.

It is code on purpose: the school's own numbers are changed by the programmer, not from a screen, so a teacher can never change them by accident.
After a change run the tests (`python3 -m unittest discover -s tests`): they read this file too, so they say at once if a number no longer adds up.

What is NOT here: the calendar (resources/school_calendar.json), the bell times (resources/bell_schedule.json), the school map, the logo and the
Word templates (resources/). Those are files, and each one says how to change it in docs/ADAPT_SCHOOL.md.
"""
from __future__ import annotations

# ---------------------------------------------------------------- the school
SCHOOL_NAME_AR = "مدرسة دار لقمان الحكيم الدولية"
SCHOOL_NAME_EN = "Dar Luqman Al-Hakim International School"
SCHOOL_SHORT = "DLIS"                       # on the certificate seal and in the certificate number
PRINCIPAL_AR, PRINCIPAL_EN = "مدير المدرسة", "School Principal"
TEACHER_AR, TEACHER_EN = "مدرس المادة", "Subject Teacher"

# ---------------------------------------------------------------- the weekly mark sheet
# The parts of the weekly sheet: key (never change a key that already has marks), English name, Arabic name, the mark of the part.
# The teacher can still add or remove parts on his own sheet (Grades > Mark parts); this list is what a new sheet starts with and what "Back to the school's
# parts" brings back.
PARTS = [
    {"key": "behavior", "en": "Behavior", "ar": "السلوك", "max": 10},
    {"key": "attendance", "en": "Attendance", "ar": "الحضور", "max": 10},
    {"key": "classwork", "en": "Classwork", "ar": "أعمال الصف", "max": 15},
    {"key": "homework", "en": "Homework", "ar": "الواجب", "max": 15},
    {"key": "quiz", "en": "Quiz", "ar": "اختبار قصير", "max": 20},
]

# ---------------------------------------------------------------- the final result of a subject
# Term work = the parts that were marked, averaged week by week, added up and turned into a mark out of TERM_MAX.
#   TERM_MAX = 85   the parts always give a mark out of 85 (their own total does not matter)
#   TERM_MAX = None no conversion: term work is the plain sum of the part averages, out of the sum of their marks
# The final exam is typed by hand by the teacher, out of FINAL_MAX. Total = term work + final exam. Nothing has to add up to 100.
TERM_MAX = 85
FINAL_MAX = 15

# One subject with its own marks (the others keep the numbers above). The key is the subject's name in English or Arabic, any way of writing it.
# "term_max" and "final_max" are both optional. Example: Art marked out of 60 in all: {"Art": {"term_max": 30, "final_max": 30}}
SUBJECT_MAX: dict[str, dict] = {}

# ---------------------------------------------------------------- the grade labels
# The smallest PERCENTAGE of the subject's total that gets the label, highest first (one label must start at 0). The administration can still change
# these labels on the school server (Results > Grade labels); what is here is used until it does, and when the server cannot be reached.
GRADE_SCALE = [
    {"min": 85, "ar": "ممتاز", "en": "Excellent"},
    {"min": 75, "ar": "جيد جدًا", "en": "Very good"},
    {"min": 65, "ar": "جيد", "en": "Good"},
    {"min": 50, "ar": "مقبول", "en": "Pass"},
    {"min": 0, "ar": "ضعيف", "en": "Needs work"},
]
TOP_LABELS = 2          # the certificate colours the pill of the first TOP_LABELS labels green

# ---------------------------------------------------------------- the result certificate: the colours of the school logo (taken from resources/logo.png)
COLORS = {
    "navy": "#202A5B",       # the letters DLIS
    "blue": "#3791BB",       # the figures
    "green": "#5C8A2D",      # "American Division"
    "leaf": "#97C264",       # the lower wave
}
CERT_LOGO = "logo.png"                # a file of resources/
CERT_FONT_REGULAR, CERT_FONT_BOLD = "fonts/Cairo-Regular.ttf", "fonts/Cairo-Bold.ttf"    # files of resources/ (Arabic and English text)
CERT_MAX_PARTS = 10                  # more part columns than this do not fit on one A4 page


def check() -> list[str]:
    """What is wrong in this file, in words (empty = fine). Used by the tests and when the program starts."""
    bad = []
    keys = [p["key"] for p in PARTS]
    if not PARTS or len(set(keys)) != len(keys):
        bad.append("PARTS: at least one part, and no key twice")
    for p in PARTS:
        if not (p.get("en") and p.get("ar")) or not 0 < p.get("max", 0) <= 100:
            bad.append(f"PARTS: {p.get('key')} needs an English name, an Arabic name and a mark from 1 to 100")
    if TERM_MAX is not None and TERM_MAX <= 0:
        bad.append("TERM_MAX must be a number above 0, or None")
    if FINAL_MAX <= 0:
        bad.append("FINAL_MAX must be above 0")
    for k, v in SUBJECT_MAX.items():
        for f in ("term_max", "final_max"):
            if f in v and not (isinstance(v[f], (int, float)) and v[f] > 0):
                bad.append(f"SUBJECT_MAX[{k}].{f} must be a number above 0")
    mins = [r["min"] for r in GRADE_SCALE]
    if 0 not in mins or len(set(mins)) != len(mins):
        bad.append("GRADE_SCALE: one label must start at 0 and no two at the same percentage")
    if len(PARTS) > CERT_MAX_PARTS:
        bad.append(f"PARTS: the certificate fits {CERT_MAX_PARTS} part columns")
    return bad
