"""The classes' own timetables (what the students have, period by period). The administration writes them, the staff and the families read them.
They live on the school server only (table class_timetable): one row per class, day and period. The periods and their times are the school's bell schedule."""
from __future__ import annotations

import difflib
import hashlib
import re
import urllib.parse

from ..core.errors import AppError
from ..core.models import SCHOOL_WEEK, is_safe_id
from ..core.ordering import class_key
from ..core.presets import COMMON_SUBJECTS, GRADE_PRESET_BY_ID
from ..core.structure_service import build_from_selection
from .teacher_accounts_service import name_key, unique_names
from .timetable_generator import generate, names_of

_ROOM = re.compile(r"(kg[12]|g\d{1,2})-([a-h])")
_PERIOD = re.compile(r"[1-9]\d?")
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def class_label(rid: str, lang: str = "en") -> str:
    m = _ROOM.fullmatch(rid)
    g = GRADE_PRESET_BY_ID.get(m[1]) if m else None
    return f"{g['name_ar'] if lang == 'ar' else g['name']} {m[2].upper()}" if g else rid


_order = class_key        # youngest class first; the same order everywhere (app/core/ordering.py)


def _text(v, n=60) -> str:
    return " ".join(str(v or "").split())[:n]



_teachers = names_of        # the teachers written in one cell; the school server splits a cell on the same separators when it matches a teacher by name (my_timetable_classes)


def _mins(v):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(v or "").strip())
    return int(m[1]) * 60 + int(m[2]) if m else None


def _same_time(a: dict, b: dict) -> bool:
    """The same moment: the clocks overlap when both lessons have one (KG, primary and secondary run on their own period grids, so period 3 of one stage is not
    period 3 of another), else the same period number."""
    a0, a1, b0, b1 = _mins(a.get("start_time")), _mins(a.get("end_time")), _mins(b.get("start_time")), _mins(b.get("end_time"))
    if None in (a0, a1, b0, b1) or a1 <= a0 or b1 <= b0:
        return str(a["period"]) == str(b["period"])
    return a0 < b1 and b0 < a1


def _clash_pairs(rows: list[dict], focus: set[str]) -> list[dict]:
    """Every teacher who is in two classes at the same time, over the lessons given (the whole school). Only pairs where at least one class is in `focus`
    (the classes just loaded) are returned, so an old clash between two classes nobody touched is not repeated."""
    by: dict[tuple, list[tuple[str, dict]]] = {}
    for r in rows:
        for n in _teachers(r.get("teacher")):
            by.setdefault((r["day"], name_key(n)), []).append((n.strip(), r))
    out, seen = [], set()
    for (_day, _k), lessons in by.items():
        for i, (name, a) in enumerate(lessons):
            for _n2, b in lessons[i + 1:]:
                if a["class_id"] == b["class_id"] or not ({a["class_id"], b["class_id"]} & focus) or not _same_time(a, b):
                    continue
                key = (name_key(name), a["day"], *sorted([(a["class_id"], str(a["period"])), (b["class_id"], str(b["period"]))]))
                if key in seen:
                    continue
                seen.add(key)
                out.append({"teacher": name, "day": a["day"], "period": str(a["period"]), "class_id": a["class_id"], "class_name": class_label(a["class_id"]),
                            "other_id": b["class_id"], "other_name": class_label(b["class_id"]), "other_period": str(b["period"])})
    return out


