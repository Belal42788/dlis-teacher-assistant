"""The teacher's own changes for a day (cancel, move, cover) sent to the school server, so the families' timetable shows them."""
from __future__ import annotations

import contextlib
import threading
import urllib.parse
from datetime import date, timedelta

from ..core.errors import AppError
from ..core.models import WEEKDAYS
from .cloud_service import _cloud_log


_LESSON_LOCK = threading.Lock()     # the lesson changes are sent one send at a time


class LessonChangesMixin:
    # ---- today's lesson changes (cancel / move / cover) go to the school server, so the families see them on the class timetable
    def _lesson_pending_path(self):
        return self._need_store().root / "lesson_changes_pending.json"

    def _lesson_change_rows(self, iso: str) -> list[dict]:
        """What this teacher changed on this day, as rows for the server: the classes' point of view (class, period, what happened)."""
        store = self._need_store()
        tt = store.load_timetable()
        ov = tt.overrides.get(iso) or {}
        st = store.load_settings()
        grid_day = tt.grid.get(WEEKDAYS[date.fromisoformat(iso).weekday()], {}) or {}
        rows: dict[tuple, dict] = {}
        for p in ov.get("cancel", []):
            room = str(grid_day.get(str(p), "") or "")
            if room:
                rows[(room, str(p), "cancelled")] = {"day": iso, "class_id": room, "period": str(p), "kind": "cancelled"}
        for e in ov.get("extra", []):
            room, per = str(e.get("room_id", "") or ""), str(e.get("period", "") or "")
            if room and per:
                kind = "moved" if e.get("kind") == "moved" else "cover"
                rows[(room, per, kind)] = {"day": iso, "class_id": room, "period": per, "kind": kind, "from_period": str(e.get("from", "") or ""),
                                           "subject": (st.subject or "")[:60], "teacher_name": (st.teacher_name or "")[:80], "note": str(e.get("note", "") or "")[:80]}
        return list(rows.values())

    def lesson_changes_push(self, iso: str = "") -> dict:
        """Make the server's rows for this day exactly what the timetable says now (all of them replaced, so undoing a change removes it there too).
        Never raises: a failure is written to the cloud log and remembered, and the next sign-in or change sends it again."""
        iso = iso or date.today().isoformat()
        try:
            cfg = self._cloud_cfg()
            if cfg["role"] not in ("teacher", "admin") or not (cfg["refresh"] and cfg["uid"] and cfg["url"] and cfg["key"]):
                return {"sent": False, "reason": "not_signed_in"}
            with _LESSON_LOCK:
                rows = self._lesson_change_rows(iso)                 # looked at inside the lock: the newest state wins when two changes come close together
                c, uid = self._cloud_client(), urllib.parse.quote(cfg["uid"], safe="")
                old = (date.fromisoformat(iso) - timedelta(days=2)).isoformat()
                c.delete("lesson_changes", f"teacher_id=eq.{uid}&or=(day.eq.{iso},day.lt.{old})")      # this day, and anything older than the server accepts
                refused = 0
                for r in rows:
                    try:
                        c.upsert("lesson_changes", [r], "teacher_id,day,class_id,period,kind")
                    except AppError as e:
                        if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out", "cloud_rate_limited", "cloud_error"):
                            raise
                        refused += 1                                 # a class the server does not accept from this teacher: the others still go
                with contextlib.suppress(OSError):
                    self._lesson_pending_path().unlink()
            return {"sent": True, "rows": len(rows) - refused, "refused": refused}
        except AppError as e:
            _cloud_log("lesson-changes-failed", e.code)
        except Exception as e:
            _cloud_log("lesson-changes-failed", type(e).__name__)
        with contextlib.suppress(OSError, AppError):
            self._need_store().write_json(self._lesson_pending_path(), {"day": iso})
        return {"sent": False, "reason": "failed"}

    def lesson_changes_after_change(self, iso: str) -> None:
        """Called after every change of today's lessons: sent in the background (a slow or missing internet must not hold the screen)."""
        try:
            cfg = self._cloud_cfg()
        except AppError:
            return
        if cfg["role"] in ("teacher", "admin") and cfg["refresh"] and cfg["uid"]:
            threading.Thread(target=self.lesson_changes_push, args=(iso,), daemon=True).start()

    def lesson_changes_retry(self) -> None:
        try:
            pend = self._need_store().read_json(self._lesson_pending_path(), {}) or {}
        except AppError:
            return
        day = str(pend.get("day", ""))
        if day == date.today().isoformat():
            self.lesson_changes_push(day)
        elif day:
            with contextlib.suppress(OSError):
                self._lesson_pending_path().unlink()                  # an older day: the server no longer takes it
