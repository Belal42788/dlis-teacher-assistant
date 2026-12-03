"""Accounts for the teachers. The names come from the class timetables (the administration wrote them there), so the name on an account is exactly the
name the timetables use: that is how a teacher's own timetable is found later. Nothing secret is needed: the account is made with the server's public
sign-up, and the administration's own sign-in then marks it as a teacher's."""
from __future__ import annotations

import re
import secrets
import unicodedata
import urllib.parse
from datetime import datetime

from ..core.cloud import Cloud
from ..core.errors import AppError

_DOMAIN = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}\.[a-z]{2,24}")
_PASS = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no look-alike letters (l, 1, I, O, 0)


def name_key(name: str) -> str:
    """The same teacher written two ways («Sara  Emad», «sara emad», Arabic with or without marks) is one teacher."""
    s = unicodedata.normalize("NFKC", str(name or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn" and ch != "\u0640")     # Arabic marks and the stretching line
    return re.sub(r"\s+", "", s).casefold()


def unique_names(names) -> list[str]:
    """Each teacher once (the first spelling seen wins), in a steady order."""
    seen: dict[str, str] = {}
    for n in sorted({" ".join(str(x).split()) for x in names if str(x).strip()}):
        seen.setdefault(name_key(n), n)
    return sorted(seen.values())


def email_for(name: str, domain: str, taken: set[str]) -> str:
    """«Sara Emad» -> sara.emad@school.com ; a second «Sara Emad» gets sara.emad2."""
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = ".".join(re.findall(r"[a-z0-9]+", ascii_)) or "teacher"
    mail, n = f"{base}@{domain}", 1
    while mail in taken:
        n += 1
        mail = f"{base}{n}@{domain}"
    return mail


def new_password() -> str:
    return "".join(secrets.choice(_PASS) for _ in range(10))


class TeacherAccountsMixin:
    def _ta_admin(self):
        cfg = self._cloud_cfg()
        if not cfg["role"]:
            raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        return self._cloud_client()

    def _cloud_anon(self, c):
        return Cloud(c.url, c.key)

    def teacher_accounts_overview(self) -> dict:
        c = self._ta_admin()
        have = {name_key(r.get("full_name") or ""): r for r in c.select("profiles", "select=id,full_name&role=eq.teacher&limit=1000")}
        names = unique_names(p for r in c.select("class_timetable", "select=teacher&limit=20000") for p in str(r.get("teacher", "")).split("/"))
        domain = (self._cloud_cfg().get("email") or "").split("@")[-1].lower()
        return {"teachers": [{"name": n, "has_account": name_key(n) in have} for n in names], "domain": domain if _DOMAIN.fullmatch(domain) else ""}

    def teacher_accounts_create(self, b: dict) -> dict:
        """Makes an account (email + a first password) for every listed teacher that has none, and a printable sheet with them.
        The passwords exist nowhere else, so the sheet is made even if the server stops half-way (too many sign-ups at once): run it again for the rest."""
        c = self._ta_admin()
        domain = str((b or {}).get("domain", "")).strip().lower()
        if not _DOMAIN.fullmatch(domain):
            raise AppError("bad_request", "Write the email ending the teachers will use, like school.com", status=400)
        ov = self.teacher_accounts_overview()
        wanted = {str(n).strip() for n in (b.get("names") or []) if str(n).strip()}
        todo = [t["name"] for t in ov["teachers"] if not t["has_account"] and (not wanted or t["name"] in wanted)]
        if not todo:
            return {"created": 0, "left": 0, "skipped": [], "path": ""}
        taken: set[str] = set()
        anon = self._cloud_anon(c)            # the public sign-up: it must not touch the administrator's own sign-in
        made, skipped, stopped = [], [], ""
        for name in todo:
            mail, pw = email_for(name, domain, taken), new_password()
            try:
                uid = anon.signup(mail, pw)
            except AppError as e:
                if e.code == "cloud_user_exists":
                    taken.add(mail)
                    skipped.append({"name": name, "email": mail})      # the email is already used by someone: choose another ending or make this one by hand
                    continue
                stopped = e.code
                break
            taken.add(mail)
            try:
                c.update("profiles", f"id=eq.{urllib.parse.quote(uid, safe='')}", {"role": "teacher", "full_name": name})
            except AppError as e:
                stopped = e.code
                made.append({"name": name, "email": mail, "password": pw, "marked": False})
                break
            made.append({"name": name, "email": mail, "password": pw, "marked": True})
        path = ""
        if made:
            path = str(self._teacher_sheet(made))
        return {"created": len(made), "left": len(todo) - len(made) - len(skipped), "skipped": skipped, "stopped": stopped, "path": path,
                "unmarked": [m["name"] for m in made if not m["marked"]]}

    def _teacher_sheet(self, rows):
        from docx import Document
        doc = Document()
        doc.add_heading("Teacher accounts / حسابات المدرسين", level=1)
        doc.add_paragraph("Sign in to the DLIS Teacher Assistant: Settings > School server. Keep this sheet private and give each teacher only their own row. / "
                          "سجّل الدخول من الإعدادات ← سيرفر المدرسة. الورقة سرية: كل مدرس ياخد صفه بس.")
        tb = doc.add_table(rows=1, cols=4); tb.style = "Table Grid"
        for cell, txt in zip(tb.rows[0].cells, ("#", "Teacher / المدرس", "Email / الإيميل", "Password / كلمة السر")):
            cell.text = txt
        for n, r in enumerate(rows, 1):
            cells = tb.add_row().cells
            cells[0].text, cells[1].text, cells[2].text, cells[3].text = str(n), r["name"], r["email"], r["password"]
        out = self._need_store().root / "Documents" / f"Teacher_Accounts_{datetime.now():%Y%m%d_%H%M}.docx"
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out)
        return out
