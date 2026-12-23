"""Batch N: the administration links a parent to a student by email, or removes a link."""
import re
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError

P1 = "11111111-1111-1111-1111-111111111111"
P2 = "22222222-2222-2222-2222-222222222222"


class Fake:
    def __init__(self):
        self.calls = []
        self.students = [{"code": "s1", "class_id": "g4-a", "display_name": "سارة"}, {"code": "s2", "class_id": "g4-a", "display_name": "عمر"}]
        self.parents = [{"parent_id": P1, "student_code": "s1"}]
        self.accounts = [{"user_id": P2, "student_code": "s2"}]
        self.profiles = [{"id": P1, "email": "mum@x.com", "role": "parent"}, {"id": P2, "email": "omar@x.com", "role": "parent"}, {"id": "t" * 8 + "-3333-3333-3333-333333333333", "email": "t@x.com", "role": "teacher"}]

    def select(self, table, q):
        if table == "students":
            code = re.search(r"code=eq\.([^&]+)", q)
            live = "archived_at=is.null" in q                       # the real server hides the students who left
            return [s for s in self.students if (not code or s["code"] == code.group(1)) and not (live and s.get("archived_at"))]
        if table == "parent_students":
            return list(self.parents)
        if table == "student_accounts":
            u = re.search(r"user_id=eq\.([^&]+)", q)
            return [a for a in self.accounts if not u or a["user_id"] == u.group(1)]
        if table == "profiles":
            m = re.search(r"email=eq\.([^&]+)", q)
            return [p for p in self.profiles if not m or p["email"] == m.group(1).replace("%40", "@")] if m else list(self.profiles)
        return []

    def upsert(self, table, rows, on): self.calls.append(("upsert", table, rows))
    def delete(self, table, q): self.calls.append(("delete", table, q))


class TestLinks(AiCase):
    def run_with(self, fn, role="admin", fake=None):
        fake = fake or Fake()
        cfg = {"role": role, "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return fn(), fake

    def test_only_the_administration(self):
        for fn in (lambda: self.svc.links_get("g4-a"), lambda: self.svc.link_add({"student_code": "s1", "email": "a@b.c"}), lambda: self.svc.link_remove({"student_code": "s1", "user_id": P1})):
            with self.assertRaises(AppError) as e:
                self.run_with(fn, role="teacher")
            self.assertEqual(e.exception.status, 403)

    def test_a_class_shows_each_student_with_the_parents_and_the_own_account(self):
        d, _ = self.run_with(lambda: self.svc.links_get("g4-a"))
        s1, s2 = d["students"]
        self.assertEqual([p["email"] for p in s1["parents"]], ["mum@x.com"]); self.assertIsNone(s1["account"])
        self.assertEqual(s2["parents"], []); self.assertEqual(s2["account"]["email"], "omar@x.com")

    def test_a_student_who_left_is_not_listed_as_if_current(self):
        fake = Fake()
        fake.students.append({"code": "s9", "class_id": "g4-a", "display_name": "ليلى", "archived_at": "2026-06-30"})
        d, _ = self.run_with(lambda: self.svc.links_get("g4-a"), fake=fake)
        self.assertEqual([x["code"] for x in d["students"]], ["s1", "s2"])

    def test_a_parent_is_linked_by_the_email_they_signed_up_with(self):
        d, f = self.run_with(lambda: self.svc.link_add({"student_code": "s2", "email": " MUM@x.com "}))
        self.assertEqual(next(c for c in f.calls if c[0] == "upsert")[2], [{"parent_id": P1, "student_code": "s2"}])
        self.assertEqual(len(d["students"]), 2)

    def test_the_wrong_kind_of_account_is_refused(self):
        for mail, code in (("nobody@x.com", "parent_not_found"), ("t@x.com", "not_a_parent"), ("omar@x.com", "is_a_student")):
            with self.assertRaises(AppError, msg=mail) as e:
                self.run_with(lambda m=mail: self.svc.link_add({"student_code": "s1", "email": m}))
            self.assertEqual(e.exception.code, code)
        with self.assertRaises(AppError) as e:
            self.run_with(lambda: self.svc.link_add({"student_code": "nope", "email": "mum@x.com"}))
        self.assertEqual(e.exception.code, "unknown_student")
        for bad in ("", "not an email"):
            with self.assertRaises(AppError):
                self.run_with(lambda b=bad: self.svc.link_add({"student_code": "s1", "email": b}))

    def test_a_link_is_removed_only_for_that_parent_and_student(self):
        _, f = self.run_with(lambda: self.svc.link_remove({"student_code": "s1", "user_id": P1}))
        self.assertEqual(f.calls[0], ("delete", "parent_students", f"parent_id=eq.{P1}&student_code=eq.s1"))
        _, f = self.run_with(lambda: self.svc.link_remove({"student_code": "s2", "user_id": P2, "account": True}))
        self.assertEqual(f.calls[0][1], "student_accounts")
        with self.assertRaises(AppError):
            self.run_with(lambda: self.svc.link_remove({"student_code": "s1", "user_id": "x' or 1=1"}))
