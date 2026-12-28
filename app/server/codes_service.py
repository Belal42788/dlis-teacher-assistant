"""Activation codes for families and students, and the sheet to print them."""
from __future__ import annotations

import secrets
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from ..core.errors import AppError
from .grades_service import norm_name
from .cloud_service import _cloud_log, _typed_name


class CodesMixin:
    _CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

    def _codes_path(self):
        return self._need_store().root / "cloud_students.json"

    def _new_activation(self, taken: set) -> str:
        while True:
            c = "".join(secrets.choice(self._CODE_CHARS) for _ in range(8))
            if c not in taken:
                return c

    def codes_status(self) -> dict:
        d = self._need_store().read_json(self._codes_path(), {}) or {}
        return {"students": len(d), "role": self._cloud_cfg()["role"]}

    def prepare_codes(self) -> dict:
        """Give every student a code for the parents (and, from Grade 1, a second one for the student's own login), save the students on the school server, and make the sheet to print."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        store = self._need_store()
        c = self._cloud_client()
        mapping = store.read_json(self._codes_path(), {}) or {}
        taken = {v["activation"] for v in mapping.values()} | {v["student_activation"] for v in mapping.values() if v.get("student_activation")}
        on_server: dict = {}
        structure = store.load_structure()
        new_students, new_codes, sheet, everyone, filled, reused, moved = [], [], [], [], set(), 0, []
        lists = {room.id: self.get_students(room.id) for room in structure.rooms}
        # A student who changed class: the name is in a class list now that this computer has no code for, and the code this computer made for the same name in ANOTHER class is
        # no longer in any list. That is the same child: the record, the code, the family's link and the marks move with them (nothing new is made). Only when it is clear (exactly one).
        now_in = {f"{rid}|{n}" for rid, g in lists.items() for n in g["names"]}
        left: dict = {}
        for k in mapping:
            if k not in now_in and "|" in k:
                left.setdefault(norm_name(k.split("|", 1)[1]), []).append(k)
        for room in structure.rooms:
            got = lists[room.id]
            names = got["names"]
            has_login = not room.grade_id.startswith("kg")             # KG children are too young: their parents' account is enough
            rows = []
            for i, name in enumerate(names):
                key = f"{room.id}|{name}"
                english = (got["english"][i] if i < len(got["english"]) else "") or (got["auto"][i] if i < len(got["auto"]) else "")
                if key not in mapping:
                    gone_from = [k for k in left.get(norm_name(name), []) if k in mapping and k.split("|", 1)[0] != room.id]
                    if len(gone_from) == 1 and sum(1 for k in now_in if k not in mapping and norm_name(k.split("|", 1)[1]) == norm_name(name)) == 1:
                        mapping[key] = mapping.pop(gone_from[0])                      # the same record: the upsert of "everyone" below writes the new class on it
                        moved.append({"name": name, "from": gone_from[0].split("|", 1)[0], "to": room.id})
                if key not in mapping:
                    if room.id not in on_server:
                        on_server[room.id] = self._server_students(c, room.id)
                    typed = _typed_name(name, got["english"][i] if i < len(got["english"]) else "")
                    old = on_server[room.id].get(norm_name(typed)) or on_server[room.id].get(norm_name(name))
                    if old:                                  # this computer has no code for the student, but the server already has them (a reinstall, or another computer): the same student keeps the same code
                        mapping[key] = {"student": old["code"], "activation": old.get("parent") or "", "student_activation": old.get("student", "")}
                        taken |= {x for x in (mapping[key]["activation"], mapping[key]["student_activation"]) if x}
                        if not mapping[key]["activation"]:
                            act = self._new_activation(taken); taken.add(act)
                            mapping[key]["activation"] = act
                            new_codes.append({"code": act, "student_code": old["code"], "kind": "parent", "max_uses": 2})
                        reused += 1
                    else:
                        act = self._new_activation(taken); taken.add(act)
                        mapping[key] = {"student": "s" + secrets.token_hex(5), "activation": act}
                        new_students.append({"code": mapping[key]["student"], "class_id": room.id, "grade_id": room.grade_id, "display_name": name})
                        new_codes.append({"code": act, "student_code": mapping[key]["student"], "kind": "parent", "max_uses": 2})
                if has_login and not mapping[key].get("student_activation"):
                    sact = self._new_activation(taken); taken.add(sact)
                    mapping[key]["student_activation"] = sact
                    new_codes.append({"code": sact, "student_code": mapping[key]["student"], "kind": "student", "max_uses": 1})
                rows.append((name, mapping[key]["activation"], mapping[key].get("student_activation", "")))
                everyone.append({"code": mapping[key]["student"], "class_id": room.id, "grade_id": room.grade_id, "display_name": _typed_name(name, got["english"][i] if i < len(got["english"]) else ""), "display_name_en": english, "archived_at": None})      # None: a student who is in the list again is brought back from the archive
            if rows:
                sheet.append((room, rows))
                filled.add(room.id)
        if everyone:                                   # every student, every time: a changed spelling reaches the server too
            c.upsert("students", everyone, "code")
        removed, in_use = self._archive_stale_students(c, filled, {e["code"] for e in everyone})
        if new_codes:
            c.upsert("activation_codes", new_codes, "code")
        self._stamp_codes(c, [code for _room, rows in sheet for _name, *codes in rows for code in codes if code])      # every code on the printed sheet works for a month from now
        self._audit_note("issue_codes", "activation_codes", ",".join(sorted(filled))[:60], {"classes": len(filled), "new_students": len(new_students), "new_codes": len(new_codes)})
        store.write_json(self._codes_path(), mapping)
        out = self._codes_sheet(sheet)
        return {**self._result(out), "new": len(new_students), "reused": reused, "moved": moved, "total": len(mapping), "removed_old": removed, "old_in_use": in_use, "student_logins": sum(1 for v in mapping.values() if v.get("student_activation"))}

    @classmethod
    def _stamp_codes(cls, c, codes: list) -> None:
        """A printed code works for one month from the day it is printed (the server turns it away after that and the administration prints a new one). An older server that has no such columns just keeps the codes without a limit."""
        now = datetime.now(timezone.utc)
        row = {"printed_at": now.isoformat(), "expires_at": (now + timedelta(days=30)).isoformat()}
        for i in range(0, len(codes), 60):
            part = ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + 60])
            try:
                c.update("activation_codes", f"code=in.({part})", row)
            except AppError as e:
                if cls._server_lacks_column(e, "printed_at", "expires_at"):
                    return
                raise

    def reissue_parent_code(self, b: dict) -> dict:
        """A parent code that is used up (two parents) or lost: a new one for the same student. The old one stops working, the student and the parents already linked are untouched."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        room, name = str((b or {}).get("room_id") or ""), str((b or {}).get("name") or "")
        store = self._need_store()
        mapping = store.read_json(self._codes_path(), {}) or {}
        entry = mapping.get(f"{room}|{name}")
        if not entry or not entry.get("student"):
            raise AppError("codes_not_ready", "This student has no code yet. Prepare the codes first.", status=400)
        taken = {v["activation"] for v in mapping.values()} | {v["student_activation"] for v in mapping.values() if v.get("student_activation")}
        new, old = self._new_activation(taken), entry.get("activation", "")
        c = self._cloud_client()
        c.upsert("activation_codes", [{"code": new, "student_code": entry["student"], "kind": "parent", "max_uses": 2}], "code")      # the new one exists before the old one goes
        self._stamp_codes(c, [new])
        if old:
            c.delete("activation_codes", f"code=eq.{urllib.parse.quote(old, safe='')}")
        entry["activation"] = new
        store.write_json(self._codes_path(), mapping)
        _cloud_log("code-reissued", entry["student"])
        self._audit_note("reissue_code", "activation_codes", entry["student"], {})
        return {"name": name, "code": f"{new[:4]}-{new[4:]}"}

    @staticmethod
    def _in_use(c, codes: list) -> set:
        """Which of these students a parent, a student account, a grade or a conversation already uses."""
        used: set = set()
        for i in range(0, len(codes), 50):
            part = ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + 50])
            for table, col in (("parent_students", "student_code"), ("student_accounts", "student_code"), ("grades", "student_code"), ("threads", "student_code")):
                used |= {r[col] for r in c.select(table, f"select={col}&{col}=in.({part})&limit=1000")}
        return used

    def _server_students(self, c, class_id: str) -> dict:
        """The students the server already has in a class, by normalised name: {name: {"code", "parent", "student"}}. When a name is there twice, the copy that is already used wins."""
        rows = c.select("students", f"select=code,display_name,display_name_en&class_id=eq.{urllib.parse.quote(class_id, safe='')}&limit=2000")
        if not rows:
            return {}
        used = self._in_use(c, [r["code"] for r in rows])
        codes: dict = {}
        for i in range(0, len(rows), 50):
            part = ",".join(urllib.parse.quote(r["code"], safe="") for r in rows[i:i + 50])
            for r in c.select("activation_codes", f"select=code,student_code,kind&student_code=in.({part})&limit=2000"):
                codes.setdefault(r["student_code"], {}).setdefault(r["kind"], r["code"])
        out: dict = {}
        for r in sorted(rows, key=lambda r: r["code"] not in used):         # used copies first, so they are the ones kept
            entry = {"code": r["code"], "parent": codes.get(r["code"], {}).get("parent", ""), "student": codes.get(r["code"], {}).get("student", "")}
            for n in (r["display_name"], r.get("display_name_en") or ""):
                if norm_name(n):
                    out.setdefault(norm_name(n), entry)
        return out

    @staticmethod
    def _archive_stale_students(c, class_ids: set, keep: set) -> tuple[int, int]:
        """Students the server has in these classes but this run's lists do not (a name was corrected so the program made a new copy, or the list is shorter than the server's)
        are ARCHIVED, never deleted: their codes, links and chats stay, and they come back when they are in the list again. A copy a parent, a student account,
        a grade or a conversation already uses is left alone. Returns (archived, still in use)."""
        if not class_ids:
            return 0, 0
        stale = [r["code"] for r in c.select("students", f"select=code&archived_at=is.null&class_id=in.({','.join(urllib.parse.quote(i, safe='') for i in sorted(class_ids))})&limit=5000") if r["code"] not in keep]
        used = CodesMixin._in_use(c, stale)
        free = [x for x in stale if x not in used]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for i in range(0, len(free), 50):
            c.update("students", "code=in.(" + ",".join(urllib.parse.quote(x, safe="") for x in free[i:i + 50]) + ")", {"archived_at": now})
        return len(free), len(used)

    def _codes_sheet(self, sheet):
        from docx import Document
        doc = Document()
        for i, (room, rows) in enumerate(sheet):
            if i:
                doc.add_page_break()
            doc.add_heading(room.name, level=1)
            doc.add_paragraph("Parents: open the DLIS parents' portal, create your account, and type the code of your child. / ولي الأمر: افتح بوابة الأولياء، اعمل حساب، واكتب كود ابنك.")
            until = (date.today() + timedelta(days=30)).isoformat()
            doc.add_paragraph(f"The codes work until {until} (one month from printing); after that ask the school for a new one. / الأكواد صالحة حتى {until} (شهر من الطباعة)، بعدها اطلب كودًا جديدًا من المدرسة.")
            if any(x[2] for x in rows):
                doc.add_paragraph("Students (Grade 1 and up): open the same portal, create your own account, and type your student code. / الطالب (من الصف الأول): افتح نفس البوابة، اعمل حسابك، واكتب كود الطالب.")
            tb = doc.add_table(rows=1, cols=4); tb.style = "Table Grid"
            for cell, txt in zip(tb.rows[0].cells, ("#", "Student / الطالب", "Parent code / كود ولي الأمر", "Student code / كود الطالب")):
                cell.text = txt
            for n, (name, act, sact) in enumerate(rows, 1):
                cells = tb.add_row().cells
                cells[0].text, cells[1].text, cells[2].text, cells[3].text = str(n), name, f"{act[:4]}-{act[4:]}", (f"{sact[:4]}-{sact[4:]}" if sact else "-")
        out = self._need_store().root / "Documents" / "Parent_Codes.docx"
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.save(out)
        return out
