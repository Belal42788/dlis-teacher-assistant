"""Weekly marks: typed on screen (or taken from an LMS file), kept on this computer, and sent to the parents' portal on request.

One sheet = one class, one trimester, one week. The five parts follow the school's grading sheet (see documents.GRADE_TOTALS); their marks can be changed and the teacher can add more (core/gradeparts.py).
Absent students have no marks (their rows stay empty and are removed from the portal)."""
from __future__ import annotations

import base64
import csv
import io
import re
import threading
import urllib.parse
from datetime import date

from ..core import gradeparts as GP
from ..core.cloud import upsert_by_student
from ..core.errors import AppError
from ..core.upload_check import check_document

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


def _table(filename: str, data: bytes) -> list[list[str]]:
    low = (filename or "").lower()
    if low.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as e:
            raise AppError("file_unreadable", f"Could not read the Excel file: {e}", status=400) from e
        return [["" if c is None else str(c).strip() for c in r] for r in wb.worksheets[0].iter_rows(values_only=True)]
    text = None
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            text = data.decode(enc); break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise AppError("file_unreadable", "Could not read the file.", status=400)
    try:
        dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]


def _num(v):
    try:
        x = float(str(v).replace(",", ".").strip())
    except (ValueError, TypeError):
        return None
    if x != x:                                   # "nan" is not a number
        return None
    if x in (float("inf"), float("-inf")):       # "inf" / "1e999" are numbers far outside any range: the range check says so, nothing crashes
        return 1e18 if x > 0 else -1e18
    return int(x) if x == int(x) else round(x, 2)


_GRADES_FILE_LOCK = threading.RLock()     # read the grades file, change one sheet, write it back: nobody else may write in between (a send to the portal is slow and runs outside the other lock)

