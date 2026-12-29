"""Who goes where at the end of the school year: pure decisions on plain data (no files, no server), so every case can be tried by a test.

yearend_service.py makes the backup, writes the archive and the new class lists; the question "what happens to this student?" is answered here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .errors import AppError
from .presets import GRADE_PRESET_BY_ID, GRADE_PRESETS

GRADE_ORDER = [g["id"] for g in sorted(GRADE_PRESETS, key=lambda g: g.get("order", 0))]


def safe_label(s: str) -> str:
    return re.sub(r"[^\w.-]+", "_", s or "").strip("_") or "year"


def next_of(grade_id: str, room_id: str) -> tuple[str, str] | None:
    """(grade id, class id) of the class this one becomes next year, or None when it is the last grade (or a grade the school does not list)."""
    if grade_id not in GRADE_ORDER:
        return None
    i = GRADE_ORDER.index(grade_id)
    if i + 1 >= len(GRADE_ORDER):
        return None
    letter = room_id.rsplit("-", 1)[-1]
    return GRADE_ORDER[i + 1], f"{GRADE_ORDER[i + 1]}-{letter}"


def fate(grade_id: str, room_id: str, existing: set[str], leaving: bool = False) -> str:
    """"left" (marked as leaving), "graduated" (last grade), "moves" (next class exists here) or "elsewhere" (next class is not in this app yet)."""
    if leaving:
        return "left"
    nxt = next_of(grade_id, room_id)
    if nxt is None:
        return "graduated"
    return "moves" if nxt[1] in existing else "elsewhere"


@dataclass
class YearPlan:
    new_lists: dict[str, list]                                   # class id -> the students it has next year
    new_map: dict[str, dict]                                     # the parents' codes: "class|name" -> entry, after the move
    moved: list[dict] = field(default_factory=list)              # for the school server: {"code", "class_id", "grade_id"}
    removed: list[str] = field(default_factory=list)             # for the school server: codes of students who left
    report: dict = field(default_factory=lambda: {"moved": 0, "left": 0, "graduated": 0, "elsewhere": 0})
    left_rows: list[list] = field(default_factory=list)          # [class name, student, "left" | "graduated"]


def plan_year_end(rooms, lists: dict[str, list], leaving: dict[str, set], mapping: dict[str, dict]) -> YearPlan:
    """`rooms`: objects with .id .name .grade_id; `lists`: class id -> students ({"name", ...}); `leaving`: class id -> names marked as leaving; `mapping`: the parents' codes."""
    by_id = {r.id: r for r in rooms}
    plan = YearPlan(new_lists={r.id: [] for r in rooms}, new_map=dict(mapping))
    for r in rooms:
        nxt = next_of(r.grade_id, r.id)
        for s in lists[r.id]:
            key = f"{r.id}|{s['name']}"
            why = fate(r.grade_id, r.id, set(by_id), s["name"] in leaving.get(r.id, set()))
            if why in ("left", "graduated"):
                plan.report[why] += 1
                plan.left_rows.append([r.name, s["name"], why])
                if key in plan.new_map:
                    plan.removed.append(plan.new_map.pop(key)["student"])
                continue
            if why == "moves":
                plan.new_lists[nxt[1]].append(s)
                plan.report["moved"] += 1
            else:
                plan.report["elsewhere"] += 1                    # a class this app does not have yet: the name waits in that class's folder and appears the day the class is added
                plan.new_lists.setdefault(nxt[1], []).append(s)
            if key in plan.new_map:                              # the code stays, the class changes
                entry = plan.new_map.pop(key)
                plan.new_map[f"{nxt[1]}|{s['name']}"] = entry
                plan.moved.append({"code": entry["student"], "class_id": nxt[1], "grade_id": nxt[0]})
    return plan


def stayed_class_name(class_id: str) -> dict:
    """g4-b -> {"id": "g4-b", "name": "Grade 4 B", "name_ar": "الصف الرابع B"} (an id the presets do not know is shown as it is)."""
    grade, _, letter = str(class_id).rpartition("-")
    g = GRADE_PRESET_BY_ID.get(grade)
    if not g:
        return {"id": class_id, "name": class_id, "name_ar": class_id}
    L = letter.upper()
    return {"id": class_id, "name": f"{g['name']} {L}".strip(), "name_ar": f"{g['name_ar']} {L}".strip()}


def server_refusal(e: AppError) -> AppError:
    """What to tell the administration when the school server's end-of-year step stops: the server does the whole step in one transaction, so it either finished or undid everything."""
    d = e.details or {}
    if d.get("http") == 404 and "run_year_end" in f"{d.get('server_code', '')} {e.message}":
        return AppError("server_not_updated", "The school server has not been updated for the end of the year yet. Run schema.sql, then try again.", status=409)
    if "already done on the server" in e.message:
        return AppError("yearend_done", "The school server already did the end of this year.", status=409)
    return AppError("yearend_server_failed", "The school server stopped the end of the year and undid everything: its data is exactly as it was. This computer is already in the new year; the server is still in the old one. After the problem is fixed, press the button again: running it again is safe.",
                    status=502, server_message=str(e.message)[:300])


def server_summary(r: dict, files_total: int, files_failed: int) -> dict:
    """The numbers the page shows after the server's end-of-year step (`r`: what the server's run_year_end answered)."""
    marks = dict(r.get("marks") or {})
    return {"moved": int(r.get("moved") or 0), "graduated": int(r.get("graduated") or 0), "removed": int(r.get("left_school") or 0) + int(r.get("graduated") or 0),
            "stayed": int(r.get("stayed") or 0), "stayed_classes": [stayed_class_name(x) for x in (r.get("stayed_classes") or [])], "publications": int(r.get("publications") or 0),
            "files": files_total - files_failed, "files_failed": files_failed, "marks_archived": sum(int(v or 0) for v in marks.values())}
