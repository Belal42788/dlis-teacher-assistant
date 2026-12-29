"""The school's grade settings: period length, textbook, LMS stage name and age band, written once by the administration (or IT) and taken by every connected teacher.
A teacher who works alone keeps typing his own (Classes page). Subject «» (empty) means every subject; a row for one subject is put on top of it for a teacher of that subject (a box it leaves empty keeps the «all subjects» value)."""
from __future__ import annotations

import urllib.parse

from ..core import paths
from ..core.errors import AppError
from ..core.ordering import natural_key
from ..core import school_config as SC
from ..core.models import AgeBand, Settings
from ..core.presets import GRADE_PRESET_BY_ID, GRADE_PRESETS

_q = urllib.parse.quote
_BANDS = {b.value for b in AgeBand}


def _clean(s, n) -> str:
    return " ".join(str(s or "").split())[:n]


class GradeSettingsMixin:
    # ------------------------------------------------------------------ the administration writes them
    def admin_grade_settings(self) -> dict:
        c = self._ap()
        rows = sorted(self._ap_select(c, "grade_settings", "select=grade_id,subject,period_minutes,textbook,lms_stage_name,age_band&limit=1000"),
                      key=lambda r: (GRADE_PRESET_BY_ID.get(r["grade_id"], {}).get("order", 99), natural_key(r["subject"])))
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

    # ------------------------------------------------------------------ the school's marks (parts of the weekly sheet, term and final maximum, subjects with their own)
    def _numbers_path(self):
        return self._need_store().root / "school_numbers.json"

    def school_numbers_apply(self) -> None:
        """Puts in force the marks this computer should use: the school's (the last copy taken from the school server, kept in the data folder) for the administration and for a
        teacher connected to a school; the ones written in school_config for everybody else. Never raises: a damaged copy means the program's own numbers."""
        try:
            cfg = self._cloud_cfg()
            if self.store and (cfg.get("role") == "admin" or self.school_managed()):
                raw = self.store.read_json(self._numbers_path(), None)
                if raw:
                    SC.apply_setup(SC.clean_setup(raw))
                    return
        except Exception as e:                                      # a damaged copy or a cloud setting that cannot be read: the program's own numbers
            paths.note_problem("grade_settings.load", e)
        SC.apply_setup(None)

    def _school_numbers_pull(self) -> bool:
        """A connected teacher takes the administration's marks (or goes back to the program's own when the administration has none). Returns whether they changed."""
        before = SC.current_setup()
        try:
            rows = self._cloud_client().select("school_settings", "select=value&key=eq.grade_setup")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
            return False
        path = self._numbers_path()
        try:
            if rows:
                self._need_store().write_json(path, SC.clean_setup(rows[0].get("value")))
            elif path.exists():
                path.unlink()
        except (ValueError, OSError):                          # a setup that does not pass the checks is not used; the last good copy stays
            return False
        self.school_numbers_apply()
        return SC.current_setup() != before

    def admin_grade_setup(self) -> dict:
        """What the administration sees on its screen: the marks the school server holds (or, when it holds none yet, the ones written in school_config)."""
        c = self._ap()
        rows = c.select("school_settings", "select=value&key=eq.grade_setup")
        try:
            setup = SC.clean_setup(rows[0].get("value")) if rows else None
        except ValueError:
            setup = None
        return {"setup": setup or SC.code_setup(), "custom": bool(setup), "code": SC.code_setup(), "max_parts": SC.CERT_MAX_PARTS}

    def admin_grade_setup_save(self, b: dict) -> dict:
        """Saves the school's marks on the server (every connected teacher takes them with the next school changes), or, with reset, goes back to the program's own."""
        c = self._ap()
        b = b or {}
        if b.get("reset"):
            c.delete("school_settings", "key=eq.grade_setup")
            path = self._numbers_path()
            if path.exists():
                path.unlink()
        else:
            try:
                clean = SC.clean_setup(b)
            except ValueError as e:
                raise AppError("bad_value", str(e), status=400) from e
            c.upsert("school_settings", [{"key": "grade_setup", "value": clean}], "key")
            self._need_store().write_json(self._numbers_path(), clean)
        self.school_numbers_apply()
        return self.admin_grade_setup()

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
        numbers = self._school_numbers_pull()
        try:
            rows = self._cloud_client().select("grade_settings", "select=grade_id,subject,period_minutes,textbook,lms_stage_name,age_band&limit=1000")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
            return {"grades": 0, "school": school, "numbers": numbers}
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
        return {"grades": changed, "school": school, "numbers": numbers}
