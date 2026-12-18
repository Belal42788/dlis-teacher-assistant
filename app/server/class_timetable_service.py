"""The classes' own timetables (what the students have, period by period). The administration writes them, the staff and the families read them.
They live on the school server only (table class_timetable): one row per class, day and period. The periods and their times are the school's bell schedule."""
from __future__ import annotations

import difflib
import re
import urllib.parse

from ..core.errors import AppError
from ..core.models import SCHOOL_WEEK, is_safe_id
from ..core.presets import COMMON_SUBJECTS, GRADE_PRESET_BY_ID
from ..core.structure_service import build_from_selection
from .teacher_accounts_service import name_key, unique_names

_ROOM = re.compile(r"(kg[12]|g\d{1,2})-([a-h])")
_PERIOD = re.compile(r"[1-9]\d?")
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def class_label(rid: str, lang: str = "en") -> str:
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return f"{g['name_ar'] if lang == 'ar' else g['name']} {m[2].upper()}" if g else rid


def _order(rid: str):
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return (g["order"] if g else 99, m[2] if m else rid)


def _text(v, n=60) -> str:
    return " ".join(str(v or "").split())[:n]



def _teachers(cell) -> list[str]:
    """The teachers written in one timetable cell. The school server splits a cell on the same separators when it matches a teacher by name (my_timetable_classes)."""
    return [p for p in re.split(r"\s*[,/&;+]\s*", str(cell or "")) if p.strip()]


