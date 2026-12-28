"""The order lists are shown in: numbers count as numbers, so 'Unit 10' comes after 'Unit 9' (not after 'Unit 1'), and classes go youngest first.

Python lists use these two keys. The page (JS) needs nothing of its own: every list it shows is already sorted here or comes in the right order from the structure."""
from __future__ import annotations

import re

from .presets import GRADE_PRESET_BY_ID

_ROOM = re.compile(r"(kg[12]|g\d{1,2})-([a-h])")


def natural_key(text) -> list:
    """'Grade 10 B' sorts after 'Grade 9 A'; capital and small letters count the same. Even places are text, odd places numbers, so two keys always compare."""
    return [int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", str(text or ""))]


def class_key(rid) -> tuple:
    """Class ids like 'g4-a': youngest grade first (KG1, KG2, Grade 1 ... Grade 12), then the letter. Anything else goes after them, in natural order."""
    rid = str(rid or "")
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return (g["order"], natural_key(m[2])) if g else (99, natural_key(rid))
