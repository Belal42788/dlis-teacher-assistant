"""Makes a DRAFT of the class timetables from a list of needs («class 4A: Math with Sara, 5 lessons a week»). Plain decisions only: no server, no files, so it can be tested alone.

The rules, kept few on purpose:
- one lesson per class and period;
- a teacher is never in two classes at the same time (the clock times overlap when both are known, else the same period number: KG, primary and secondary have their own clocks);
- lessons of the same subject are spread over the days: the same subject twice on one day only when there is no other way (or the week has more lessons than days);
- the lessons of other classes that stay as they are (`fixed`) count for the teachers' clashes.
It tries many orders (always the same for the same seed) and keeps the one that leaves the fewest lessons without a place. What it cannot place is reported, never hidden."""
from __future__ import annotations

import random
import re

from .teacher_accounts_service import name_key

MAX_LESSONS_PER_CLASS_SUBJECT = 30


def names_of(cell) -> list[str]:
    """The teachers written in one timetable cell («Sara / Omar»)."""
    return [p.strip() for p in re.split(r"\s*[,/&;+]\s*", str(cell or "")) if p.strip()]


def _mins(v):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v or "").strip())
    return int(m[1]) * 60 + int(m[2]) if m else None


def _span(period: dict):
    a, b = _mins(period.get("start")), _mins(period.get("end"))
    return (a, b) if a is not None and b is not None and b > a else None


def _overlap(p: dict, q: dict) -> bool:
    """The same moment: clocks overlap when both periods have one, else the same period number."""
    a, b = _span(p), _span(q)
    if a and b:
        return a[0] < b[1] and b[0] < a[1]
    return str(p["name"]) == str(q["name"])


def _clean_needs(needs: list) -> list[dict]:
    out = []
    for n in needs or []:
        try:
            k = int(n.get("lessons", 0))
        except (TypeError, ValueError):
            k = 0
        subject = " ".join(str(n.get("subject") or "").split())[:60]
        if subject and str(n.get("class_id") or "") and 0 < k <= MAX_LESSONS_PER_CLASS_SUBJECT:
            out.append({"class_id": str(n["class_id"]), "subject": subject, "teacher": " ".join(str(n.get("teacher") or "").split())[:120], "lessons": k})
    return out


def _attempt(units: list[dict], periods: dict, days: list, fixed: list, rnd: random.Random) -> tuple[dict, list]:
    taken: dict[str, dict] = {}                                  # class -> {(day, period name): lesson}
    busy: dict[tuple, list] = {}                                 # (teacher key, day) -> [period dicts]
    for f in fixed:                                              # lessons that stay as they are
        for n in names_of(f.get("teacher")):
            busy.setdefault((name_key(n), f["day"]), []).append({"name": str(f["period"]), "start": f.get("start_time") or f.get("start"), "end": f.get("end_time") or f.get("end")})
    per_day: dict[tuple, int] = {}                               # (class, day) -> lessons so far
    same_day: dict[tuple, int] = {}                              # (class, subject, day) -> lessons so far
    lost = []
    for u in units:
        cid, who = u["class_id"], [name_key(n) for n in names_of(u["teacher"])]
        grid = taken.setdefault(cid, {})
        best, best_score = None, None
        for day in days:
            for p in periods.get(cid, []):
                if (day, str(p["name"])) in grid or any(_overlap(p, q) for k in who for q in busy.get((k, day), [])):
                    continue
                twice = same_day.get((cid, u["subject"], day), 0)
                score = twice * 1000 + per_day.get((cid, day), 0) * 10 + rnd.random() * 5     # spread: not the same subject twice, not one crowded day
                if best_score is None or score < best_score:
                    best, best_score = (day, p), score
        if best is None:
            lost.append(u)
            continue
        day, p = best
        grid[(day, str(p["name"]))] = {"day": day, "period": str(p["name"]), "subject": u["subject"], "teacher": u["teacher"], "start": p.get("start") or "", "end": p.get("end") or ""}
        for k in who:
            busy.setdefault((k, day), []).append(p)
        per_day[(cid, day)] = per_day.get((cid, day), 0) + 1
        same_day[(cid, u["subject"], day)] = same_day.get((cid, u["subject"], day), 0) + 1
    return taken, lost


def generate(needs: list, periods: dict, days: list, fixed: list | None = None, seed: int = 0, tries: int = 80) -> dict:
    """needs: [{class_id, subject, teacher, lessons}]; periods: {class_id: [{name, start, end}]}; days: the working days; fixed: lessons of other classes that stay as they are
    ({day, period, teacher, start_time, end_time}). Returns {"classes": {class_id: [lesson rows in the import format]}, "unplaced": [{class_id, subject, teacher, missing}], "placed": n}."""
    needs = _clean_needs(needs)
    load: dict[str, int] = {}
    for n in needs:                                              # a teacher with many lessons has the fewest free places: placed first
        for k in (name_key(x) for x in names_of(n["teacher"])):
            load[k] = load.get(k, 0) + n["lessons"]
    units = [dict(n) for n in needs for _ in range(n["lessons"])]
    best = None
    for i in range(max(1, tries)):
        rnd = random.Random(f"{seed}-{i}")
        order = sorted(units, key=lambda u: (-max([load.get(name_key(x), 0) for x in names_of(u["teacher"])] or [0]), rnd.random()))
        taken, lost = _attempt(order, periods, list(days), fixed or [], rnd)
        if best is None or len(lost) < len(best[1]):
            best = (taken, lost)
        if not lost:
            break
    taken, lost = best
    missing: dict[tuple, dict] = {}
    for u in lost:
        m = missing.setdefault((u["class_id"], u["subject"], u["teacher"]), {"class_id": u["class_id"], "subject": u["subject"], "teacher": u["teacher"], "missing": 0})
        m["missing"] += 1
    classes = {cid: sorted(g.values(), key=lambda r: (days.index(r["day"]) if r["day"] in days else 99, r["period"].zfill(3))) for cid, g in taken.items() if g}
    return {"classes": classes, "unplaced": sorted(missing.values(), key=lambda m: (m["class_id"], m["subject"])), "placed": sum(len(v) for v in classes.values())}