class ClassTimetableMixin:
    def _ctt_admin(self):
        cfg = self._cloud_cfg()
        if not cfg["role"]:
            raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        return self._cloud_client()

    def _ctt_periods(self, class_id: str = "") -> list[dict]:
        """The lesson numbers with their clock times. Given a class, the times of ITS stage: in KG and primary the break comes earlier, so lesson 3 of a KG class
        starts at 10:15, not at 09:35 as in middle and high school (the stage's own grid is the school's, in bell_schedule.json)."""
        out = [{"name": p["name"], "start": p.get("start", ""), "end": p.get("end", "")} for p in self._bell()["periods"]]
        m = _ROOM.fullmatch(class_id or "")
        stage = (GRADE_PRESET_BY_ID.get(m[1]) or {}).get("stage_id", "") if m else ""
        own = {str(p["name"]): (p.get("start", ""), p.get("end", "")) for p in (self._bell_stages().get(stage) or {}).get("periods", [])}
        return [{**p, "start": own[p["name"]][0], "end": own[p["name"]][1]} if p["name"] in own else p for p in out]

    @staticmethod
    def _ctt_fix_times(c, rows: list[dict], own_times) -> int:
        """Lessons saved before the times followed the stage carry the middle-school clock (a KG lesson saved inside the break). Rewrites those rows to the class's
        own times; returns how many period rows it fixed."""
        fixed = set()
        for r in rows:
            if not r.get("subject"):
                continue
            want = own_times(r["class_id"]).get(str(r.get("period")))
            if want and (str(r.get("start_time") or "")[:5], str(r.get("end_time") or "")[:5]) != want and (r["class_id"], r["period"]) not in fixed:
                q = f"class_id=eq.{urllib.parse.quote(r['class_id'], safe='')}&period=eq.{urllib.parse.quote(str(r['period']), safe='')}"
                c.update("class_timetable", q, {"start_time": want[0], "end_time": want[1]})
                fixed.add((r["class_id"], r["period"]))
        return len(fixed)

    def class_timetables_overview(self) -> dict:
        """The classes to choose from (the ones in this app plus every class that has students on the server), how many lessons each has, and the lists for suggestions."""
        c = self._ctt_admin()
        store = self._need_store()
        ids = {r.id for r in store.load_structure().rooms}
        for row in c.select("students", "select=class_id&limit=5000"):
            if row.get("class_id"):
                ids.add(row["class_id"])
        counts: dict[str, int] = {}
        stored = c.select("class_timetable", "select=class_id,day,period,subject,start_time,end_time&limit=20000")
        for row in stored:
            if row.get("subject"):
                counts[row["class_id"]] = counts.get(row["class_id"], 0) + 1
                ids.add(row["class_id"])
        cache: dict[str, dict] = {}
        fixed = self._ctt_fix_times(c, stored, lambda cid: cache.setdefault(cid, {p["name"]: (p["start"], p["end"]) for p in self._ctt_periods(cid)}))
        subjects, teachers = [], []
        for row in c.select("teacher_classes", "select=subject,teacher_name&limit=2000"):
            if row.get("subject") and row["subject"] not in subjects:
                subjects.append(row["subject"])
            if row.get("teacher_name"):
                teachers.append(row["teacher_name"])
        for en, _ar in COMMON_SUBJECTS:
            if en not in subjects:
                subjects.append(en)
        ids = {i for i in ids if is_safe_id(i)}
        return {"classes": [{"id": i, "name": class_label(i), "lessons": counts.get(i, 0)} for i in sorted(ids, key=_order)],
                "periods": self._ctt_periods(), "days": self._need_store().load_settings().working_days, "subjects": subjects, "teachers": unique_names(teachers), "times_fixed": fixed}

    def class_timetable_get(self, class_id: str) -> dict:
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid: dict[str, dict[str, dict]] = {}
        times = {p["name"]: {"start": p["start"], "end": p["end"]} for p in self._ctt_periods(class_id)}      # the class's own clock times (KG, elementary and middle/high break at different times)
        for row in c.select("class_timetable", f"select=day,period,subject,teacher&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=500"):
            grid.setdefault(row["day"], {})[row["period"]] = {"subject": row.get("subject", ""), "teacher": row.get("teacher", "")}
        return {"class_id": class_id, "name": class_label(class_id), "grid": grid, "times": times}

    def class_timetable_save(self, class_id: str, b: dict) -> dict:
        """Saves the whole timetable of one class: lessons that were written are saved, lessons that were emptied are removed."""
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid = b.get("grid")
        if not isinstance(grid, dict):
            raise AppError("bad_request", "The timetable is missing.", status=400)
        periods = {p["name"]: p for p in self._ctt_periods(class_id)}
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
        return {"class_id": class_id, "saved": len(rows), "removed": removed, "clashes": self._teacher_clashes(c, class_id, rows)}

    @staticmethod
    def _teacher_clashes(c, class_id: str, rows: list) -> list[dict]:
        """Teachers written in this class's lessons who already teach ANOTHER class at the same time that day. A warning only: the administration decides
        (two classes may really share a lesson). "The same time" is the clock when both lessons have one (KG, primary and secondary run on their own period
        grids, so period 3 of one stage is not period 3 of another), and the same period number when they do not."""
        def mins(v):
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v or "").strip())
            return int(m[1]) * 60 + int(m[2]) if m else None

        def same_time(a, b):
            a0, a1, b0, b1 = mins(a.get("start_time")), mins(a.get("end_time")), mins(b.get("start_time")), mins(b.get("end_time"))
            if None in (a0, a1, b0, b1) or a1 <= a0 or b1 <= b0:
                return str(a["period"]) == str(b["period"])
            return a0 < b1 and b0 < a1
        mine: dict[tuple, list] = {}
        for r in rows:
            for n in str(r["teacher"]).split("/"):
                if n.strip():
                    mine.setdefault((r["day"], name_key(n)), []).append((n.strip(), r))
        if not mine:
            return []
        out, seen = [], set()
        for r in c.select("class_timetable", f"select=class_id,day,period,teacher,start_time,end_time&class_id=neq.{urllib.parse.quote(class_id, safe='')}&limit=20000"):
            for n in _teachers(r.get("teacher")):
                for typed, lesson in mine.get((r["day"], name_key(n)), []) if n.strip() else []:
                    k = (r["class_id"], r["day"], r["period"], name_key(n))
                    if k not in seen and same_time(lesson, r):
                        seen.add(k)
                        out.append({"teacher": typed, "day": r["day"], "period": r["period"], "class_id": r["class_id"], "class_name": class_label(r["class_id"])})
        return out[:50]

    def class_timetables_import(self, b: dict) -> dict:
        """Loads the timetables of many classes from a file the administration was given:
        {"classes": {"g4-a": [{"day": "Sunday", "period": "1", "subject": "Math", "teacher": "Sara Emad", "start": "08:15", "end": "08:55"}, ...]}}.
        Everything is checked first, so a bad file changes nothing; each class listed is replaced as a whole (the lessons the file does not have are removed)."""
        c = self._ctt_admin()
        classes = (b or {}).get("classes")
        if not isinstance(classes, dict) or not classes:
            raise AppError("bad_request", "The file has no classes in it.", status=400)
        clean: dict[str, list[dict]] = {}
        periods = {p["name"] for p in self._ctt_periods()}                       # the grid the administration sees: lessons outside it could not be seen, and the next save in the grid would delete them
        days = set(self._need_store().load_settings().working_days)
        for cid, rows in classes.items():
            if not is_safe_id(cid) or not isinstance(rows, list):
                raise AppError("bad_request", f"Invalid class: {cid!r}", status=400)
            seen, out = set(), []
            for r in rows:
                if not isinstance(r, dict):
                    raise AppError("bad_request", f"Invalid lesson in {cid}.", status=400)
                day, period = r.get("day"), str(r.get("period", ""))
                start, end = str(r.get("start") or ""), str(r.get("end") or "")
                if day not in SCHOOL_WEEK or not _PERIOD.fullmatch(period) or any(x and not _CLOCK.fullmatch(x) for x in (start, end)):
                    raise AppError("bad_request", f"Invalid lesson in {cid}: {day!r} {period!r}", status=400)
                if start and end and end <= start:
                    raise AppError("bad_request", f"The lesson ends before it starts in {cid}: {day} {period} ({start}–{end}).", status=400)
                subject = _text(r.get("subject"))
                if not subject:
                    continue
                if period not in periods or day not in days:
                    raise AppError("bad_request", f"{cid}: {day} period {period} is not in the school's timetable grid (working days and periods in Settings), so it would be invisible.", status=400)
                if (day, period) in seen:
                    raise AppError("bad_request", f"{cid} has two lessons at {day} period {period}.", status=400)
                seen.add((day, period))
                own = next((p for p in self._ctt_periods(cid) if p["name"] == period), {})
                if not (start and end):
                    start, end = own.get("start", ""), own.get("end", "")        # a lesson with no clock takes its stage's times
                out.append({"class_id": cid, "day": day, "period": period, "subject": subject, "teacher": _text(r.get("teacher"), 120), "start_time": start, "end_time": end})
            if not out:                                        # an empty class would wipe the real lessons of that class: a damaged file, not a wish
                raise AppError("bad_request", f"{cid} has no lessons in the file, so it was not changed. Remove the class from the file if it should stay as it is.", status=400)
            clean[cid] = out
        lessons = 0
        for cid, rows in clean.items():
            if rows:
                c.upsert("class_timetable", rows, "class_id,day,period")
            keep = {(r["day"], r["period"]) for r in rows}
            q = urllib.parse.quote(cid, safe="")
            for row in c.select("class_timetable", f"select=day,period&class_id=eq.{q}&limit=500"):
                if (row["day"], row["period"]) not in keep:
                    c.delete("class_timetable", f"class_id=eq.{q}&day=eq.{urllib.parse.quote(row['day'], safe='')}&period=eq.{urllib.parse.quote(row['period'], safe='')}")
            lessons += len(rows)
        return {"classes": len(clean), "lessons": lessons}

    # ------------------------------------------------------------ a teacher's own timetable, taken from the classes' timetables
    def _school_name(self, c) -> str:
        """The name the administration gave this account (it is the name written in the class timetables), else the name typed in the app."""
        uid = self._cloud_cfg()["uid"]
        if uid and is_safe_id(uid.replace("-", "")):
            try:
                rows = c.select("profiles", f"select=full_name&id=eq.{urllib.parse.quote(uid, safe='')}")
                if rows and rows[0].get("full_name"):
                    return str(rows[0]["full_name"])
            except AppError:
                pass
        return self._need_store().load_settings().teacher_name

    def timetable_from_school(self, apply: bool = False, pick: str = "") -> dict:
        """Finds the lessons the class timetables give to this teacher (by name) and, when apply is true, makes them the teacher's own timetable.
        The administration writes the classes once; every teacher gets their own timetable from that and can still change it afterwards."""
        cfg = self._cloud_cfg()
        if not cfg["role"]:
            raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Only teachers and the administration can do this.", status=403)
        c = self._cloud_client()
        name = self._school_name(c)
        key = lambda x: re.sub(r"\s+", "", x).casefold()
        rows = c.select("class_timetable", "select=class_id,day,period,teacher&limit=20000")
        names = {p.strip() for r in rows for p in _teachers(r.get("teacher")) if p.strip()}
        me = key(name)
        hit = [n for n in names if key(n) == me]
        if not hit and me:      # «Sara Emad Ali» is Sara Emad: the longest written name that the typed name begins with
            pre = [n for n in names if me.startswith(key(n))]
            best = max((len(key(n)) for n in pre), default=0)
            hit = [n for n in pre if len(key(n)) == best]
        if pick and key(pick) in {key(n) for n in names}:       # the teacher chose their own name from the list (spelled differently in the sheet)
            hit = [n for n in names if key(n) == key(pick)]
        mine = {key(n) for n in hit}
        periods = {p["name"] for p in self._bell()["periods"]}
        days = set(self._need_store().load_settings().working_days)
        grid: dict[str, dict[str, str]] = {}
        for r in rows:
            if (r.get("day") in days and r.get("period") in periods and is_safe_id(r.get("class_id", "")) and _ROOM.fullmatch(r["class_id"])
                    and mine & {key(p) for p in _teachers(r.get("teacher"))}):
                grid.setdefault(r["day"], {}).setdefault(r["period"], r["class_id"])
        lessons = sum(len(v) for v in grid.values())
        out = {"name": name, "matched": sorted(hit), "lessons": lessons, "classes": sorted({x for v in grid.values() for x in v.values()}, key=_order), "applied": False}
        if not hit:      # no match: offer every name in the timetables, the closest spelling first (Bilal ~ Belal)
            out["candidates"] = sorted(names, key=lambda n: -difflib.SequenceMatcher(None, me, key(n)).ratio())
        if apply and lessons:
            store = self._need_store()
            self._seed_timetable(store)             # a ready-made file timetable is applied first, so it can never come back over this one
            sel: dict[str, list[str]] = {}
            for rid in out["classes"]:
                gid, letter = rid.rsplit("-", 1)
                sel.setdefault(gid, [])
                if letter.upper() not in sel[gid]:
                    sel[gid].append(letter.upper())
            store.save_structure(build_from_selection(sel, store.load_structure()))
            tt = store.load_timetable()
            tt.grid = grid
            store.save_timetable(tt)
            out["applied"] = True
            try:
                self.grade_settings_from_school()       # the school's period length, textbook and stage name for the grades just made (a connected teacher only)
            except AppError:
                pass                                    # the timetable is taken already; the settings come with the next «update»
        return out
