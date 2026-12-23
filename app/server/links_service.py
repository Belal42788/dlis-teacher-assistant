"""The administration links a parent (or a student's own account) to a student by hand, or removes the link: for a wrong code, a second parent, a changed phone."""
from __future__ import annotations

import re
import urllib.parse

from ..core.errors import AppError
from .cloud_service import _cloud_log

_CODE = re.compile(r"[\w.\-]{1,64}")


def _admin(svc) -> None:
    if svc._cloud_cfg()["role"] != "admin":
        raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)


class LinksMixin:
    def links_get(self, class_id: str) -> dict:
        """The students of one class with the parents (and the student's own account) linked to each."""
        _admin(self)
        c = self._cloud_client()
        q = urllib.parse.quote
        students = c.select("students", f"select=code,display_name&class_id=eq.{q(class_id, safe='')}&archived_at=is.null&order=display_name&limit=2000")
        if not students:
            return {"class_id": class_id, "students": []}
        codes = ",".join(q(s["code"], safe="") for s in students)
        ps = c.select("parent_students", f"select=parent_id,student_code&student_code=in.({codes})&limit=5000")
        sa = c.select("student_accounts", f"select=user_id,student_code&student_code=in.({codes})&limit=2000")
        ids = sorted({r["parent_id"] for r in ps} | {r["user_id"] for r in sa})
        email = {}
        if ids:
            for p in c.select("profiles", f"select=id,email&id=in.({','.join(q(i, safe='') for i in ids)})&limit=5000"):
                email[p["id"]] = p.get("email") or ""
        out = []
        for s in students:
            out.append({"code": s["code"], "name": s["display_name"] or s["code"],
                        "parents": [{"id": r["parent_id"], "email": email.get(r["parent_id"], "")} for r in ps if r["student_code"] == s["code"]],
                        "account": next(({"id": r["user_id"], "email": email.get(r["user_id"], "")} for r in sa if r["student_code"] == s["code"]), None)})
        return {"class_id": class_id, "students": out}

    def link_add(self, b: dict) -> dict:
        """Links the parent who signed up with this email to the student. They must have signed up already (as a parent, without a student account)."""
        _admin(self)
        code, mail = str(b.get("student_code", "")), " ".join(str(b.get("email", "")).split()).lower()
        if not _CODE.fullmatch(code) or not re.fullmatch(r"[^@\s]+@[^@\s]+", mail):
            raise AppError("bad_value", "Write the parent's email.", status=400)
        c = self._cloud_client()
        q = urllib.parse.quote
        stu = c.select("students", f"select=code,class_id&code=eq.{q(code, safe='')}")
        if not stu:
            raise AppError("unknown_student", "That student is not on the school server.", status=404)
        found = c.select("profiles", f"select=id,role&email=eq.{q(mail, safe='')}&limit=2")
        if not found:
            raise AppError("parent_not_found", "No account with this email. The parent must sign up in the families' page first.", status=404)
        who = found[0]
        if who["role"] != "parent":
            raise AppError("not_a_parent", "This account belongs to a teacher or the administration, not to a parent.", status=409)
        if c.select("student_accounts", f"select=user_id&user_id=eq.{q(who['id'], safe='')}"):
            raise AppError("is_a_student", "This account is a student's own account, not a parent's.", status=409)
        c.upsert("parent_students", [{"parent_id": who["id"], "student_code": code}], "parent_id,student_code")
        _cloud_log("link-added", code)
        return self.links_get(stu[0]["class_id"])

    def link_remove(self, b: dict) -> dict:
        """Removes one parent link (parent_id) or the student's own account link (account: true)."""
        _admin(self)
        code, who = str(b.get("student_code", "")), str(b.get("user_id", ""))
        if not _CODE.fullmatch(code) or not re.fullmatch(r"[0-9a-f-]{36}", who):
            raise AppError("bad_value", "Unknown link.", status=400)
        c = self._cloud_client()
        q = urllib.parse.quote
        stu = c.select("students", f"select=class_id&code=eq.{q(code, safe='')}")
        if not stu:
            raise AppError("unknown_student", "That student is not on the school server.", status=404)
        if b.get("account"):
            c.delete("student_accounts", f"user_id=eq.{who}&student_code=eq.{q(code, safe='')}")
        else:
            c.delete("parent_students", f"parent_id=eq.{who}&student_code=eq.{q(code, safe='')}")
        _cloud_log("link-removed", code)
        return self.links_get(stu[0]["class_id"])
