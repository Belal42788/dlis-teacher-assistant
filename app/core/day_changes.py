"""One day's change to the timetable, as a pure decision: what the day's override looks like after "cancel", "move", "cover"... No files, no clock, no store.

changes_service.py loads the timetable, calls this and saves; the rules (which change is allowed, what a swap or an undo does) are here, where a test can try every case.
The day's override is a dict: {"cancel": [periods], "extra": [{"period", "room_id", "kind", ...}], "cancel_duties": ["break" | "late"]}.
"""
from __future__ import annotations

from .errors import AppError


def is_empty(ov: dict) -> bool:
    return not ov["cancel"] and not ov["extra"] and not ov["cancel_duties"]


def clean_override(ov: dict) -> dict:
    """The three lists of a day's override, as plain strings / dicts, whatever was stored."""
    ov["cancel"] = [str(x) for x in ov.get("cancel", [])]
    ov["extra"] = [dict(x) for x in ov.get("extra", [])]
    ov["cancel_duties"] = [str(x) for x in ov.get("cancel_duties", [])]
    return ov


def apply_change(ov: dict, grid_day: dict, period_names: list[str], rooms: set[str], b: dict) -> None:
    """Changes `ov` (already cleaned) the way the request `b` asks. `grid_day` is the normal timetable of this weekday: {period: room id}.
    Raises AppError (and leaves nothing half done for the caller to save) when the change is not allowed."""
    action = str(b.get("action", ""))
    if action in ("cancel_duty", "restore_duty"):
        kind = str(b.get("kind", ""))
        if kind not in ("break", "late"):
            raise AppError("invalid_data", "Unknown duty.")
        ov["cancel_duties"] = [x for x in ov["cancel_duties"] if x != kind] + ([kind] if action == "cancel_duty" else [])
        return

    def base(p):  # the normal lesson in period p, if not cancelled
        return "" if p in ov["cancel"] else grid_day.get(p, "")

    def extra_at(p):
        return next((x for x in ov["extra"] if str(x.get("period")) == p), None)

    def room_at(p):
        e = extra_at(p)
        return e["room_id"] if e else base(p)

    def clear(p):
        if extra_at(p):
            ov["extra"] = [x for x in ov["extra"] if str(x.get("period")) != p]
        if grid_day.get(p) and p not in ov["cancel"]:
            ov["cancel"].append(p)

    period = str(b.get("period", ""))
    if period not in period_names:
        raise AppError("bad_period", "Choose a period.", status=400)

    if action == "cancel":
        if not room_at(period):
            raise AppError("no_session", "There is no lesson in that period.", status=409)
        clear(period)
    elif action == "uncancel":
        moved = [x for x in ov["extra"] if x.get("kind") == "moved" and str(x.get("from")) == period]
        if moved:                     # the lesson was MOVED away from this period: bringing it back undoes the move (the moved copy goes, and so does the other half of a swap), it does not add a second copy
            undo = {period}
            while True:
                more = [x for x in ov["extra"] if x.get("kind") == "moved" and (str(x.get("from")) in undo or str(x.get("period")) in undo)]
                grown = undo | {str(x.get("from")) for x in more if x.get("from")} | {str(x.get("period")) for x in more}
                if grown == undo:
                    break
                undo = grown
            ov["extra"] = [x for x in ov["extra"] if not (x.get("kind") == "moved" and (str(x.get("from")) in undo or str(x.get("period")) in undo))]
            ov["cancel"] = [x for x in ov["cancel"] if x not in undo]
        elif extra_at(period):        # another lesson (a cover) took this period: bringing the old one back would double-book it
            raise AppError("period_busy", "Another lesson is in that period now.", status=409)
        else:
            ov["cancel"] = [x for x in ov["cancel"] if x != period]
    elif action == "cover":
        room = str(b.get("room_id", ""))
        if room not in rooms:
            raise AppError("room_not_found", status=404)
        if room_at(period):
            raise AppError("period_busy", "You already have a lesson in that period.", status=409)
        ov["extra"].append({"period": period, "room_id": room, "kind": "cover", "note": " ".join(str(b.get("note", "")).split())[:80]})
    elif action == "move":
        to = str(b.get("to", ""))
        if to not in period_names or to == period:
            raise AppError("bad_period", "Choose another period.", status=400)
        ra, rb = room_at(period), room_at(to)
        if not ra:
            raise AppError("no_session", "There is no lesson in that period.", status=409)
        note = (extra_at(period) or {}).get("note", "")
        clear(period)
        clear(to)
        ov["extra"].append({"period": to, "room_id": ra, "kind": "moved", "note": note, "from": period})
        if rb:  # swap
            ov["extra"].append({"period": period, "room_id": rb, "kind": "moved", "note": "", "from": to})
    else:
        raise AppError("invalid_data", "Unknown change.")
