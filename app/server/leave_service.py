"""Leave requests («طلب إجازة»). A teacher asks the administration for leave (days + a short reason); the administration answers approved or rejected with a short note, and the
teacher reads the answer. The rows live on the school server (table leave_requests, answered only through the function decide_leave); the server's rules decide who may do what, this
file checks the input and shapes the answers for the page. The little number on the administration's menu is the count of requests that still wait."""
from __future__ import annotations

import re
import urllib.parse
from datetime import date, timedelta

from ..core.errors import AppError

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_COLS = "id,teacher_name,from_day,to_day,reason,status,answer,at,decided_at"
MAX_DAYS = 60


def _day(v) -> date:
    try:
        return date.fromisoformat(str(v or ""))
    except ValueError as e:
        raise AppError("bad_date", "Choose a valid date.", status=400) from e


def _no_table(e: AppError) -> bool:
    """True only when the server says there is no such table: schema.sql (the leave part) has not been run there yet, a real state to live with. Any other trouble must be shown."""
    d = e.details or {}
    text = f"{d.get('server_code', '')} {e.message}".lower()
    return d.get("http") == 404 and any(k in text for k in ("pgrst205", "could not find the table", "42p01"))


def _item(r: dict) -> dict:
    return {"id": str(r.get("id") or ""), "teacher_name": str(r.get("teacher_name") or ""), "from_day": str(r.get("from_day") or ""), "to_day": str(r.get("to_day") or ""),
            "reason": str(r.get("reason") or ""), "status": str(r.get("status") or "pending"), "answer": str(r.get("answer") or ""), "at": str(r.get("at") or ""),
            "decided_at": str(r.get("decided_at") or "")}


class LeaveMixin:
    # ------------------------------------------------------------------ the teacher
    def _leave_teacher(self):
        cfg = self._cloud_cfg()
        if not cfg["role"]:
            raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
        if cfg["role"] != "teacher":
            raise AppError("leave_teachers_only", "Leave is asked for by a teacher; the administration answers it.", status=403)
        return self._cloud_client()

    def leave_mine(self) -> dict:
        """{"connected": bool, "items": [his own requests, newest first]}. Not connected (or not a teacher) is not an error: the page just does not offer it."""
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"] and cfg["refresh"]) or cfg["role"] != "teacher":
            return {"connected": False, "items": []}
        try:
            rows = self._cloud_client().select("leave_requests", f"select={_COLS}&order=from_day.desc,at.desc&limit=50")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_error", "cloud_signed_out", "cloud_bad_login", "cloud_session_expired"):
                return {"connected": False, "items": [], "problem": e.code}
            raise
        return {"connected": True, "items": [_item(r) for r in rows]}

    def leave_ask(self, b: dict) -> dict:
        """{"from_day", "to_day" (optional: the same day), "reason"}: today (or yesterday: clock differences) or later, at most 60 days."""
        c = self._leave_teacher()
        b = b or {}
        start = _day(b.get("from_day"))
        end = _day(b.get("to_day") or b.get("from_day"))
        if start < date.today() - timedelta(days=1) or end < start or (end - start).days > MAX_DAYS:
            raise AppError("bad_date", "Choose days from today on, up to 60 days.", status=400)
        reason = " ".join(str(b.get("reason") or "").split())[:300]
        rows = c.insert("leave_requests", {"from_day": start.isoformat(), "to_day": end.isoformat(), "reason": reason})
        return {"ok": True, "item": _item(rows[0]) if rows else None}

    def leave_cancel(self, rid: str) -> dict:
        """He takes back a request that still waits (the server refuses any other)."""
        c = self._leave_teacher()
        if not _UUID.fullmatch(str(rid or "")):
            raise AppError("bad_request", "Which request?", status=400)
        c.delete("leave_requests", f"id=eq.{urllib.parse.quote(rid, safe='')}&status=eq.pending")
        return {"ok": True}

    # ------------------------------------------------------------------ the administration
    def leave_overview(self) -> dict:
        """{"items": [all requests, those that wait first], "pending": how many wait}."""
        c = self._ctt_admin()
        rows = [_item(r) for r in c.select("leave_requests", f"select={_COLS}&order=at.desc&limit=200")]
        rows.sort(key=lambda r: r["status"] != "pending")          # stable: newest first inside each group
        return {"items": rows, "pending": sum(1 for r in rows if r["status"] == "pending")}

    def leave_pending(self) -> dict:
        """For the little number on the menu: how many requests still wait (0 when the server has no such table yet)."""
        c = self._ctt_admin()
        try:
            return {"n": len(c.select("leave_requests", "select=id&status=eq.pending&limit=200"))}
        except AppError as e:
            if _no_table(e):
                return {"n": 0}
            raise

    def leave_decide(self, b: dict) -> dict:
        """{"id", "status": approved | rejected, "answer"}: the server function checks that the sender is the administration."""
        c = self._ctt_admin()
        b = b or {}
        rid, status = str(b.get("id") or ""), str(b.get("status") or "")
        if not _UUID.fullmatch(rid) or status not in ("approved", "rejected"):
            raise AppError("bad_request", "Choose the request and approve or reject it.", status=400)
        c.rpc("decide_leave", {"p_id": rid, "p_status": status, "p_answer": " ".join(str(b.get("answer") or "").split())[:200]})
        return {"ok": True}
