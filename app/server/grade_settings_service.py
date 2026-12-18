"""The school's grade settings: period length, textbook, LMS stage name and age band, written once by the administration (or IT) and taken by every connected teacher.
A teacher who works alone keeps typing his own (Classes page). Subject «» (empty) means every subject; a row for one subject is put on top of it for a teacher of that subject (a box it leaves empty keeps the «all subjects» value)."""
from __future__ import annotations

import urllib.parse

from ..core.errors import AppError
from ..core.models import AgeBand, Settings
from ..core.presets import GRADE_PRESETS

_q = urllib.parse.quote
_BANDS = {b.value for b in AgeBand}


def _clean(s, n) -> str:
    return " ".join(str(s or "").split())[:n]


class GradeSettingsMixin:
    # ------------------------------------------------------------------ the administration writes them
    def admin_grade_settings(self) -> dict:
        c = self._ap()
        rows = self._ap_select(c, "grade_settings", "select=grade_id,subject,period_minutes,textbook,lms_stage_name,age_band&order=grade_id,subject&limit=1000")
        return {"rows": rows, "grades": [{"id": g["id"], "name": g["name"], "name_ar": g["name_ar"], "age_band": g["age_band"]} for g in GRADE_PRESETS], "bands": sorted(_BANDS)}

    def admin_grade_setting_save(self, b: dict) -> dict:
        """Adds or changes the row of one grade (and subject); with «delete» removes it."""
        c = self._ap()
        b = b or {}
        gid = str(b.get("grade_id") or "")
        if gid not in {g["id"] for g in GRADE_PRESETS}:
            raise AppError("bad_request", "Choose a grade.", status=400)
        subject = _clean(b.get("subject"), 60)
        key = f"grade_id=eq.{_q(gid, safe='')}&subject=eq.{_q(subject, safe='')}"
        if b.get("delete"):
            c.delete("grade_settings", key)
            return {"deleted": True}
        row: dict = {"grade_id": gid, "subject": subject, "textbook": _clean(b.get("textbook"), 120), "lms_stage_name": _clean(b.get("lms_stage_name"), 80)}
        mins = b.get("period_minutes")
        if mins in (None, ""):
            row["period_minutes"] = None
        else:
            try:
                row["period_minutes"] = int(mins)
            except (TypeError, ValueError):
                raise AppError("bad_request", "The lesson length must be a number of minutes.", status=400) from None
            if not 5 <= row["period_minutes"] <= 240:
                raise AppError("bad_request", "The lesson length must be between 5 and 240 minutes.", status=400)
        band = str(b.get("age_band") or "")
        if band and band not in _BANDS:
            raise AppError("bad_request", "Unknown age band.", status=400)
        row["age_band"] = band or None
        try:
            c.upsert("grade_settings", [row], "grade_id,subject")
        except AppError as e:
            raise self._ap_old_server(e) from e
        return {"saved": True}

    # ------------------------------------------------------------------ the school's name and working days (two rows of school_settings)
    def school_basics_push(self, data: dict) -> bool:
        """The administration saved its own settings while connected: the school's name and working days go to the server, so every connected teacher has the same. False when it could not be sent."""
        cfg = self._cloud_cfg()
        if cfg.get("role") != "admin" or not (cfg.get("url") and cfg.get("key") and cfg.get("mode") == "online"):
            return True
        rows = [{"key": k, "value": data[k]} for k in ("school_name", "working_days") if k in data]
        if not rows:
            return True
        try:
            self._cloud_client().upsert("school_settings", rows, "key")
            return True
        except AppError:
            return False

    def _school_basics_pull(self) -> bool:
        """Takes the school's name and working days into this computer's settings (a connected teacher). Returns whether anything changed."""
        try:
            rows = self._cloud_client().select("school_settings", "select=key,value&key=in.(school_name,working_days)")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
            return False
        got = {r["key"]: r["value"] for r in rows}
        store = self._need_store()
        cur = store.load_settings().model_dump(mode="json")
        patch = {}
        name = " ".join(str(got.get("school_name") or "").split())[:120]
        if name:
            patch["school_name"] = name
        days = got.get("working_days")
        if isinstance(days, list) and days and all(isinstance(d, str) for d in days):
            patch["working_days"] = days
        patch = {k: v for k, v in patch.items() if cur.get(k) != v}
        if patch:
            cur.update(patch)
            try:
                store.save_settings(Settings.model_validate(cur))
            except Exception:                                  # a day the app does not know: the school's value is not used
                return False
        return bool(patch)

    # ------------------------------------------------------------------ a connected teacher takes them
    def grade_settings_from_school(self) -> dict:
        """Puts the school's settings on the grades of THIS teacher's classes. Only for a teacher working with a school; fields the school left empty are not touched.
        A school server that does not have the table yet (older schema.sql) simply gives nothing."""
        cfg = self._cloud_cfg()
        if cfg.get("role") != "teacher" or not self.school_managed():
            return {"grades": 0}
        school = self._school_basics_pull()
        try:
            rows = self._cloud_client().select("grade_settings", "select=grade_id,subject,period_minutes,textbook,lms_stage_name,age_band&limit=1000")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
            return {"grades": 0, "school": school}
        store = self._need_store()
        mine = " ".join(str(store.load_settings().subject or "").split()).casefold()
        by_grade: dict[str, dict[str, dict]] = {}
        for r in rows:
            by_grade.setdefault(r["grade_id"], {})[" ".join(str(r.get("subject") or "").split()).casefold()] = r
        s = store.load_structure()
        changed = 0
        for g in s.grades:
            opts = by_grade.get(g.id) or {}
            rows_for_me = [r for r in (opts.get(""), opts.get(mine) if mine else None) if r]      # «all subjects» first, then his subject on top of it
            if not rows_for_me:
                continue
            st = g.settings
            before = (st.period_minutes, st.textbook, st.lms_stage_name, st.age_band)
            for row in rows_for_me:
                if row.get("period_minutes"):
                    st.period_minutes = int(row["period_minutes"])
                if row.get("textbook"):
                    st.textbook = row["textbook"]
                if row.get("lms_stage_name"):
                    st.lms_stage_name = row["lms_stage_name"]
                if row.get("age_band") in _BANDS:
                    st.age_band = AgeBand(row["age_band"])
            changed += before != (st.period_minutes, st.textbook, st.lms_stage_name, st.age_band)
        if changed:
            store.save_structure(s)
        return {"grades": changed, "school": school}