class GradesMixin:
    def _grades_path(self):
        return self._need_store().root / "grades.json"

    def _grades(self) -> dict:
        return self._need_store().read_json(self._grades_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}

    def _parts_path(self):
        return self._need_store().root / "grade_parts.json"

    def _parts(self) -> list[dict]:
        """The parts of the weekly sheet: the school's five plus the teacher's own, with their marks."""
        if self.school_managed():                  # a teacher with a school uses the school's parts (a part he added himself earlier stops counting)
            return GP.default_parts()
        raw = self._need_store().read_json(self._parts_path(), None, check=lambda x: isinstance(x, list) or (_ for _ in ()).throw(ValueError("bad")))
        try:
            return GP.clean_parts(raw) if raw else GP.default_parts()
        except AppError:
            return GP.default_parts()          # a damaged file never stops the sheet from opening

    def grade_parts_put(self, b: dict) -> dict:
        """Saves the parts typed in the settings box. A mark already written must still fit: a part cannot be made smaller than the biggest mark in it.
        A part that is taken away while weeks already have marks in it is only taken away after the teacher confirms ("confirm_drop"): those marks stop counting."""
        self.need_free_hand()
        old = self._parts()
        new = GP.clean_parts(b.get("parts"), old)
        biggest: dict[str, float] = {}
        written: dict[str, int] = {}
        for sheet in self._grades().values():
            for marks in (sheet.get("marks") or {}).values():
                for k, v in marks.items():
                    if k != "lms":
                        biggest[k] = max(biggest.get(k, 0), v)
                        written[k] = written.get(k, 0) + 1
        for p in new:
            if biggest.get(p["key"], 0) > p["max"]:
                raise AppError("part_has_bigger_marks", f"{p['label']}: a mark of {biggest[p['key']]} is already written, so this part cannot be less than that.", status=409)
        kept = {p["key"] for p in new}
        dropped = [{"key": p["key"], "label": p["label"], "marks": written[p["key"]]} for p in old if p["key"] not in kept and written.get(p["key"])]
        if dropped and not b.get("confirm_drop"):
            raise AppError("part_has_marks", "Some parts you took away already have marks.", status=409, parts=dropped)
        self._need_store().write_json(self._parts_path(), new)
        return {"parts": new}

    @staticmethod
    def _gkey(room, tri, week) -> str:
        return f"{room}|{int(tri)}|{int(week)}"

    def grades_get(self, room_id: str, tri: int, week: int) -> dict:
        self._room(room_id)
        got = self.get_students(room_id)
        names = got["names"]
        shown = [e or a for e, a in zip(got["english"], got["auto"])]      # the English spelling (the teacher's own, else the automatic one) for the English screen
        cur = self._grades().get(self._gkey(room_id, tri, week), {})
        marks, absent = cur.get("marks", {}), set(cur.get("absent", []))
        return {"room_id": room_id, "trimester": tri, "week": week,
                "parts": self._parts(),
                "students": [{"name": n, "en": shown[i], "absent": n in absent, "marks": marks.get(n, {})} for i, n in enumerate(names)],
                "lms_max": cur.get("lms_max") or 0, "uploaded": cur.get("uploaded", ""),
                "role": self._cloud_cfg()["role"]}

    def grades_put(self, b: dict) -> dict:
        room, tri, week = str(b.get("room_id", "")), int(b.get("trimester", 0)), int(b.get("week", 1))
        self._room(room)
        valid = set(self.get_students(room)["names"])
        lms_max = _num(b.get("lms_max")) or 0
        if lms_max < 0 or lms_max > GP.MAX_MARK:
            raise AppError("grade_out_of_range", f"The LMS maximum must be between 0 and {GP.MAX_MARK}.", status=400)
        marks, absent = {}, []
        parts = self._parts()
        for r in b.get("rows") or []:
            name = str(r.get("name", ""))
            if name not in valid:
                continue
            if r.get("absent"):
                absent.append(name)                               # the absence is recorded and the marks typed for this student are kept (they count everywhere)
            keep = {}
            for p in parts:
                k = p["key"]
                v = _num((r.get("marks") or {}).get(k))
                if v is None:
                    continue
                if v < 0 or v > p["max"]:
                    raise AppError("grade_out_of_range", f"{name}: {p['label']} must be between 0 and {p['max']}.", status=400)
                keep[k] = v
            v = _num((r.get("marks") or {}).get("lms"))
            if v is not None:
                top = lms_max or GP.MAX_MARK                  # with no maximum typed, no mark may still pass the biggest mark the sheet knows
                if v < 0 or v > top:
                    raise AppError("grade_out_of_range", f"{name}: the LMS grade must be between 0 and {top:g}.", status=400)
                keep["lms"] = v
            if keep:
                marks[name] = keep
        with _GRADES_FILE_LOCK:
            data = self._grades()
            key = self._gkey(room, tri, week)
            data[key] = {"absent": absent, "marks": marks, "lms_max": lms_max, "uploaded": data.get(key, {}).get("uploaded", "")}
            self._need_store().write_json(self._grades_path(), data)
        return self.grades_get(room, tri, week)

    def grades_import(self, b: dict) -> dict:
        """An LMS grade file (Excel or CSV with a name column and a grade column): the grades are matched to the class list by name."""
        room, tri, week = str(b.get("room_id", "")), int(b.get("trimester", 0)), int(b.get("week", 1))
        self._room(room)
        try:
            raw = base64.b64decode(b.get("data_b64") or "")
        except ValueError as e:
            raise AppError("file_unreadable", status=400) from e
        check_document(str(b.get("filename", "")), raw)
        rows = [r for r in _table(str(b.get("filename", "")), raw) if any(c for c in r)]
        if len(rows) < 2:
            raise AppError("file_unreadable", "The file has no rows.", status=400)
        head = rows[0]
        name_c = next((i for i, c in enumerate(head) if re.search(r"name|student|اسم|الطالب|طالب", c, re.I)), None)
        grade_c = next((i for i, c in enumerate(head) if re.search(r"grade|score|mark|total|point|درج|المجموع|النتيجة", c, re.I)), None)
        body = rows[1:]
        if grade_c is None:
            width = max(len(r) for r in body)
            grade_c = next((i for i in range(width - 1, -1, -1) if sum(_num(r[i]) is not None for r in body if i < len(r)) >= max(1, len(body) // 2)), None)
        if name_c is None:
            width = max(len(r) for r in body)
            name_c = next((i for i in range(width) if i != grade_c and sum(bool(r[i].strip()) and _num(r[i]) is None for r in body if i < len(r)) >= max(1, len(body) // 2)), None)
        if name_c is None or grade_c is None:
            raise AppError("columns_not_found", "Could not find a student-name column and a grade column.", status=400)
        mx = _num(b.get("max"))
        if mx and mx > GP.MAX_MARK:
            raise AppError("grade_out_of_range", f"The maximum must be at most {GP.MAX_MARK}.", status=400)
        if not mx:
            m = re.search(r"[(/]\s*(\d+(?:\.\d+)?)\s*\)?\s*$", head[grade_c]) or re.search(r"(\d+(?:\.\d+)?)", head[grade_c])
            mx = _num(m.group(1)) if m else 0
            if mx and mx > GP.MAX_MARK:
                mx = 0                                                    # a number in the heading that cannot be a maximum (a year, a code): not taken as one
        st = self.get_students(room)
        names, english = st["names"], [e or a for e, a in zip(st["english"], st.get("auto") or st["english"])]
        data = self._grades()
        key = self._gkey(room, tri, week)
        sheet = data.get(key) or {"absent": [], "marks": {}, "lms_max": 0, "uploaded": ""}
        done, unmatched, ambiguous, invalid = 0, [], [], []
        for r in body:
            if name_c >= len(r) or grade_c >= len(r) or not r[name_c].strip():
                continue
            score = _num(r[grade_c])
            if score is None:
                continue
            if score < 0 or score > (mx or GP.MAX_MARK):                # a grade outside 0..max is a mistake in the file: it is reported, never stored
                invalid.append(r[name_c].strip()); continue
            i, many = pick_person([(k, n) for k, n in enumerate(names)] + [(k, english[k]) for k in range(len(names)) if k < len(english) and english[k]], r[name_c])
            if many:
                ambiguous.append(r[name_c].strip()); continue
            if i is None:
                unmatched.append(r[name_c].strip()); continue
            sheet["marks"].setdefault(names[i], {})["lms"] = score
            done += 1
        if done:
            sheet["lms_max"] = mx or sheet.get("lms_max") or 0
            data[key] = sheet
            self._need_store().write_json(self._grades_path(), data)
        return {**self.grades_get(room, tri, week), "imported": done, "unmatched": unmatched, "ambiguous": ambiguous, "invalid": invalid}

    def _missing_students_error(self, c, room: str) -> AppError:
        """The server shows a teacher the students of the classes the teacher is linked to, so an empty answer has two causes: the class is not on the server,
        or this teacher is not linked to it yet. Say which one, because the fix is different."""
        cfg = self._cloud_cfg()
        if cfg.get("role") == "teacher" and cfg.get("uid"):
            try:
                linked = c.select("teacher_classes", f"select=class_id&teacher_id=eq.{cfg['uid']}&class_id=eq.{urllib.parse.quote(room, safe='')}")
            except AppError:
                linked = [1]                                          # cannot tell: keep the general message
            if not linked:
                return AppError("class_not_linked", "You are not linked to this class on the school server yet. Open Timetable and press «Take my timetable from the school», or ask the administration to add you to the class.", status=409)
        return AppError("no_server_students", "This class is not on the school server yet. Ask the administration to prepare the parents' codes first.", status=409)

    def grades_upload(self, b: dict) -> dict:
        """Send this sheet to the parents' portal. Students are found on the school server by name (the administration made their codes)."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        room, tri, week = str(b.get("room_id", "")), int(b.get("trimester", 0)), int(b.get("week", 1))
        self._room(room)
        sheet = self.grades_get(room, tri, week)
        if not sheet["students"]:                                 # nothing to send: say so, never report a send of 0 rows as done
            raise AppError("no_students", "This class has no students here yet. Add them (or take them from the school in Classes) before sending marks.", status=409)
        subject = self._need_store().load_settings().subject or "Subject"
        c = self._cloud_client()
        theirs = c.select("students", f"select=code,display_name&class_id=eq.{room}")
        if not theirs:
            raise self._missing_students_error(c, room)
        st = self.get_students(room)
        english = [e or a for e, a in zip(st["english"], st.get("auto") or st["english"])]
        rows, gone, missing, ambiguous, kept, name_of = [], [], [], [], {}, {}
        for i, s in enumerate(sheet["students"]):
            code, many = pick_person([(x["code"], x["display_name"]) for x in theirs], s["name"], english[i] if i < len(english) else "")
            if many:
                ambiguous.append(s["name"]); continue             # two students on the server fit: nothing is sent for this one
            if not code:
                missing.append(s["name"]); continue
            if not s["marks"]:
                gone.append(code); continue                       # nothing marked: nothing shows for the week (an absent student with marks is sent like the others)
            mine = []
            for p in sheet["parts"]:
                if p["key"] in s["marks"]:
                    mine.append({"student_code": code, "trimester": tri, "week": week, "subject": subject, "item": p["label"], "score": s["marks"][p["key"]], "max_score": p["max"]})
            if "lms" in s["marks"]:
                mine.append({"student_code": code, "trimester": tri, "week": week, "subject": subject, "item": "Total", "score": s["marks"]["lms"], "max_score": sheet["lms_max"] or None})
            if not mine:                                          # the only marks left belong to a part that was deleted: nothing to show, and an empty "item not in ()" filter would be refused by the server
                gone.append(code); continue
            rows += mine
            name_of[code] = s["name"]
            kept.setdefault(tuple(sorted(r["item"] for r in mine)), []).append(code)
        q = urllib.parse.quote
        refused_codes: set = set()
        if rows:                                                  # first what is added (it can be sent again safely), then what must disappear
            refused_codes = set(upsert_by_student(c, "grades", rows, "student_code,trimester,week,subject,item"))    # a refused child is named, the rest of the class still goes
            rows = [r for r in rows if r["student_code"] not in refused_codes]
            kept = {k: [x for x in v if x not in refused_codes] for k, v in kept.items()}
        for code in gone:        # a student with nothing marked shows nothing for that week
            c.delete("grades", f"student_code=eq.{q(code, safe='')}&trimester=eq.{tri}&week=eq.{week}&subject=eq.{q(subject, safe='')}")
        for items, codes in kept.items():       # a mark the teacher cleared must disappear from the portal too: students with the same items share one delete
            have = q(",".join('"' + i + '"' for i in items), safe='(),"')
            who = ",".join(q(x, safe="") for x in codes)
            c.delete("grades", f"student_code=in.({who})&trimester=eq.{tri}&week=eq.{week}&subject=eq.{q(subject, safe='')}&item=not.in.({have})")
        with _GRADES_FILE_LOCK:                   # read again only now, after the slow network part, and write at once
            data = self._grades()
            key = self._gkey(room, tri, week)
            if key in data and (rows or gone):    # a sheet nobody received is not "uploaded"
                data[key]["uploaded"] = date.today().isoformat()
                self._need_store().write_json(self._grades_path(), data)
        return {"sent": len({r["student_code"] for r in rows}), "rows": len(rows), "missing": missing, "ambiguous": ambiguous, "refused": [name_of.get(x, x) for x in sorted(refused_codes)]}


# ---------------------------------------------------------------- class overview (marks + lesson log)
ATTENTION_PCT, ATTENTION_ABSENT = 60, 2


def _pct(marks: dict, lms_max, maxes: dict) -> float | None:
    """A student's week as a percentage of the parts that were marked (or of the LMS grade when only that exists)."""
    got = sum(marks[k] for k in maxes if k in marks)
    out = sum(maxes[k] for k in maxes if k in marks)
    if out:
        return got / out * 100
    if "lms" in marks and lms_max:
        return marks["lms"] / lms_max * 100
    return None


class InsightsMixin:
    def insights_get(self, room_id: str, tri: int) -> dict:
        room = self._room(room_id)
        names = self.get_students(room_id)["names"]
        sheets = {int(k.split("|")[2]): v for k, v in self._grades().items() if k.startswith(f"{room_id}|{int(tri)}|")}
        maxes = {x["key"]: x["max"] for x in self._parts()}
        weeks, per = [], {n: {"pcts": [], "absent": 0, "last": None} for n in names}
        for w in sorted(sheets):
            sh = sheets[w]
            pcts = []
            for n in names:
                if n in sh.get("absent", []):
                    per[n]["absent"] += 1                       # counted as an absence, and the marks that were typed still count in the average
                p = _pct(sh.get("marks", {}).get(n, {}), sh.get("lms_max"), maxes)
                if p is not None:
                    pcts.append(p); per[n]["pcts"].append(p); per[n]["last"] = round(p)
            weeks.append({"week": w, "avg": round(sum(pcts) / len(pcts)) if pcts else None, "marked": len(pcts), "absent": len(sh.get("absent", []))})
        rows = []
        for n in names:
            p = per[n]["pcts"]
            avg = round(sum(p) / len(p)) if p else None
            rows.append({"name": n, "avg": avg, "absent": per[n]["absent"], "last": per[n]["last"],
                         "attention": (avg is not None and avg < ATTENTION_PCT) or per[n]["absent"] >= ATTENTION_ABSENT})
        allp = [x for v in per.values() for x in v["pcts"]]
        cal = self._calendar_service()
        try:
            ws = cal.trimester_weeks(int(tri))
            lo, hi = ws[0]["start"], ws[-1]["end"]
        except (IndexError, KeyError):
            lo, hi = "0000-00-00", "9999-99-99"
        entries = sorted((e for e in self._log_data()["entries"] if e["room_id"] == room_id and lo <= e["date"] <= hi), key=lambda e: e["date"])
        return {"room_id": room_id, "room": room.name, "trimester": tri, "students": len(names), "avg": round(sum(allp) / len(allp)) if allp else None,
                "weeks": weeks, "rows": rows, "attention_pct": ATTENTION_PCT, "attention_absent": ATTENTION_ABSENT,
                "lessons": len(entries), "last_topic": entries[-1].get("topic", "") if entries else "", "last_date": entries[-1]["date"] if entries else "",
                "absences": sum(w["absent"] for w in weeks)}
