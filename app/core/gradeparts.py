"""The parts of a weekly mark sheet: the school's own (school_config.PARTS) and the ones a teacher adds (a monthly exam, a mid-term exam, a project...).
Every part can be removed and brought back. Pure checking, no files."""
from __future__ import annotations

import re
import uuid

from . import school_config as SC
from .errors import AppError

MAX_PARTS, MAX_MARK = 12, 100


def default_parts() -> list[dict]:
    """The school's parts, as a new sheet starts with them."""
    return [{"key": p["key"], "label": p["en"], "label_ar": p["ar"], "max": p["max"], "builtin": True} for p in SC.PARTS]


def _mark(v, what: str) -> float:
    try:
        x = float(str(v).replace(",", ".").strip())
    except ValueError as e:
        raise AppError("bad_value", f"{what}: the mark must be a number.", status=400) from e
    if not 0 < x <= MAX_MARK:                 # also false for nan
        raise AppError("bad_value", f"{what}: the mark must be more than 0 and at most {MAX_MARK}.", status=400)
    x = round(x * 2) / 2                       # whole or half marks, like the boxes on the screen
    return int(x) if x == int(x) else x


def clean_parts(raw, current=None) -> list[dict]:
    """The sheet's parts from what the teacher typed. A part of the school's list keeps its name (only its mark changes); another needs a name.
    A school part sent without a mark keeps the mark it has now (`current`), or the school's. At least one part must stay."""
    now = {x.get("key"): x.get("max") for x in (current or []) if isinstance(x, dict)}
    school = {p["key"]: p for p in SC.PARTS}
    items = [x for x in (raw if isinstance(raw, list) else []) if isinstance(x, dict)]
    if not items:
        raise AppError("bad_value", "Keep at least one part.", status=400)
    if len(items) > MAX_PARTS:
        raise AppError("bad_value", f"At most {MAX_PARTS} parts.", status=400)
    out, keys, names = [], set(), {"total"}                   # "Total" is the portal's name for the LMS grade
    for x in items:
        key = str(x.get("key", ""))
        if key in school:
            p = school[key]
            m = _mark(x["max"], p["en"]) if x.get("max") not in (None, "") else now.get(key, p["max"])
            part = {"key": key, "label": p["en"], "label_ar": p["ar"], "max": m, "builtin": True}
        else:
            name = " ".join(str(x.get("label", x.get("name", ""))).split())[:30]
            if not name:
                raise AppError("bad_value", "Every part needs a name.", status=400)
            if not re.fullmatch(r"x[0-9a-f]{6}", key):
                key = "x" + uuid.uuid4().hex[:6]
            part = {"key": key, "label": name, "max": _mark(x.get("max"), name), "builtin": False}
        if part["key"] in keys or part["label"].casefold() in names:
            raise AppError("bad_value", f"Two parts are called «{part['label']}».", status=400)
        keys.add(part["key"]); names.add(part["label"].casefold())
        out.append(part)
    return out
