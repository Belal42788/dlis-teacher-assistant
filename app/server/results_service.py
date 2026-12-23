"""Final results: the term work (the average of the weekly marks) + the final exam mark the teacher writes at the end, per student, per subject, per trimester.
The maximums come from app/core/school_config.py (the school's, or the subject's own).

The teacher sees the numbers here and sends them to the school server. Families see nothing until the administration publishes the class
(table results_release). The certificates are made by the administration (see results_admin_service)."""
from __future__ import annotations

import urllib.parse
from datetime import date

from ..core import results as R
from ..core.cloud import upsert_by_student
from ..core.errors import AppError
from .grades_service import pick_person


def _final(v, top: float):
    """The teacher's final mark: a number from 0 to `top`, or None (nothing written)."""
    if v is None or str(v).strip() == "":
        return None
    try:
        x = float(str(v).replace(",", ".").strip())
    except ValueError as e:
        raise AppError("grade_out_of_range", f"The final mark must be a number from 0 to {top:g}.", status=400) from e
    if not 0 <= x <= top:                      # also false for nan
        raise AppError("grade_out_of_range", f"The final mark must be between 0 and {top:g}.", status=400)
    return int(x) if x == int(x) else round(x, 2)


class ResultsMixin:
    def _results_path(self):
        return self._need_store().root / "results.json"

    def _results(self) -> dict:
        return self._need_store().read_json(self._results_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}

    def _grade_scale(self) -> list:
        """The labels (Excellent, Very good...) set by the administration on the school server; the last copy seen is kept here so it works offline."""
        data = self._results()
        try:
            if self._cloud_cfg()["role"]:
                rows = self._cloud_client().select("school_settings", "select=value&key=eq.grade_scale")
                if rows:
                    data["scale"] = R.clean_scale(rows[0].get("value"))
                    self._need_store().write_json(self._results_path(), data)
        except AppError:
            pass                                      # offline or the server is not updated: the last copy (or the default) is used
        return R.clean_scale(data.get("scale"))

    def _trimester_weeks(self, room: str, tri: int) -> list[dict]:
        sheets = self._grades()
        return [v for k, v in sheets.items() if k.startswith(f"{room}|{int(tri)}|")]

    def results_get(self, room_id: str, tri: int) -> dict:
        self._room(room_id)
        tri = int(tri)
        names = self.get_students(room_id)["names"]
        mine = self._results().get(f"{room_id}|{tri}", {})
        finals = mine.get("finals", {})
        weeks = self._trimester_weeks(room_id, tri)
        scale = self._grade_scale()
        all_parts = self._parts()
        maxes = {p["key"]: p["max"] for p in all_parts}
        subject = self._need_store().load_settings().subject
        term_cap, final_of = R.limits(subject)
        rows = R.compute(weeks, names, finals, maxes, scale, term_cap, final_of)
        live = R.active_parts(weeks, names, maxes)
        term_of = rows[0]["term_max"] if rows else (term_cap or (sum(live.values()) if live else None))
        return {"room_id": room_id, "trimester": tri, "weeks": len(weeks), "parts": [p for p in all_parts if p["key"] in live],
                "term_of": term_of, "final_of": final_of, "total_of": round(term_of + final_of, 2) if term_of else None, "scale": scale, "students": rows,
                "uploaded": mine.get("uploaded", ""), "subject": subject, "role": self._cloud_cfg()["role"]}

    def results_put(self, b: dict) -> dict:
        """Saves the final marks typed on the screen: {"room_id", "trimester", "finals": {name: mark or ""}}. An empty box clears the mark."""
        room, tri = str(b.get("room_id", "")), int(b.get("trimester", 0))
        self._room(room)
        valid = set(self.get_students(room)["names"])
        finals = {}
        top = R.limits(self._need_store().load_settings().subject)[1]
        for name, v in (b.get("finals") or {}).items():
            if name in valid and (x := _final(v, top)) is not None:
                finals[name] = x
        data = self._results()
        key = f"{room}|{tri}"
        data[key] = {**data.get(key, {}), "finals": finals}
        self._need_store().write_json(self._results_path(), data)
        return self.results_get(room, tri)

    @staticmethod
    def _server_subject(c, room: str, typed: str) -> str:
        """The course is stored by its name. A teacher who types it slightly differently (case, spaces, the Arabic name) must land on the SAME course
        the administration wrote in the class timetable, or the family sees it twice."""
        typed = " ".join(str(typed or "").split())
        try:
            rows = c.select("class_timetable", f"select=subject&class_id=eq.{urllib.parse.quote(room, safe='')}&limit=500")
        except AppError:
            return typed                                  # an older server without that table: keep what was typed
        want = R.subject_key(typed)
        for r in rows:
            name = " ".join(str(r.get("subject", "")).split())
            if name and R.subject_key(name) == want:
                return name
        return typed

    @staticmethod
    def _part_breakdown(parts: list[dict], row: dict) -> list[dict]:
        """What the certificate prints in the part columns: [{"k", "ar", "en", "v" (the student's average in the part or None), "m" (the part's mark)}]."""
        return [{"k": p["key"], "ar": p.get("label_ar") or p["label"], "en": p["label"], "v": None if row["parts"].get(p["key"]) is None else round(row["parts"][p["key"]], 2), "m": p["max"]}
                for p in parts]

    @staticmethod
    def _chunks(codes: list, n: int = 50):
        for i in range(0, len(codes), n):
            yield ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + n])

    def results_upload(self, b: dict) -> dict:
        """Sends this class's results (for the teacher's own subject) to the school server. Students are found by name, like the weekly marks."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        room, tri = str(b.get("room_id", "")), int(b.get("trimester", 0))
        self._room(room)
        res = self.results_get(room, tri)
        c = self._cloud_client()
        subject = self._server_subject(c, room, res["subject"] or "Subject")
        theirs = c.select("students", f"select=code,display_name&class_id=eq.{urllib.parse.quote(room, safe='')}")
        if c.select("results_release", f"select=class_id&class_id=eq.{urllib.parse.quote(room, safe='')}&trimester=eq.{tri}"):
            # published: say exactly why this subject cannot go. A subject that was never sent is blocked too (the server keeps a published class closed), but the teacher is told what to do about it.
            sent_before = False
            for part in self._chunks([x["code"] for x in theirs]):
                if c.select("results", f"select=student_code&trimester=eq.{tri}&subject=eq.{urllib.parse.quote(subject, safe='')}&student_code=in.({part})&limit=1"):
                    sent_before = True; break
            if sent_before:
                raise AppError("results_released", "These results are already published to the families. Ask the administration to take them back before changing.", status=409)
            raise AppError("results_released_new", "The administration already published this class's results, and your subject was not sent before that, so it cannot be added now. Ask the administration to take the publishing back, send your subject, then ask them to publish again.", status=409)
        if not theirs:
            raise self._missing_students_error(c, room)
        st = self.get_students(room)
        english = [e or a for e, a in zip(st["english"], st.get("auto") or st["english"])]
        rows, gone, missing, ambiguous, no_average, names_by_code = [], [], [], [], [], {}
        for i, s in enumerate(res["students"]):
            code, many = pick_person([(x["code"], x["display_name"]) for x in theirs], s["name"], english[i] if i < len(english) else "")
            if many:
                ambiguous.append(s["name"]); continue
            if not code:
                missing.append(s["name"]); continue
            if s["term"] is None and s["final"] is None:
                gone.append(code); continue
            if s["term"] is None:
                no_average.append(s["name"])             # a final mark but no weekly marks at all: the total can never be worked out, say so
            names_by_code[code] = s["name"]
            rows.append({"student_code": code, "trimester": tri, "subject": subject, "avg_score": s["term"], "final_score": s["final"],
                         "avg_max": s["term_max"] or res["term_of"] or 1, "final_max": s["final_max"], "parts": self._part_breakdown(res["parts"], s)})
        # what THIS account already sent for the class and term: a copy under another name, and students who are no longer in the list
        uid = c.uid() if hasattr(c, "uid") else ""
        mine = []
        if uid:
            for part in self._chunks([x["code"] for x in theirs]):
                mine += c.select("results", f"select=student_code,subject&trimester=eq.{tri}&teacher_id=eq.{urllib.parse.quote(uid, safe='')}&student_code=in.({part})&limit=2000")
        known = {r["student_code"] for r in rows} | set(gone)
        names = {x["code"]: x["display_name"] for x in theirs}
        also = sorted({m["subject"] for m in mine if m["subject"] != subject})
        orphans = [{"code": m["student_code"], "name": names.get(m["student_code"], m["student_code"])} for m in mine if m["subject"] == subject and m["student_code"] not in known]
        q = urllib.parse.quote
        refused: list = []
        try:
            if rows:
                try:
                    refused_codes = set(upsert_by_student(c, "results", rows, "student_code,trimester,subject"))      # a refused child is named, the rest of the class still goes
                except AppError as e:
                    if e.details.get("http") == 400 and e.details.get("server_code") in ("PGRST204", "42703"):
                        raise AppError("server_not_updated", "The school server is not updated for the new marks yet. Ask the administration.", status=409) from e
                    raise
                if len(refused_codes) == len({r["student_code"] for r in rows}):          # nothing went in at all: the whole subject belongs to somebody else
                    raise AppError("results_not_yours", "The server refused these results. Another teacher may already have sent this subject for this class: ask the administration.", status=409)
                refused = [names_by_code.get(x, x) for x in sorted(refused_codes)]
                rows = [r for r in rows if r["student_code"] not in refused_codes]
            for code in gone:                      # nothing to show for this student any more
                c.delete("results", f"student_code=eq.{q(code, safe='')}&trimester=eq.{tri}&subject=eq.{q(subject, safe='')}")
        except AppError as e:
            if e.details.get("http") == 403:
                raise AppError("results_not_yours", "The server refused these results. Another teacher may already have sent this subject for this class: ask the administration.", status=409) from e
            raise
        data = self._results()
        key = f"{room}|{tri}"
        if rows or gone:
            data[key] = {**data.get(key, {}), "uploaded": date.today().isoformat()}
            self._need_store().write_json(self._results_path(), data)
        return {"sent": len(rows), "missing": missing, "ambiguous": ambiguous, "subject": subject, "also_sent_as": also, "orphans": orphans[:50], "no_average": no_average, "refused": refused}

    def results_remove(self, b: dict) -> dict:
        """Takes results off the school server on purpose: an old copy of the subject under another name, or students who left the class.
        {"room_id", "trimester", "subject", "codes": [optional list]}. A teacher removes only what they sent; the administration can remove any."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        room, tri = str(b.get("room_id", "")), int(b.get("trimester", 0))
        subject = " ".join(str(b.get("subject", "")).split())
        if not room or not subject:
            raise AppError("bad_value", "Choose the class and the subject.", status=400)
        c = self._cloud_client()
        q = urllib.parse.quote
        if cfg["role"] != "admin" and c.select("results_release", f"select=class_id&class_id=eq.{q(room, safe='')}&trimester=eq.{tri}"):
            raise AppError("results_released", "These results are already published to the families. Ask the administration to take them back before changing.", status=409)
        codes = [x["code"] for x in c.select("students", f"select=code&class_id=eq.{q(room, safe='')}&limit=2000")]
        want = {str(x) for x in (b.get("codes") or [])}
        if want:
            codes = [x for x in codes if x in want]           # only students of this class, whatever was asked
        own = ""
        if cfg["role"] != "admin":
            uid = c.uid() if hasattr(c, "uid") else ""
            if not uid:
                raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
            own = f"&teacher_id=eq.{q(uid, safe='')}"
        for part in self._chunks(codes):
            c.delete("results", f"student_code=in.({part})&trimester=eq.{tri}&subject=eq.{q(subject, safe='')}{own}")
        return {"removed": len(codes)}