def _grid_version(rows: list[dict]) -> str:
    """A short fingerprint of what a class's timetable holds (subjects and teachers by day and period). The editor sends the one it loaded; a save that finds another
    one means somebody saved this class in between."""
    text = "\n".join(sorted(f"{r.get('day')}|{r.get('period')}|{r.get('subject') or ''}|{r.get('teacher') or ''}" for r in rows if r.get("subject")))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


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

    def _ctt_stale_times(self, rows: list[dict]) -> dict[tuple, tuple]:
        """Lessons saved before the times followed the stage carry the middle-school clock (a KG lesson saved inside the break). Only LOOKS: returns
        {(class, period): the class's own (start, end)} for each period whose stored times are another. Reading the timetables never rewrites them."""
        cache: dict[str, dict] = {}
        stale: dict[tuple, tuple] = {}
        for r in rows:
            if not r.get("subject"):
                continue
            own = cache.setdefault(r["class_id"], {p["name"]: (p["start"], p["end"]) for p in self._ctt_periods(r["class_id"])})
            want = own.get(str(r.get("period")))
            if want and (str(r.get("start_time") or "")[:5], str(r.get("end_time") or "")[:5]) != want:
                stale[(r["class_id"], str(r["period"]))] = want
        return stale

    def class_timetables_fix_times(self) -> dict:
        """The administration pressed «fix the lesson times»: every lesson row that carries another stage's clock gets its class's own times. The one place that rewrites them."""
        c = self._ctt_admin()
        stale = self._ctt_stale_times(c.select("class_timetable", "select=class_id,day,period,subject,start_time,end_time&limit=20000"))
        for (cid, period), want in stale.items():
            c.update("class_timetable", f"class_id=eq.{urllib.parse.quote(cid, safe='')}&period=eq.{urllib.parse.quote(period, safe='')}", {"start_time": want[0], "end_time": want[1]})
        return {"fixed": len(stale)}

    def _ctt_break(self, class_id: str = "") -> dict:
        """Where this class's break sits: after which lesson, and the clock times (KG breaks after lesson 2, primary after 3, middle and high after 4)."""
        m = _ROOM.fullmatch(class_id or "")
        stage = (GRADE_PRESET_BY_ID.get(m[1]) or {}).get("stage_id", "") if m else ""
        brk = (self._bell_stages().get(stage) or {}).get("break") or self._bell().get("break") or {}
        return {"after": str(brk.get("after") or ""), "start": str(brk.get("start") or ""), "end": str(brk.get("end") or "")}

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
        stale = self._ctt_stale_times(stored)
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
                "periods": self._ctt_periods(), "days": self._need_store().load_settings().working_days, "subjects": subjects, "teachers": unique_names(teachers), "stale_times": len({k[0] for k in stale}), "stale_rows": len(stale)}

    def class_timetable_get(self, class_id: str) -> dict:
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid: dict[str, dict[str, dict]] = {}
        times = {p["name"]: {"start": p["start"], "end": p["end"]} for p in self._ctt_periods(class_id)}      # the class's own clock times (KG, elementary and middle/high break at different times)
        stored = c.select("class_timetable", f"select=day,period,subject,teacher&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=500")
        for row in stored:
            grid.setdefault(row["day"], {})[row["period"]] = {"subject": row.get("subject", ""), "teacher": row.get("teacher", "")}
        return {"class_id": class_id, "name": class_label(class_id), "grid": grid, "times": times, "break": self._ctt_break(class_id), "version": _grid_version(stored)}

    def class_timetable_save(self, class_id: str, b: dict) -> dict:
        """Saves the whole timetable of one class: lessons that were written are saved, lessons that were emptied are removed."""
        c = self._ctt_admin()
        if not is_safe_id(class_id):
            raise AppError("bad_id", f"Invalid class id: {class_id!r}", status=400)
        grid = b.get("grid")
        if not isinstance(grid, dict):
            raise AppError("bad_request", "The timetable is missing.", status=400)
        base = b.get("base")
        if isinstance(base, str) and base:             # the editor says which version it loaded: if the class was saved since, this save would silently replace that work
            now = _grid_version(c.select("class_timetable", f"select=day,period,subject,teacher&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=500"))
            if now != base:
                raise AppError("changed_meanwhile", "Somebody else saved this class's timetable a moment ago.", status=409)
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
        return {"class_id": class_id, "saved": len(rows), "removed": removed, "clashes": self._teacher_clashes(c, class_id, rows),
                "version": _grid_version([{"day": r["day"], "period": r["period"], "subject": r["subject"], "teacher": r["teacher"]} for r in rows])}

    @staticmethod
    def _teacher_clashes(c, class_id: str, rows: list) -> list[dict]:
        """Teachers written in this class's lessons who already teach ANOTHER class at the same time that day. A warning only: the administration decides
        (two classes may really share a lesson). "The same time" is the clock when both lessons have one (KG, primary and secondary run on their own period
        grids, so period 3 of one stage is not period 3 of another), and the same period number when they do not."""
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
                    if k not in seen and _same_time(lesson, r):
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
        adjusted: list[dict] = []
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
                if own.get("start") and own.get("end"):
                    if (start or end) and (start, end) != (own["start"], own["end"]):
                        adjusted.append({"class_id": cid, "class_name": class_label(cid), "day": day, "period": period, "given": f"{start}–{end}", "own": f"{own['start']}–{own['end']}"})
                    start, end = own["start"], own["end"]                       # the class's own clock always: a KG lesson given the middle-school time would sit inside KG's break
                out.append({"class_id": cid, "day": day, "period": period, "subject": subject, "teacher": _text(r.get("teacher"), 120), "start_time": start, "end_time": end})
            if not out:                                        # an empty class would wipe the real lessons of that class: a damaged file, not a wish
                raise AppError("bad_request", f"{cid} has no lessons in the file, so it was not changed. Remove the class from the file if it should stay as it is.", status=400)
            clean[cid] = out
        no_teacher = [{"class_id": r["class_id"], "class_name": class_label(r["class_id"]), "day": r["day"], "period": r["period"], "subject": r["subject"]}
                      for rows in clean.values() for r in rows if not _teachers(r["teacher"])]
        rest = c.select("class_timetable", "select=class_id,day,period,teacher,start_time,end_time&limit=20000")      # the classes the file does not touch stay as they are, and count for clashes
        clashes = _clash_pairs([r for rows in clean.values() for r in rows] + [r for r in rest if r.get("class_id") not in clean], set(clean))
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
        return {"classes": len(clean), "lessons": lessons, "clashes": clashes[:50], "clash_count": len(clashes), "no_teacher": no_teacher[:50], "no_teacher_count": len(no_teacher),
                "adjusted": adjusted[:50], "adjusted_count": len(adjusted)}

    # ------------------------------------------------------------ a draft made by the program (nothing is saved here: the administration looks at it, then applies it with the import)
    def class_timetables_generator_info(self) -> dict:
        """What the generator starts from: for every class, its subjects with the teacher and the lessons a week they have now (counted from the saved timetable; subjects the class
        has but no lesson yet come with 0). The administration changes the numbers, the program only counts."""
        c = self._ctt_admin()
        overview = self.class_timetables_overview()
        have: dict[str, dict[str, dict]] = {}
        for r in c.select("class_timetable", "select=class_id,subject,teacher&limit=20000"):
            if r.get("subject"):
                row = have.setdefault(r["class_id"], {}).setdefault(r["subject"], {"subject": r["subject"], "teachers": {}, "lessons": 0})
                row["lessons"] += 1
                row["teachers"][r.get("teacher") or ""] = row["teachers"].get(r.get("teacher") or "", 0) + 1
        for r in c.select("teacher_classes", "select=class_id,subject,teacher_name&limit=5000") + [{"class_id": x["class_id"], "subject": x["subject"], "teacher_name": x.get("owner_name")}
                                                                                                 for x in c.select("class_subjects", "select=class_id,subject,owner_name&limit=5000")]:
            if r.get("class_id") and r.get("subject"):
                row = have.setdefault(r["class_id"], {}).setdefault(r["subject"], {"subject": r["subject"], "teachers": {}, "lessons": 0})
                if r.get("teacher_name") and not row["teachers"]:
                    row["teachers"][r["teacher_name"]] = 0
        classes = []
        for cl in overview["classes"]:
            subjects = [{"subject": v["subject"], "teacher": max(v["teachers"], key=v["teachers"].get) if v["teachers"] else "", "lessons": v["lessons"]}
                        for v in sorted(have.get(cl["id"], {}).values(), key=lambda v: v["subject"])]
            classes.append({"id": cl["id"], "name": cl["name"], "slots": len(overview["periods"]) * len(overview["days"]), "subjects": subjects})
        return {"classes": classes, "days": overview["days"], "teachers": overview["teachers"], "subjects": overview["subjects"]}

    def class_timetables_generate(self, b: dict) -> dict:
        """Makes a draft from the needs given: {"needs": [{class_id, subject, teacher, lessons}], "seed": n}. Returns the draft in the import format (`classes`), what could not be placed,
        and how many lessons each class gets. Reads the other classes' lessons (they stay as they are and count for the teachers' clashes), writes nothing."""
        c = self._ctt_admin()
        needs = (b or {}).get("needs")
        if not isinstance(needs, list) or not needs or len(needs) > 3000 or not all(isinstance(n, dict) and is_safe_id(str(n.get("class_id") or "")) for n in needs):
            raise AppError("bad_request", "Give the lessons each class needs.", status=400)
        try:
            seed = int((b or {}).get("seed") or 0)
        except (TypeError, ValueError):
            seed = 0
        ids = {str(n["class_id"]) for n in needs}
        periods = {cid: self._ctt_periods(cid) for cid in ids}
        days = list(self._need_store().load_settings().working_days)
        fixed = [r for r in c.select("class_timetable", "select=class_id,day,period,teacher,start_time,end_time&limit=20000") if r.get("class_id") not in ids and r.get("teacher")]
        made = generate(needs, periods, days, fixed, seed)
        return {"classes": {cid: rows for cid, rows in made["classes"].items()}, "placed": made["placed"],
                "unplaced": [{**u, "class_name": class_label(u["class_id"])} for u in made["unplaced"]],
                "counts": [{"class_id": cid, "class_name": class_label(cid), "lessons": len(rows)} for cid, rows in sorted(made["classes"].items(), key=lambda kv: _order(kv[0]))]}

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
                pass  # the name could not be read: the caller uses its fallback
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
        every: set[str] = set()
        collisions: list[dict] = []
        for r in sorted(rows, key=lambda x: (str(x.get("class_id")), str(x.get("day")), str(x.get("period")))):
            if (r.get("day") in days and r.get("period") in periods and is_safe_id(r.get("class_id", "")) and _ROOM.fullmatch(r["class_id"])
                    and mine & {key(p) for p in _teachers(r.get("teacher"))}):
                every.add(r["class_id"])
                kept = grid.setdefault(r["day"], {}).setdefault(r["period"], r["class_id"])
                if kept != r["class_id"]:      # the teacher's own timetable holds one class per slot: the first stays, and the collision is reported instead of dropped in silence
                    collisions.append({"day": r["day"], "period": r["period"], "class_id": kept, "class_name": class_label(kept), "other_id": r["class_id"], "other_name": class_label(r["class_id"])})
        lessons = sum(len(v) for v in grid.values())
        out = {"name": name, "matched": sorted(hit), "lessons": lessons, "classes": sorted(every, key=_order), "applied": False, "collisions": collisions[:20]}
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
