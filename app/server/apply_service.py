"""Applications («طلبات التقديم»). A family asks for a place for a child, or a teacher asks for a job, from the school's public page (nobody is signed in there); the rows land in the
table applications on the school server. Only the administration reads them here: the list, a little number for the menu (how many are new), «done» and delete. The server's rules
decide who may do what; this file checks the input and shapes the answers for the page."""
from __future__ import annotations

import re

from ..core.errors import AppError
from .leave_service import _no_table

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_COLS = "id,kind,name,guardian,phone,email,want,notes,status,at"
_SUPPORT = ("", "none", "inclusion", "special_class")


def _item(r: dict) -> dict:
    return {"id": str(r.get("id") or ""), "kind": "teacher" if r.get("kind") == "teacher" else "student", "name": str(r.get("name") or ""), "guardian": str(r.get("guardian") or ""),
            "phone": str(r.get("phone") or ""), "email": str(r.get("email") or ""), "want": str(r.get("want") or ""), "notes": str(r.get("notes") or ""),
            "support": r.get("support") if r.get("support") in _SUPPORT else "", "status": "done" if r.get("status") == "done" else "new", "at": str(r.get("at") or "")}


def _id(b: dict) -> str:
    rid = str((b or {}).get("id") or "")
    if not _UUID.fullmatch(rid):
        raise AppError("bad_request", "Which application?", status=400)
    return rid


class ApplyMixin:
    def apply_overview(self) -> dict:
        """{"items": [all applications, the new ones first], "new": how many are new}. A server without the table yet gives an empty list."""
        c = self._ctt_admin()
        try:
            try:
                got = c.select("applications", f"select={_COLS},support&order=at.desc&limit=300")
            except AppError:                       # a server that has not had schema.sql part 38 yet has no such column: without it
                got = c.select("applications", f"select={_COLS}&order=at.desc&limit=300")
            rows = [_item(r) for r in got]
        except AppError as e:
            if _no_table(e):
                return {"items": [], "new": 0, "no_table": True}
            raise
        rows.sort(key=lambda r: r["status"] != "new")          # stable: newest first inside each group
        return {"items": rows, "new": sum(1 for r in rows if r["status"] == "new")}

    def apply_pending(self) -> dict:
        """For the little number on the menu: how many applications are new (0 when the server has no such table yet)."""
        c = self._ctt_admin()
        try:
            return {"n": len(c.select("applications", "select=id&status=eq.new&limit=300"))}
        except AppError as e:
            if _no_table(e):
                return {"n": 0}
            raise

    def apply_mark(self, b: dict) -> dict:
        """{"id", "status": new | done}."""
        c = self._ctt_admin()
        rid, status = _id(b), str((b or {}).get("status") or "")
        if status not in ("new", "done"):
            raise AppError("bad_request", "Mark it new or done.", status=400)
        c.rpc("set_application", {"p_id": rid, "p_status": status})
        return {"ok": True}

    def apply_delete(self, b: dict) -> dict:
        c = self._ctt_admin()
        c.delete("applications", f"id=eq.{_id(b)}")
        return {"ok": True}
