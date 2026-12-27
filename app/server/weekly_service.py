"""Weekly checklist: for every grade, a fixed list of weekly jobs marked done / not done / not yet."""
from __future__ import annotations

import re
import time
import uuid

from ..core.errors import AppError
from .docs_service import _safe

# The columns of the week follow-up. The standard eight are the starting point; who changes them depends on whether the teacher works with a school:
# connected -> the administration's columns (table followup_columns on the school server) and the teacher cannot change them; alone -> his own list in weekly.json.
DEFAULT_COLUMNS = [
    {"key": "attendance", "ar": "حضور الأسبوع", "en": "Week attendance"},
    {"key": "weekly_plan", "ar": "الخطة الأسبوعية", "en": "Weekly plan"},        # the plan of this week, second column
    {"key": "presentation_made", "ar": "البريزنتيشن: اتعملت", "en": "Presentation: made"},
    {"key": "presentation_lms", "ar": "البريزنتيشن: اترفعت على الـ LMS", "en": "Presentation: on the LMS"},
    {"key": "lesson_plan_made", "ar": "خطة الدرس: اتعملت", "en": "Lesson plan: made"},
    {"key": "lesson_plan_sent", "ar": "خطة الدرس: اتبعتت لمستر شريف", "en": "Lesson plan: sent to Mr Sherif"},
    {"key": "quiz_made", "ar": "الكويز: اتعمل", "en": "Quiz: made"},
    {"key": "quiz_sent", "ar": "الكويز: اتبعت لمستر شريف", "en": "Quiz: sent to Mr Sherif"},
]
MAX_COLUMNS, MAX_LABEL = 20, 60
_OLD = {"presentation": "presentation_made", "lms": "presentation_lms", "lesson_plan": "lesson_plan_sent", "quiz": "quiz_sent"}  # first version
STATES = ("wait", "done", "no")


def clean_columns(raw) -> list[dict]:
    """A list of columns {key, ar, en} from what a person typed: at least one, at most 20, a label in at least one language, keys made up when missing and never repeated."""
    out, seen = [], set()
    if not isinstance(raw, list):
        raise AppError("bad_value", "The columns must be a list.", status=400)
    for x in raw:
        if not isinstance(x, dict):
            continue
        ar, en = " ".join(str(x.get("ar") or "").split())[:MAX_LABEL], " ".join(str(x.get("en") or "").split())[:MAX_LABEL]
        if not (ar or en):
            continue
        key = re.sub(r"[^a-z0-9_]", "", str(x.get("key") or "").lower())[:40]
        if not key or key in seen:
            key = "c" + uuid.uuid4().hex[:8]
        seen.add(key)
        out.append({"key": key, "ar": ar or en, "en": en or ar})
    if not out:
        raise AppError("need_columns", "The follow-up needs at least one column.", status=400)
    if len(out) > MAX_COLUMNS:
        raise AppError("too_many_columns", f"At most {MAX_COLUMNS} columns.", status=400)
    return out


def _check(d) -> None:
    if not isinstance(d, dict) or not isinstance(d.get("status", {}), dict):
        raise ValueError("weekly.json has the wrong shape")


