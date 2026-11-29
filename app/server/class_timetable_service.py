"""The classes' own timetables (what the students have, period by period). The administration writes them, the staff and the families read them.
They live on the school server only (table class_timetable): one row per class, day and period. The periods and their times are the school's bell schedule."""
from __future__ import annotations

import re
import urllib.parse

from ..core.errors import AppError
from ..core.models import SCHOOL_WEEK, is_safe_id
from ..core.presets import COMMON_SUBJECTS, GRADE_PRESET_BY_ID

_ROOM = re.compile(r"(kg[12]|g\d{1,2})-([a-h])")


def class_label(rid: str) -> str:
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return f"{g['name']} {m[2].upper()}" if g else rid


def _order(rid: str):
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return (g["order"] if g else 99, m[2] if m else rid)


def _text(v, n=60) -> str:
    return " ".join(str(v or "").split())[:n]


class ClassTimetableMixin:
    def _ctt_admin(self):
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        return self._cloud_client()

    def _ctt_periods(self) -> list[dict]:
        return [{"name": p["name"], "start": p.get("start", ""), "end": p.get("end", "")} for p in self._bell()["periods"]]

    def class_timetables_overview(self) -> dict:
        """The classes to choose from (the ones in this app plus every class that has students on the server), how many lessons each has, and the lists for suggestions."""
        c = self._ctt_admin()
        store = self._need_store()
        ids = {r.id for r in store.load_structure().rooms}
        for row in c.select("students", "select=class_id&limit=5000"):
            if row.get("class_id"):
                ids.add(row["class_id"])
        counts: dict[str, int] = {}
        for row in c.select("class_timetable", "select=class_id,day,period,subject&limit=20000"):
            if row.get("subject"):
                counts[row["class_id"]] = counts.get(row["class_id"], 0) + 1
                ids.add(row["class_id"])
        subjects, teachers = [], []
        for row in c.select("teacher_classes", "select=subject,teacher_name&limit=2000"):
            if row.get("subject") and row["subject"] not in subjects:
                subjects.append(row["subject"])
            if row.get("teacher_name") and row["teacher_name"] not in teachers:
                teachers.append(row["teacher_name"])
        for en, _ar in COMMON_SUBJECTS:
            if en not in subjects:
                subjects.append(en)
        ids = {i for i in ids if is_safe_id(i)}
        return {"classes": [{"id": i, "name": class_label(i), "lessons": counts.get(i, 0)} for i in sorted(ids, key=_order)],
                "periods": self._ctt_periods(), "days": self._need_store().load_settings().working_days, "subjects": subjects, "teachers": sorted(teachers)}

    def class_timetable_get(self, class_id: str) -> dict:
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid: dict[str, dict[str, dict]] = {}
        for row in c.select("class_timetable", f"select=day,period,subject,teacher&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=500"):
            grid.setdefault(row["day"], {})[row["period"]] = {"subject": row.get("subject", ""), "teacher": row.get("teacher", "")}
        return {"class_id": class_id, "name": class_label(class_id), "grid": grid}

    def class_timetable_save(self, class_id: str, b: dict) -> dict:
        """Saves the whole timetable of one class: lessons that were written are saved, lessons that were emptied are removed."""
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid = b.get("grid")
        if not isinstance(grid, dict):
            raise AppError("bad_request", "The timetable is missing.", status=400)
        periods = {p["name"]: p for p in self._ctt_periods()}
        rows, keep = [], set()
        for day, cells in grid.items():
            if day not in SCHOOL_WEEK or not isinstance(cells, dict):
                raise AppError("bad_request", f"Unknown day: {day!r}", status=400)
            for period, cell in cells.items():
                if period not in periods or not isinstance(cell, dict):
                    raise AppError("bad_request", f"Unknown period: {period!r}", status=400)
                subject, teacher = _text(cell.get("subject")), _text(cell.get("teacher"))
                if not subject:
                    continue                                   # an empty lesson is not saved (and is removed below if it was there)
                keep.add((day, period))
                rows.append({"class_id": class_id, "day": day, "period": period, "subject": subject, "teacher": teacher,
                             "start_time": periods[period]["start"], "end_time": periods[period]["end"]})
        if rows:
            c.upsert("class_timetable", rows, "class_id,day,period")
        q = urllib.parse.quote(class_id, safe="")
        removed = 0
        for row in c.select("class_timetable", f"select=day,period&class_id=eq.{q}&limit=500"):
            if (row["day"], row["period"]) not in keep:
                c.delete("class_timetable", f"class_id=eq.{q}&day=eq.{urllib.parse.quote(row['day'], safe='')}&period=eq.{urllib.parse.quote(row['period'], safe='')}")
                removed += 1
        return {"class_id": class_id, "saved": len(rows), "removed": removed}
