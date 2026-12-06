"""The final result of a student in one subject, one trimester (pure arithmetic, no files, no network).

The weekly marks have parts (the school's list is in school_config.py; a teacher can add or remove parts). Each part is averaged over the weeks on its own,
the averages are added up and turned into the term work (out of TERM_MAX, or out of the plain sum of the parts), and the teacher writes the final exam mark
by hand at the end (out of FINAL_MAX). The total is their sum, out of whatever the two maximums add up to: nothing has to be 100.
Parts nobody in the class was marked on in this trimester are left out (a class that has had no quiz yet is not penalised); a student with no mark
in a part the class does have counts 0 there. An absent week has no marks, so it is not in the average."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from . import school_config as SC

# the grade labels: the smallest percentage that gets the label, highest first. The administration can change them (school server setting "grade_scale").
DEFAULT_SCALE = [dict(r) for r in SC.GRADE_SCALE]


def limits(subject: str | None) -> tuple[float | None, float]:
    """(term_max or None, final_max) of a subject: the school's numbers, unless the subject has its own in school_config.SUBJECT_MAX."""
    own = {}
    want = subject_key(subject) if subject else ""
    for name, v in SC.SUBJECT_MAX.items():
        if want and subject_key(name) == want:
            own = v
            break
    return own.get("term_max", SC.TERM_MAX), own.get("final_max", SC.FINAL_MAX)


def round_half_up(x: float, digits: int = 2) -> float:
    """3.125 -> 3.13 (Python's round() would say 3.12). Marks are rounded the way a teacher rounds them."""
    q = Decimal(1).scaleb(-digits)
    return float(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))


def clean_scale(raw) -> list[dict]:
    """A scale from the server, made safe: bad rows are dropped; with nothing usable the default is used. Highest first, and always one that starts at 0."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        try:
            lo = float(r["min"])
        except (KeyError, TypeError, ValueError):
            continue
        ar, en = " ".join(str(r.get("ar", "")).split())[:30], " ".join(str(r.get("en", "")).split())[:30]
        if 0 <= lo <= 100 and (ar or en):
            out.append({"min": lo, "ar": ar or en, "en": en or ar})
    out.sort(key=lambda r: -r["min"])
    if not out or out[-1]["min"] > 0:
        return [dict(r) for r in DEFAULT_SCALE]
    return out


def validate_scale(raw) -> list[dict]:
    """The labels the administration typed, checked for SAVING (reading stays forgiving): nothing is thrown away or replaced silently."""
    from .errors import AppError
    rows = raw if isinstance(raw, list) else []
    if not rows or len(rows) > 10:
        raise AppError("scale_invalid", "Write between 1 and 10 grade labels.", status=400)
    out, mins = [], set()
    for r in rows:
        try:
            lo = float(str((r or {}).get("min", "")).replace(",", "."))
        except (TypeError, ValueError, AttributeError):
            raise AppError("scale_invalid", "Every label needs a percentage from 0 to 100.", status=400) from None
        ar, en = " ".join(str((r or {}).get("ar", "")).split())[:30], " ".join(str((r or {}).get("en", "")).split())[:30]
        if not 0 <= lo <= 100 or not (ar or en):
            raise AppError("scale_invalid", "Every label needs a name and a percentage from 0 to 100.", status=400)
        if lo in mins:
            raise AppError("scale_invalid", "Two labels start at the same percentage: the lower one could never be reached.", status=400)
        mins.add(lo)
        out.append({"min": int(lo) if lo == int(lo) else lo, "ar": ar or en, "en": en or ar})
    if 0 not in mins:
        raise AppError("scale_invalid", "One label must start at 0, or a student with a low total would get no label.", status=400)
    return sorted(out, key=lambda x: -x["min"])


def label_for(total, scale=None, of: float = 100) -> dict | None:
    """The label ({"ar", "en"}) of a total out of `of` (the labels are percentages, so 47 out of 60 is 78%), or None when there is no total yet."""
    if total is None or not of:
        return None
    pct = total / of * 100
    for r in clean_scale(scale or DEFAULT_SCALE):
        if pct >= r["min"] - 1e-9:
            return {"ar": r["ar"], "en": r["en"]}
    return None


def part_averages(weeks: list[dict], name: str, parts: dict[str, float]) -> dict[str, float | None]:
    """{part: the student's average over the weeks they were marked in that part}. `weeks` are the sheets of the trimester ({"marks": {name: {part: mark}}})."""
    out: dict[str, float | None] = {}
    for p in parts:
        got = [w["marks"][name][p] for w in weeks if p in (w.get("marks", {}).get(name) or {})]
        out[p] = sum(got) / len(got) if got else None
    return out


def active_parts(weeks: list[dict], names: list[str], parts: dict[str, float]) -> dict[str, float]:
    """The parts somebody in the class was marked on this trimester."""
    return {p: m for p, m in parts.items() if any(p in (w.get("marks", {}).get(n) or {}) for w in weeks for n in names)}


_SCHOOL = object()          # "the school's number" (school_config), as opposed to None = no term maximum


def compute(weeks: list[dict], names: list[str], finals: dict, parts: dict[str, float], scale=None, term_max=_SCHOOL, final_max: float | None = None) -> list[dict]:
    """One row per name: {"name", "parts": {part: average or None}, "term", "term_max", "final", "final_max", "total", "total_max", "label"}.
    term is None when the student has no marks at all this trimester; total is None until both term and final exist.
    term_max: not given = the school's (school_config.TERM_MAX); None = no conversion (the term work is out of the sum of the parts that were marked)."""
    live = active_parts(weeks, names, parts)
    if term_max is _SCHOOL:
        term_max = SC.TERM_MAX
    tmax = term_max if term_max else (sum(live.values()) if live else None)
    fmax = SC.FINAL_MAX if final_max is None else final_max
    rows = []
    for n in names:
        avgs = part_averages(weeks, n, parts)
        term = None
        if live and any(avgs[p] is not None for p in live):         # a student with no mark at all this trimester has no result (not a zero)
            got = sum(avgs[p] or 0 for p in live)
            term = round_half_up(got / sum(live.values()) * tmax)
        fin = finals.get(n)
        fin = None if fin is None else float(fin)
        total = round_half_up(term + fin) if term is not None and fin is not None else None
        tot_max = round_half_up(tmax + fmax) if tmax else None
        rows.append({"name": n, "parts": avgs, "term": term, "term_max": tmax, "final": fin, "final_max": fmax, "total": total, "total_max": tot_max,
                     "label": label_for(total, scale, tot_max or 100)})
    return rows


def subject_key(name) -> str:
    """The same course written two ways (case, spaces, Arabic marks, the Arabic or the English name of a known subject) is one course."""
    import unicodedata

    from .presets import COMMON_SUBJECTS
    def plain(x):
        x = unicodedata.normalize("NFKC", str(x or ""))
        x = "".join(ch for ch in x if unicodedata.category(ch) != "Mn" and ch != "\u0640")
        return "".join(x.split()).casefold()
    k = plain(name)
    for en, ar in COMMON_SUBJECTS:
        if k in (plain(en), plain(ar)):
            return plain(en)
    return k