class WeeklyMixin:
    def _weekly_path(self):
        return self._need_store().root / "weekly.json"

    def _weekly_data(self) -> dict:
        data = self._need_store().read_json(self._weekly_path(), {}, check=_check) or {}
        data.setdefault("status", {})
        for weeks in data["status"].values():       # marks from the first version keep their meaning
            for marks in weeks.values():
                for old, new in _OLD.items():
                    if old in marks and new not in marks:
                        marks[new] = marks.pop(old)
                    else:
                        marks.pop(old, None)
        return data

    def _columns(self, quick: bool = False) -> dict:
        """{"columns": [...], "source": "school" | "own" | "default", "stale": bool, "locked": bool}. A connected teacher gets the administration's columns (the last good copy when the server cannot be reached)."""
        if self.school_managed():
            data = self._weekly_data()
            kept = getattr(self, "_wk_cols", None)
            if quick and kept and time.monotonic() - kept[0] < 120:         # a tick on the sheet must not wait for the school server: the columns read a moment ago are used
                return kept[1]
            try:
                rows = self._cloud_client().select("followup_columns", "select=key,label_ar,label_en&order=position,key")
                cols = [{"key": r["key"], "ar": r.get("label_ar") or r.get("label_en") or "", "en": r.get("label_en") or r.get("label_ar") or ""} for r in rows]
                if data.get("school_columns") != cols:
                    data["school_columns"] = cols
                    self._need_store().write_json(self._weekly_path(), data)
                self._wk_cols = (time.monotonic(), {"columns": cols, "source": "school", "stale": False, "locked": True})
                return self._wk_cols[1]
            except AppError:
                cached = data.get("school_columns")
                if isinstance(cached, list) and cached:
                    return {"columns": cached, "source": "school", "stale": True, "locked": True}
                return {"columns": [dict(c) for c in DEFAULT_COLUMNS], "source": "default", "stale": True, "locked": True}
        own = self._weekly_data().get("columns")
        return {"columns": own if isinstance(own, list) and own else [dict(c) for c in DEFAULT_COLUMNS], "source": "own", "stale": False, "locked": False}

    def set_weekly_columns(self, b: dict) -> dict:
        """A teacher working alone chooses his own columns (a connected teacher has the administration's: need_free_hand refuses)."""
        self.need_free_hand()
        cols = clean_columns(b.get("columns") if not b.get("reset") else DEFAULT_COLUMNS)
        data = self._weekly_data()
        data["columns"] = cols
        self._need_store().write_json(self._weekly_path(), data)
        return self.get_weekly(int(b.get("trimester", 0)), int(b.get("week", 1)))

    def _made_files(self, grade, tri: int, week: int) -> dict:
        """Which of "my own" files exist already (so those boxes can tick themselves)."""
        store = self._need_store()
        base = store.root / "Documents" / _safe(grade.name)
        w = f"T{tri + 1}-W{week:02d}"
        slides = (self._plans().get("slides") or {}).get(f"{grade.id}|{tri}|{week}")
        return {"lesson_plan_made": (base / f"{w}_Lesson_Plan.docx").is_file(), "quiz_made": any(base.glob(f"{w}_Quiz*.docx")) if base.is_dir() else False,
                "presentation_made": bool(slides)}

    def get_weekly(self, tri: int, week: int, meta: dict | None = None) -> dict:
        store = self._need_store()
        struct = store.load_structure()
        grades = [g for g in struct.grades if any(r.grade_id == g.id for r in struct.rooms)]
        meta = meta or self._columns()
        keys = [c["key"] for c in meta["columns"]]
        mine = self._weekly_data()["status"].get(f"{tri}|{week}", {})
        rows = []
        for g in grades:
            states = {k: (mine.get(g.id, {}) or {}).get(k, "wait") for k in keys}
            auto = {}
            for k, exists in self._made_files(g, tri, week).items():
                if k in states and exists and states[k] == "wait":
                    states[k] = "done"; auto[k] = True
            rows.append({"grade_id": g.id, "name": g.name, "states": states, "auto": auto})
        done = sum(1 for r in rows for v in r["states"].values() if v == "done")
        return {"tasks": keys, "columns": meta["columns"], "source": meta["source"], "stale": meta["stale"], "locked": meta["locked"],
                "rows": rows, "done": done, "total": len(rows) * len(keys)}

    def set_weekly(self, b: dict) -> dict:
        tri, week = int(b.get("trimester", 0)), int(b.get("week", 1))
        task, state, gid = str(b.get("task", "")), str(b.get("state", "")), str(b.get("grade_id", ""))
        meta = self._columns(quick=True)
        if task not in [c["key"] for c in meta["columns"]] or state not in STATES:
            raise AppError("bad_value", "Unknown task or state.", status=400)
        grade = self._grade(gid)
        data = self._weekly_data()
        data["status"].setdefault(f"{tri}|{week}", {}).setdefault(grade.id, {})[task] = state
        self._need_store().write_json(self._weekly_path(), data)
        return self.get_weekly(tri, week, meta)
