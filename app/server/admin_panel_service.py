"""The administration panel: what only the administration (and the school's IT) may look at and change on the school server, from one place.
People and their roles, the classes, the subjects, and the log of who changed what. The server decides again for every change (an IT account can never make
or remove an administrator, nobody can edit the log); this side only keeps the screens simple and the answers readable."""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timezone

from ..core import paths
from ..core.errors import AppError
from ..core.ordering import class_key
from ..core.people import norm_name

_q = urllib.parse.quote
STAFF_ROLES = ("admin", "it", "teacher")
ALL_ROLES = ("admin", "it", "teacher", "parent", "student")


def _clean(s, n=120) -> str:
    return " ".join(str(s or "").split())[:n]


class AdminPanelMixin:
    def _ap(self):
        cfg = self._cloud_cfg()
        if not cfg["role"]:
            raise AppError("cloud_signed_out", "Sign in to the school server first.", status=401)
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        return self._cloud_client()

    @staticmethod
    def _ap_old_server(e: AppError) -> AppError:
        """A table or column the server does not have yet is an older schema.sql: say so, instead of a bare 404."""
        d = e.details or {}
        if d.get("http") in (400, 404) and any(k in f"{d.get('server_code', '')} {e.message}".lower() for k in ("pgrst205", "pgrst204", "42p01", "42703", "does not exist", "could not find")):
            return AppError("server_not_updated", "The school server has not been updated for this yet. Run schema.sql, then try again.", status=409)
        return e

    def _ap_select(self, c, table: str, query: str) -> list:
        try:
            return c.select(table, query)
        except AppError as e:
            raise self._ap_old_server(e) from e

    # ------------------------------------------------------------ people and roles
    def admin_people(self, q: dict | None = None) -> dict:
        """The staff (administration, IT, teachers) by default; a search word finds anyone by name or email (parents too). The roles each person may act as come with them."""
        c = self._ap()
        word = _clean(_clean((q or {}).get("q"), 60).replace("*", "").replace(",", " ").replace("(", " ").replace(")", " "))      # the characters that mean something in a filter never reach it
        if word:
            like = _q(f"*{word}*", safe="*")
            query = f"select=id,full_name,email,role,disabled_at&or=(email.ilike.{like},full_name.ilike.{like})&order=full_name&limit=100"
        else:
            query = "select=id,full_name,email,role,disabled_at&role=in.(admin,it,teacher)&order=full_name&limit=500"
        people = self._ap_select(c, "profiles", query)
        roles: dict = {}
        heads: dict = {}
        if people:
            ids = ",".join(_q(p["id"], safe="") for p in people)
            for r in self._ap_select(c, "user_roles", f"select=user_id,role&user_id=in.({ids})&limit=2000"):
                roles.setdefault(r["user_id"], []).append(r["role"])
            try:
                heads = {r["user_id"]: r.get("head_of") or "" for r in c.select("staff", f"select=user_id,head_of&user_id=in.({ids})&limit=2000")}
            except AppError as e:                                # a server that has no department heads yet: nobody is one
                if self._ap_old_server(e).code != "server_not_updated":
                    raise
        out = [{"id": p["id"], "name": p.get("full_name") or "", "email": p.get("email") or "", "role": p["role"], "disabled": bool(p.get("disabled_at")),
                "head_of": heads.get(p["id"], ""), "roles": sorted(set(roles.get(p["id"], [])) | {p["role"]}, key=ALL_ROLES.index)} for p in people]
        return {"people": out, "searched": bool(word), "departments": self._departments(c)}

    def _departments(self, c) -> list:
        """The departments the administration wrote on the subjects (the only names a head of department can be given)."""
        try:
            rows = c.select("subjects", "select=department&archived_at=is.null&limit=1000")
        except AppError:
            return []
        return sorted({" ".join(str(r.get("department") or "").split()) for r in rows} - {""}, key=str.lower)

    def admin_person_save(self, b: dict) -> dict:
        """Changes a person's name, main role, or the other roles they may act as. IT and the administration both may; the server refuses what IT must not do (the administrator role)."""
        c = self._ap()
        uid = str((b or {}).get("id") or "")
        if not uid:
            raise AppError("bad_request", "Choose a person.", status=400)
        rows = self._ap_select(c, "profiles", f"select=id,role,full_name&id=eq.{_q(uid, safe='')}")
        if not rows:
            raise AppError("not_found", "This person is not on the school server.", status=404)
        now = rows[0]
        if self._cloud_cfg().get("it") and uid != self._cloud_cfg().get("uid") and (now["role"] == "admin" or any(r["role"] == "admin" for r in c.select("user_roles", f"select=role&user_id=eq.{_q(uid, safe='')}&limit=20"))):
            raise AppError("it_cannot_edit_admin", "IT cannot change an administrator's name, roles or data.", status=403)      # (the school server refuses it too)
        role = str(b.get("role") or now["role"])
        if role not in ALL_ROLES:
            raise AppError("bad_request", "Unknown role.", status=400)
        if uid == self._cloud_cfg().get("uid") and now["role"] == "admin" and role != "admin":      # nobody takes their own administration away (the server also keeps one administrator)
            raise AppError("admin_self_demote", "You cannot take the administration role away from yourself. Ask another administrator.", status=409)
        extra = {r for r in (b.get("roles") or []) if r in ALL_ROLES} - {role} if "roles" in b else None
        head = None
        if "head_of" in b:                                       # a head of department: one of the departments written on the subjects, or empty
            head = " ".join(str(b.get("head_of") or "").split())[:60]
            if head and head.lower() not in {d.lower() for d in self._departments(c)}:
                raise AppError("department_unknown", "This department is not written on any subject. Write it on the subjects first.", status=400)
            head = next((d for d in self._departments(c) if d.lower() == head.lower()), "")
        patch = {}
        if role != now["role"]:
            patch["role"] = role
        if "name" in b and _clean(b["name"]) != (now.get("full_name") or ""):
            patch["full_name"] = _clean(b["name"])
        if patch:
            c.update("profiles", f"id=eq.{_q(uid, safe='')}", patch)
        if extra is not None:
            have = {r["role"] for r in c.select("user_roles", f"select=role&user_id=eq.{_q(uid, safe='')}&limit=20")}
            for r in sorted(extra - have):
                c.insert("user_roles", {"user_id": uid, "role": r})
            for r in sorted(have - extra - {role}):
                c.delete("user_roles", f"user_id=eq.{_q(uid, safe='')}&role=eq.{_q(r, safe='')}")
        wrote_head = False
        if head is not None and role in ("admin", "it", "teacher"):
            now_head = next(iter(self._ap_select(c, "staff", f"select=head_of&user_id=eq.{_q(uid, safe='')}&limit=1")), None)
            if (now_head or {}).get("head_of", "") != head:
                wrote_head = True
                if now_head is None:
                    c.insert("staff", {"user_id": uid, "full_name": _clean(patch.get("full_name") or now.get("full_name") or "") or uid[:8], "head_of": head})
                else:
                    c.update("staff", f"user_id=eq.{_q(uid, safe='')}", {"head_of": head})
        return {"id": uid, "changed": sorted(patch) + (["roles"] if extra is not None else []) + (["head_of"] if wrote_head else [])}

    def admin_person_disable(self, b: dict) -> dict:
        """Takes a person's account away (a teacher who left) or gives it back. Their marks and messages stay; they can no longer sign in; their class links go.
        Nobody does it to their own account, and IT cannot do it to an administrator (the server checks both again)."""
        c = self._ap()
        uid = str((b or {}).get("id") or "")
        if not uid:
            raise AppError("bad_request", "Choose a person.", status=400)
        if uid == self._cloud_cfg().get("uid"):
            raise AppError("admin_self_disable", "You cannot take away your own account.", status=409)
        rows = self._ap_select(c, "profiles", f"select=id,role&id=eq.{_q(uid, safe='')}")
        if not rows:
            raise AppError("not_found", "This person is not on the school server.", status=404)
        if rows[0]["role"] == "admin" and self._cloud_cfg().get("it"):
            raise AppError("it_cannot_disable_admin", "IT cannot take away an administrator's account.", status=403)
        disabled = bool((b or {}).get("disabled", True))
        try:
            c.rpc("set_account_disabled", {"p_user": uid, "p_disabled": disabled})
        except AppError as e:
            raise self._ap_old_server(e) from e
        return {"id": uid, "disabled": disabled}

    def admin_person_reset_password(self, b: dict) -> dict:
        """A new one-time password for someone who cannot get in (the school server makes it and it is shown once). The administration: anyone; IT: anyone but an administrator.
        The account's sessions end, and the step is a line in the log that the other administrators are told about."""
        c = self._ap()
        uid = str((b or {}).get("id") or "")
        if not uid:
            raise AppError("bad_request", "Choose a person.", status=400)
        if uid == self._cloud_cfg().get("uid"):
            raise AppError("admin_self_reset", "Change your own password in your account's settings.", status=409)
        rows = self._ap_select(c, "profiles", f"select=id,role&id=eq.{_q(uid, safe='')}")
        if not rows:
            raise AppError("not_found", "This person is not on the school server.", status=404)
        if rows[0]["role"] == "admin" and self._cloud_cfg().get("it"):
            raise AppError("it_cannot_reset_admin", "IT cannot reset an administrator's password.", status=403)
        try:
            pw = c.rpc("admin_reset_password", {"p_user": uid})
        except AppError as e:
            if (e.details or {}).get("http") == 403 or "administrator" in e.message.lower():
                raise AppError("it_cannot_reset_admin", "IT cannot reset an administrator's password.", status=403) from e
            raise self._ap_old_server(e) from e
        if isinstance(pw, list):
            pw = pw[0] if pw else ""
        return {"id": uid, "password": str(pw or "")}

    def admin_unseen(self) -> dict:
        """How many sensitive steps by the OTHER administrators (links of families, roles, accounts taken away, new passwords, printed codes) this person has not looked at yet."""
        c = self._ap()
        try:
            n = c.rpc("audit_unseen", {})
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
            return {"n": 0}
        if isinstance(n, list):
            n = n[0] if n else 0
        return {"n": int(n or 0)}

    def admin_seen(self) -> dict:
        c = self._ap()
        try:
            c.rpc("audit_mark_seen", {})
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                raise
        return {"n": 0}

    def _audit_note(self, action: str, target: str, key: str, detail: dict) -> None:
        """One line in the school's log for a step that is many rows (printing codes). Best effort: a server that does not have the function yet, or is down, leaves the step as it is."""
        try:
            self._cloud_client().rpc("note_audit", {"p_action": action, "p_target": target, "p_key": key, "p_detail": detail})
        except (AppError, AttributeError) as e:
            paths.note_problem("audit.note", e)

    # ------------------------------------------------------------ classes and subjects
    @staticmethod
    def _ap_unchanged(current: dict, was, fields: tuple, archived_key: str = "") -> None:
        """Two people in the administration on the same row: the editor sends the values it was showing («was»). If the server holds something else now, somebody saved
        in between, and this save would silently replace their work, so it is refused and the other person's values are returned. A caller that sends no «was» is not checked."""
        if not isinstance(was, dict):
            return
        now = {k: str(current.get(k) or "") for k in fields}
        if archived_key:
            now[archived_key] = bool(current.get("archived_at"))
        seen = {k: (bool(was.get(k)) if k == archived_key else str(was.get(k) or "")) for k in now if k in was}
        if any(seen[k] != now[k] for k in seen):
            raise AppError("changed_meanwhile", "Somebody else changed this a moment ago.", status=409, now=now)

    def admin_classes(self) -> dict:
        c = self._ap()
        rows = sorted(self._ap_select(c, "classes", "select=id,name,name_en,grade_id,archived_at&limit=500"), key=lambda r: class_key(r["id"]))
        try:                                                       # counted by the server; a server older than this view counts the rows itself
            counts = {r["class_id"]: r["students"] for r in c.select("class_student_counts", "select=class_id,students&limit=1000")}
        except AppError:
            counts = {}
            for s in self._ap_select(c, "students", "select=class_id&archived_at=is.null&limit=20000"):
                counts[s["class_id"]] = counts.get(s["class_id"], 0) + 1
        # the same name twice in one class is almost always the same child sent twice (two spellings, two computers): shown, so the administration can see where the doubled numbers come from
        twice: dict = {}
        try:
            seen: dict = {}
            for s in c.select("students", "select=class_id,display_name&archived_at=is.null&limit=20000"):
                n = norm_name(s.get("display_name") or "")
                if n:
                    seen[(s["class_id"], n)] = seen.get((s["class_id"], n), 0) + 1
            for (cid, _n), k in seen.items():
                if k > 1:
                    twice[cid] = twice.get(cid, 0) + 1
        except AppError:
            twice = {}
        return {"classes": [{**r, "archived": bool(r.get("archived_at")), "students": counts.get(r["id"], 0), "twice": twice.get(r["id"], 0)} for r in rows]}

    def admin_class_add(self, b: dict) -> dict:
        """Opens a class ahead of its students and timetables (for example next year's g4-d): its id is the grade and the letter, like the apps write it."""
        c = self._ap()
        grade, letter = str((b or {}).get("grade") or "").strip().lower(), str((b or {}).get("letter") or "").strip().lower()
        if not re.fullmatch(r"kg[12]|g([1-9]|1[0-2])", grade) or not re.fullmatch(r"[a-h]", letter):
            raise AppError("bad_request", "Choose the grade and the letter of the class.", status=400)
        cid = f"{grade}-{letter}"
        if self._ap_select(c, "classes", f"select=id&id=eq.{_q(cid, safe='')}"):
            raise AppError("duplicate", "This class is already there.", status=409)
        row = {"id": cid, "grade_id": grade}
        for k in ("name", "name_en"):
            if b.get(k):
                row[k] = _clean(b[k], 80)
        c.insert("classes", row)
        return {"id": cid}

    def admin_class_save(self, b: dict) -> dict:
        """Names a class (Arabic and English) or archives/restores it. A class is never deleted: its students, marks and timetables keep pointing to it."""
        c = self._ap()
        cid = str((b or {}).get("id") or "").strip()
        if not cid:
            raise AppError("bad_request", "Choose a class.", status=400)
        cur = self._ap_select(c, "classes", f"select=id,name,name_en,archived_at&id=eq.{_q(cid, safe='')}")
        if not cur:
            raise AppError("not_found", "This class is not on the school server yet.", status=404)
        self._ap_unchanged(cur[0], b.get("was"), ("name", "name_en"), "archived")
        patch = {}
        for k in ("name", "name_en"):
            if k in b:
                patch[k] = _clean(b[k], 80)
        if "archived" in b:
            patch["archived_at"] = datetime.now(timezone.utc).isoformat() if b["archived"] else None
        if patch:
            c.update("classes", f"id=eq.{_q(cid, safe='')}", patch)
        return {"id": cid, "changed": sorted(patch)}

    def admin_subjects(self) -> dict:
        c = self._ap()
        rows = self._ap_select(c, "subjects", "select=id,name,name_ar,name_en,department,archived_at&order=name&limit=1000")
        return {"subjects": [{**r, "archived": bool(r.get("archived_at"))} for r in rows]}

    def admin_subject_save(self, b: dict) -> dict:
        """Adds a subject or changes its names, department or archived state. «name» is what the timetables and marks use; changing it does not rewrite them, so it is a new subject."""
        c = self._ap()
        sid = str((b or {}).get("id") or "")
        patch = {}
        for k in ("name_ar", "name_en", "department"):
            if k in b:
                patch[k] = _clean(b[k], 80)
        if "archived" in b:
            patch["archived_at"] = datetime.now(timezone.utc).isoformat() if b["archived"] else None
        if not sid:
            name = _clean(b.get("name"), 80)
            if not name:
                raise AppError("bad_request", "Write the subject's name.", status=400)
            if any(r["name"].casefold() == name.casefold() for r in self._ap_select(c, "subjects", "select=name&limit=1000")):
                raise AppError("duplicate", "This subject is already there.", status=409)
            try:
                c.insert("subjects", {"name": name, **patch})
            except AppError as e:                                   # two people adding it at once: the server's own unique index says no
                if (e.details or {}).get("server_code") == "23505" or "duplicate key" in e.message.lower():
                    raise AppError("duplicate", "This subject is already there.", status=409) from e
                raise
            return {"id": "", "changed": ["name"]}
        if patch:
            cur = self._ap_select(c, "subjects", f"select=id,name_ar,name_en,department,archived_at&id=eq.{_q(sid, safe='')}")
            if cur:
                self._ap_unchanged(cur[0], b.get("was"), ("name_ar", "name_en", "department"), "archived")
            c.update("subjects", f"id=eq.{_q(sid, safe='')}", patch)
        return {"id": sid, "changed": sorted(patch)}

    # ------------------------------------------------------------ the log
    def admin_audit(self, q: dict | None = None) -> dict:
        c = self._ap()
        target = str((q or {}).get("target") or "")
        raw = str((q or {}).get("limit") or "")
        n = max(1, min(int(raw), 500)) if raw.isdigit() else 100
        flt = f"&target=eq.{_q(target, safe='')}" if target else ""
        rows = self._ap_select(c, "audit_log", f"select=id,at,actor_name,actor_role,action,target,key,detail&order=id.desc&limit={n}{flt}")
        sensitive = {"reset_password", "disable_account", "enable_account", "issue_codes", "reissue_code"}
        names = self._audit_names(c, rows)
        for r in rows:
            r["sensitive"] = r.get("action") in sensitive or r.get("target") in ("parent_students", "student_accounts", "user_roles")
            r["label"] = " · ".join(names.get(p, p) for p in str(r.get("key") or "").split("/") if p)
        return {"rows": rows}

    _UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
    _CODE = re.compile(r"s[0-9a-f]{10}")

    def _audit_names(self, c, rows: list) -> dict:
        """A line of the log names its row by the ids the server keeps (a person's uuid, a student's code). Here they become the names a person reads; anything not found stays as it is."""
        ids, codes = set(), set()
        for r in rows:
            for p in str(r.get("key") or "").split("/"):
                (ids if self._UUID.fullmatch(p) else codes if self._CODE.fullmatch(p) else set()).add(p)
        out: dict = {}
        def read(table, col, name, vals):
            vals = sorted(vals)
            for i in range(0, len(vals), 50):
                try:
                    for x in c.select(table, f"select={col},{name}&{col}=in.({','.join(vals[i:i + 50])})&limit=200"):
                        if x.get(name):
                            out.setdefault(x[col], x[name])
                except AppError:
                    return                                          # an older server, or no rights: the ids stay as they are
        if ids:
            read("profiles", "id", "full_name", ids)
            read("subjects", "id", "name", ids)
        if codes:
            read("students", "code", "display_name", codes)
        return out
