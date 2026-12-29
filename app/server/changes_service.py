"""Changes for ONE day only: cancel a lesson, move/swap lessons, or add a cover lesson for an absent colleague.
The normal timetable is never touched; the changes live in Timetable.overrides[date]. The rules themselves are in core/day_changes.py; this only loads, calls and saves."""
from __future__ import annotations

from datetime import date, timedelta

from ..core.day_changes import apply_change, clean_override, is_empty
from ..core.errors import AppError
from ..core.models import WEEKDAYS


class ChangesMixin:
    def change_today(self, b: dict) -> dict:
        store = self._need_store()
        today = date.today()
        iso = today.isoformat()
        if str(b.get("date") or iso) != iso:
            raise AppError("today_only", "You can change today's lessons only.", status=400)
        action = str(b.get("action", ""))
        tt = self._with_fixed(store.load_timetable())
        names = [p.name for p in tt.periods]
        day = WEEKDAYS[today.weekday()]
        rooms = {r.id for r in store.load_structure().rooms}
        # forget old changes
        tt.overrides = {k: v for k, v in tt.overrides.items() if k >= (today - timedelta(days=14)).isoformat()}

        if action == "restore":
            tt.overrides.pop(iso, None)
            store.save_timetable(tt)
            self.lesson_changes_after_change(iso)
            return self.today(iso)

        ov = clean_override(tt.overrides.setdefault(iso, {}))
        apply_change(ov, tt.grid.get(day, {}) or {}, names, rooms, b)
        if is_empty(ov):
            tt.overrides.pop(iso, None)
        store.save_timetable(tt)
        self.lesson_changes_after_change(iso)
        return self.today(iso)
