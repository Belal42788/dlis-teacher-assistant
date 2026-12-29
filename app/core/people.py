"""Finding a person by name, and reading a number from a cell: the two small rules every marks import and upload stands on (no files, no server)."""
from __future__ import annotations

import re


def norm_name(s: str) -> str:
    s = re.sub(r"[ً-ٰٟـ]", "", str(s or "").lower())
    s = re.sub(r"[أإآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


def _same_person(a: str, b: str) -> bool:
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = a.split(), b.split()
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(short) >= 2 and all(w in long_ for w in short)


def pick_person(items: list, *queries: str) -> tuple:
    """Which of `items` ((key, name) pairs) is the person called any of `queries`? Returns (key, False) for one clear match, (None, False) for none,
    and (None, True) when two or more people fit equally well (the caller must not guess: a grade must never go to the wrong child).
    The same full name wins over a name that merely contains the words."""
    qs = [q for q in queries if norm_name(q)]
    exact = [k for k, n in items if any(norm_name(n) == norm_name(q) for q in qs)]
    if exact:
        return (exact[0], False) if len(exact) == 1 else (None, True)
    part = [k for k, n in items if any(_same_person(n, q) for q in qs)]
    if part:
        return (part[0], False) if len(part) == 1 else (None, True)
    return None, False


def num(v):
    try:
        x = float(str(v).replace(",", ".").strip())
    except (ValueError, TypeError):
        return None
    if x != x:                                   # "nan" is not a number
        return None
    if x in (float("inf"), float("-inf")):       # "inf" / "1e999" are numbers far outside any range: the range check says so, nothing crashes
        return 1e18 if x > 0 else -1e18
    return int(x) if x == int(x) else round(x, 2)
