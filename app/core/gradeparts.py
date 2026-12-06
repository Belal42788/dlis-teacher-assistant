"""The parts of a weekly mark sheet: the five of the school's grading sheet (their marks can be changed) and extra ones the teacher adds
(a monthly exam, a mid-term exam, a project...). Pure checking, no files."""
from __future__ import annotations

import re

from .errors import AppError

# key, the name sent to the parents' portal, the mark the school's sheet gives it
BUILTIN = [("behavior", "Behavior", 10), ("attendance", "Attendance", 10), ("classwork", "Classwork", 15), ("homework", "Homework", 15), ("quiz", "Quiz", 20)]
MAX_EXTRA, MAX_MARK = 6, 100


def default_parts() -> list[dict]:
    return [{"key": k, "label": name, "max": m, "builtin": True} for k, name, m in BUILTIN]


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
    """The sheet's parts from what the teacher typed: the five built-in ones always stay (only their marks change), extra ones need a name.
    A built-in part that is not in the list keeps the mark it has now (`current`), it is not reset to the default."""
    now = {x.get("key"): x.get("max") for x in (current or []) if isinstance(x, dict)}
    items = raw if isinstance(raw, list) else []
    by_key = {str(x.get("key", "")): x for x in items if isinstance(x, dict)}
    out = []
    for k, name, m in BUILTIN:
        got = by_key.get(k)
        out.append({"key": k, "label": name, "max": _mark(got["max"], name) if got and got.get("max") not in (None, "") else now.get(k, m), "builtin": True})
    taken = {name.casefold() for _k, name, _m in BUILTIN} | {"total"}              # "Total" is the portal's name for the LMS grade
    extra = [x for x in items if isinstance(x, dict) and str(x.get("key", "")) not in {k for k, _n, _m in BUILTIN}]
    if len(extra) > MAX_EXTRA:
        raise AppError("bad_value", f"At most {MAX_EXTRA} extra parts.", status=400)
    seen = set()
    for x in extra:
        name = " ".join(str(x.get("label", x.get("name", ""))).split())[:30]
        if not name:
            raise AppError("bad_value", "Every extra part needs a name.", status=400)
        if name.casefold() in taken or name.casefold() in seen:
            raise AppError("bad_value", f"Two parts are called «{name}».", status=400)
        seen.add(name.casefold())
        key = str(x.get("key", ""))
        if not re.fullmatch(r"x[0-9a-f]{6}", key):
            key = "x" + __import__("uuid").uuid4().hex[:6]
        out.append({"key": key, "label": name, "max": _mark(x.get("max"), name), "builtin": False})
    return out
