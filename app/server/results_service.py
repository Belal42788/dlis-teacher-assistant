"""Final results: the average of the weekly marks (out of 85) + the 15 marks the teacher writes at the end, per student, per subject, per trimester.

The teacher sees the numbers here and sends them to the school server. Families see nothing until the administration publishes the class
(table results_release). The certificates are made by the administration (see results_admin_service)."""
from __future__ import annotations

import urllib.parse
from datetime import date

from ..core import results as R
from ..core.errors import AppError
from .grades_service import pick_person


def _final(v):
    """The teacher's final mark: a number from 0 to 15, or None (nothing written)."""
    if v is None or str(v).strip() == "":
        return None
    try:
        x = float(str(v).replace(",", ".").strip())
    except ValueError as e:
        raise AppError("grade_out_of_range", f"The final mark must be a number from 0 to {R.FINAL_OUT_OF}.", status=400) from e
    if not 0 <= x <= R.FINAL_OUT_OF:           # also false for nan
        raise AppError("grade_out_of_range", f"The final mark must be between 0 and {R.FINAL_OUT_OF}.", status=400)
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
        rows = R.compute(weeks, names, finals, maxes, scale)
        live = R.active_parts(weeks, names, maxes)
        return {"room_id": room_id, "trimester": tri, "weeks": len(weeks), "parts": [p for p in all_parts if p["key"] in live],
                "out_of": R.AVG_OUT_OF, "final_of": R.FINAL_OUT_OF, "scale": scale, "students": rows,
                "uploaded": mine.get("uploaded", ""), "subject": self._need_store().load_settings().subject, "role": self._cloud_cfg()["role"]}

    def results_put(self, b: dict) -> dict:
        """Saves the final marks typed on the screen: {"room_id", "trimester", "finals": {name: mark or ""}}. An empty box clears the mark."""
        room, tri = str(b.get("room_id", "")), int(b.get("trimester", 0))
        self._room(room)
        valid = set(self.get_students(room)["names"])
        finals = {}
        for name, v in (b.get("finals") or {}).items():
            if name in valid and (x := _final(v)) is not None:
                finals[name] = x
        data = self._results()
        key = f"{room}|{tri}"
        data[key] = {**data.get(key, {}), "finals": finals}
        self._need_store().write_json(self._results_path(), data)
        return self.results_get(room, tri)

    def results_upload(self, b: dict) -> dict:
        """Sends this class's results (for the teacher's own subject) to the school server. Students are found by name, like the weekly marks."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        room, tri = str(b.get("room_id", "")), int(b.get("trimester", 0))
        self._room(room)
        res = self.results_get(room, tri)
        subject = res["subject"] or "Subject"
        c = self._cloud_client()
        if c.select("results_release", f"select=class_id&class_id=eq.{urllib.parse.quote(room, safe='')}&trimester=eq.{tri}"):
            raise AppError("results_released", "These results are already published to the families. Ask the administration to take them back before changing.", status=409)
        theirs = c.select("students", f"select=code,display_name&class_id=eq.{urllib.parse.quote(room, safe='')}")
        if not theirs:
            raise AppError("no_server_students", "This class is not on the school server yet. Ask the administration to prepare the parents' codes first.", status=409)
        st = self.get_students(room)
        english = [e or a for e, a in zip(st["english"], st.get("auto") or st["english"])]
        rows, gone, missing, ambiguous = [], [], [], []
        for i, s in enumerate(res["students"]):
            code, many = pick_person([(x["code"], x["display_name"]) for x in theirs], s["name"], english[i] if i < len(english) else "")
            if many:
                ambiguous.append(s["name"]); continue
            if not code:
                missing.append(s["name"]); continue
            if s["out85"] is None and s["final"] is None:
                gone.append(code); continue
            rows.append({"student_code": code, "trimester": tri, "subject": subject, "avg_score": s["out85"], "final_score": s["final"]})
        q = urllib.parse.quote
        for code in gone:                      # nothing to show for this student any more
            c.delete("results", f"student_code=eq.{q(code, safe='')}&trimester=eq.{tri}&subject=eq.{q(subject, safe='')}")
        if rows:
            c.upsert("results", rows, "student_code,trimester,subject")
        data = self._results()
        key = f"{room}|{tri}"
        if rows or gone:
            data[key] = {**data.get(key, {}), "uploaded": date.today().isoformat()}
            self._need_store().write_json(self._results_path(), data)
        return {"sent": len(rows), "missing": missing, "ambiguous": ambiguous, "subject": subject}
