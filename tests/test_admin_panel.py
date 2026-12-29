"""The administration panel: people and roles, classes, subjects and the log. Only the administration (and IT) reach it, and an older server is told apart from other failures."""
import urllib.parse

import helpers
from app.core.errors import AppError


class Srv:
    def __init__(self):
        self.t = {
            "profiles": [{"id": "a1", "full_name": "Mona Admin", "email": "mona@dlis.school", "role": "admin"},
                         {"id": "t1", "full_name": "Sara Emad", "email": "sara@dlis.school", "role": "teacher"},
                         {"id": "p1", "full_name": "", "email": "parent@mail.com", "role": "parent"}],
            "user_roles": [{"user_id": "a1", "role": "admin"}, {"user_id": "t1", "role": "teacher"}, {"user_id": "p1", "role": "parent"}],
            "classes": [{"id": "g4-a", "name": "", "name_en": "", "grade_id": "g4", "archived_at": None}],
            "students": [{"class_id": "g4-a"}, {"class_id": "g4-a"}],
            "subjects": [{"id": "s1", "name": "ICT", "name_ar": "", "name_en": "", "department": "", "archived_at": None}],
            "audit_log": [{"id": 2, "action": "update"}, {"id": 1, "action": "insert"}],
            "staff": [],
        }
        self.calls, self.queries = [], []
        self.t["class_student_counts"] = [{"class_id": "g4-a", "students": 21}]
        self.dup = False

    def select(self, table, query="select=*"):
        self.queries.append((table, query))
        rows = [dict(r) for r in self.t[table]]
        for part in query.split("&"):
            if part.startswith("id=eq."):
                rows = [r for r in rows if r.get("id") == urllib.parse.unquote(part[6:])]
            if part.startswith("user_id=eq."):
                rows = [r for r in rows if r.get("user_id") == part[11:]]
            if part.startswith("role=in."):
                keep = part[9:-1].split(",")
                rows = [r for r in rows if r["role"] in keep]
        return rows

    def update(self, table, query, row):
        self.calls.append(("update", table, query, row))
        if table == "profiles" and "role" in row:                       # what the server's own trigger does: the new main role is one of the person's roles, the old main one goes
            uid = query.split("=eq.")[1]
            old = next(p["role"] for p in self.t["profiles"] if p["id"] == uid)
            self.t["user_roles"] = [r for r in self.t["user_roles"] if (r["user_id"], r["role"]) != (uid, old)] + [{"user_id": uid, "role": row["role"]}]
    def insert(self, table, row):
        if self.dup:
            raise AppError("cloud_error", 'The server said no (409). duplicate key value violates unique constraint "subjects_name_key"', status=502, http=409, server_code="23505")
        self.calls.append(("insert", table, row)); return [row]
    def delete(self, table, query): self.calls.append(("delete", table, query))


class TestAdminPanel(helpers.AiCase):
    def login(self, role, server=None, **extra):
        self.srv = server or Srv()
        self.svc._cloud_client = lambda: self.srv
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role, **extra}

    def test_only_the_administration_and_it_come_in(self):
        for role, code, status in (("teacher", "cloud_admin_only", 403), ("parent", "cloud_admin_only", 403), ("", "cloud_signed_out", 401)):
            self.login(role)
            for call in (self.svc.admin_people, self.svc.admin_classes, self.svc.admin_subjects, self.svc.admin_audit, lambda: self.svc.admin_person_save({"id": "t1"}), lambda: self.svc.admin_class_save({"id": "g4-a"}), lambda: self.svc.admin_subject_save({"name": "x"})):
                with self.assertRaises(AppError) as e:
                    call()
                self.assertEqual((e.exception.code, e.exception.status), (code, status))
        self.login("admin", it=True)                                                       # IT reaches it as the administration
        self.assertEqual(len(self.svc.admin_people()["people"]), 2)

    def test_people_are_the_staff_and_a_search_finds_anyone(self):
        self.login("admin")
        got = self.svc.admin_people()
        self.assertEqual([p["name"] for p in got["people"]], ["Mona Admin", "Sara Emad"])
        self.assertIn("role=in.(admin,it,teacher)", self.srv.queries[0][1])               # a thousand parents are not listed by default
        self.assertEqual(got["people"][1]["roles"], ["teacher"])
        self.login("admin"); self.svc.admin_people({"q": "par,en(t)*"})
        q = urllib.parse.unquote(self.srv.queries[0][1])
        self.assertIn("email.ilike.*par en t*,", q)                                         # the search word cannot break the filter
        self.assertNotIn("role=in", q)

    def test_a_person_gets_a_new_role_and_other_roles_to_act_as(self):
        self.login("admin")
        r = self.svc.admin_person_save({"id": "t1", "role": "it", "name": " Sara   E. ", "roles": ["teacher", "parent", "bogus"]})
        self.assertEqual(r["changed"], ["full_name", "role", "roles"])
        self.assertEqual(self.srv.calls[0], ("update", "profiles", "id=eq.t1", {"role": "it", "full_name": "Sara E."}))
        self.assertIn(("insert", "user_roles", {"user_id": "t1", "role": "parent"}), self.srv.calls)
        self.assertIn(("insert", "user_roles", {"user_id": "t1", "role": "teacher"}), self.srv.calls)   # the old main role stays one she may act as
        self.assertNotIn("bogus", str(self.srv.calls))
        self.login("admin")
        self.svc.admin_person_save({"id": "a1", "roles": ["teacher"]})                       # the administrator also teaches
        self.assertEqual([c[:2] for c in self.srv.calls], [("insert", "user_roles")])
        self.login("admin"); self.srv.t["user_roles"].append({"user_id": "a1", "role": "parent"})
        self.svc.admin_person_save({"id": "a1", "roles": ["teacher"]})
        self.assertEqual(self.srv.calls[-1], ("delete", "user_roles", "user_id=eq.a1&role=eq.parent"))      # a role not listed any more is taken away; the main one never is
        self.assertNotIn("role=eq.admin", str(self.srv.calls))
        self.login("admin")
        self.assertEqual(self.svc.admin_person_save({"id": "t1"})["changed"], [])           # nothing asked, nothing written
        self.assertEqual(self.srv.calls, [])
        for bad in ({}, {"id": "t1", "role": "boss"}):
            with self.assertRaises(AppError) as e:
                self.svc.admin_person_save(bad)
            self.assertEqual(e.exception.status, 400)
        with self.assertRaises(AppError) as e:
            self.svc.admin_person_save({"id": "nobody"})
        self.assertEqual(e.exception.status, 404)

    def test_classes_are_named_and_archived_never_deleted(self):
        self.login("admin")
        got = self.svc.admin_classes()["classes"][0]
        self.assertEqual((got["id"], got["students"], got["archived"]), ("g4-a", 21, False))               # counted by the server, not by reading every student
        self.assertEqual([q[0] for q in self.srv.queries], ["classes", "class_student_counts", "students"])
        self.svc.admin_class_save({"id": "g4-a", "name": "  رابعة   أ ", "name_en": "Grade 4 A", "archived": True})
        c = self.srv.calls[0]
        self.assertEqual((c[0], c[1], c[2]), ("update", "classes", "id=eq.g4-a"))
        self.assertEqual((c[3]["name"], c[3]["name_en"]), ("رابعة أ", "Grade 4 A"))
        self.assertTrue(c[3]["archived_at"])
        self.svc.admin_class_save({"id": "g4-a", "archived": False})
        self.assertEqual(self.srv.calls[1][3], {"archived_at": None})
        with self.assertRaises(AppError) as e:
            self.svc.admin_class_save({"id": "zzz"})
        self.assertEqual(e.exception.status, 404)
        self.assertFalse([c for c in self.srv.calls if c[0] == "delete"])

    def test_two_administrators_renaming_the_same_class_the_second_is_refused(self):
        """T8: the editor sends what it was showing («was»); if the server holds something else, nothing is written and the other person's values come back."""
        self.login("admin")
        row = self.srv.t["classes"][0]
        was = {"name": row.get("name", ""), "name_en": row.get("name_en", ""), "archived": False}
        self.svc.admin_class_save({"id": "g4-a", "name": "First", "was": was})                              # the first administrator saves
        row["name"] = "First"                                                                               # (what the server now holds)
        before = len(self.srv.calls)
        with self.assertRaises(AppError) as e:
            self.svc.admin_class_save({"id": "g4-a", "name": "Second", "was": was})                         # the second still shows the old name
        self.assertEqual((e.exception.code, e.exception.status, e.exception.details["now"]["name"]), ("changed_meanwhile", 409, "First"))
        self.assertEqual(len(self.srv.calls), before)                                                       # nothing was written
        self.svc.admin_class_save({"id": "g4-a", "name": "Second", "was": {**was, "name": "First"}})        # after looking at theirs it goes through
        self.assertEqual(self.srv.calls[-1][3]["name"], "Second")

    def test_subjects_are_added_once_and_edited(self):
        self.login("admin")
        self.svc.admin_subject_save({"name": " Science ", "name_ar": "علوم", "department": "Science"})
        self.assertEqual(self.srv.calls[0], ("insert", "subjects", {"name": "Science", "name_ar": "علوم", "department": "Science"}))
        with self.assertRaises(AppError) as e:
            self.svc.admin_subject_save({"name": "ict"})
        self.assertEqual((e.exception.code, e.exception.status), ("duplicate", 409))
        with self.assertRaises(AppError):
            self.svc.admin_subject_save({"name": "  "})
        self.svc.admin_subject_save({"id": "s1", "name_en": "Computing", "archived": True})
        self.assertEqual(self.srv.calls[1][:3], ("update", "subjects", "id=eq.s1"))
        self.assertEqual(self.srv.calls[1][3]["name_en"], "Computing")

    def test_the_log_comes_newest_first_and_a_limit_cannot_be_abused(self):
        self.login("admin")
        self.assertEqual([r["id"] for r in self.svc.admin_audit({"limit": "2", "target": "classes"})["rows"]], [2, 1])
        self.assertIn("limit=2&target=eq.classes", self.srv.queries[-1][1])
        self.svc.admin_audit({"limit": "999999"})
        self.assertIn("limit=500", self.srv.queries[-1][1])

    def test_an_older_server_is_named_and_other_failures_are_shown(self):
        class Old(Srv):
            def __init__(self, err): super().__init__(); self.err = err
            def select(self, table, query="select=*"): raise self.err
        self.login("admin", Old(AppError("cloud_error", "Could not find the table 'public.audit_log' in the schema cache", status=502, http=404, server_code="PGRST205")))
        with self.assertRaises(AppError) as e:
            self.svc.admin_audit()
        self.assertEqual((e.exception.code, e.exception.status), ("server_not_updated", 409))
        self.login("admin", Old(AppError("cloud_error", "permission denied", status=502, http=403)))
        with self.assertRaises(AppError) as e:
            self.svc.admin_audit()
        self.assertEqual(e.exception.code, "cloud_error")

    def test_the_log_limit_is_a_number_or_the_default(self):
        self.login("admin")
        for raw, expect in (("abc", "limit=100"), ("", "limit=100"), ("-5", "limit=100"), ("0", "limit=1"), ("7", "limit=7")):
            self.svc.admin_audit({"limit": raw})
            self.assertIn(expect, self.srv.queries[-1][1], raw)

    def test_an_administrator_cannot_take_their_own_administration_away(self):
        self.login("admin", uid="a1")
        with self.assertRaises(AppError) as e:
            self.svc.admin_person_save({"id": "a1", "role": "teacher"})
        self.assertEqual((e.exception.code, e.exception.status), ("admin_self_demote", 409))
        self.assertEqual(self.srv.calls, [])
        self.svc.admin_person_save({"id": "a1", "name": "Mona A.", "roles": ["teacher"]})              # anything else about themselves is fine
        self.assertEqual(self.srv.calls[0][3], {"full_name": "Mona A."})
        self.login("admin", uid="a1"); self.srv.t["profiles"].append({"id": "a2", "full_name": "Second", "email": "s@x", "role": "admin"})
        self.svc.admin_person_save({"id": "a2", "role": "teacher"})                                    # another administrator can step down (the server keeps one)
        self.assertEqual(self.srv.calls[0][3], {"role": "teacher"})

    def test_two_people_adding_the_same_subject_get_the_friendly_answer(self):
        self.login("admin"); self.srv.dup = True
        with self.assertRaises(AppError) as e:
            self.svc.admin_subject_save({"name": "History"})
        self.assertEqual((e.exception.code, e.exception.status), ("duplicate", 409))

    def test_a_line_of_the_log_names_its_row_by_the_people_and_students_it_is_about(self):
        self.login("admin")
        sara, subj = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
        self.srv.t["profiles"].append({"id": sara, "full_name": "Sara Emad"})
        self.srv.t["subjects"].append({"id": subj, "name": "Robotics"})
        self.srv.t["students"].append({"code": "s0123456789", "display_name": "Ali Hassan", "class_id": "g4-a"})
        self.srv.t["audit_log"] = [{"id": 4, "action": "insert", "target": "teacher_classes", "key": f"{sara}/g4-a/ICT"},
                                   {"id": 3, "action": "insert", "target": "parent_students", "key": f"{sara}/s0123456789"},
                                   {"id": 2, "action": "update", "target": "subjects", "key": subj},
                                   {"id": 1, "action": "update", "target": "classes", "key": "g4-a"}]
        labels = [r["label"] for r in self.svc.admin_audit()["rows"]]
        self.assertEqual(labels, ["Sara Emad · g4-a · ICT", "Sara Emad · Ali Hassan", "Robotics", "g4-a"])

    def test_a_name_sent_twice_in_one_class_is_pointed_out(self):
        self.login("admin")
        self.srv.t["students"] = [{"class_id": "g4-a", "display_name": "علي  أحمد"}, {"class_id": "g4-a", "display_name": "علي أحمد"}, {"class_id": "g4-a", "display_name": "منى"}]
        self.assertEqual(self.svc.admin_classes()["classes"][0]["twice"], 1)

    def test_a_class_is_opened_ahead_by_grade_and_letter_and_never_twice(self):
        self.login("admin")
        self.assertEqual(self.svc.admin_class_add({"grade": "g5", "letter": "B", "name": " الخامس ب "}), {"id": "g5-b"})
        ins = [c for c in self.srv.calls if c[0] == "insert"][0]
        self.assertEqual((ins[1], ins[2]), ("classes", {"id": "g5-b", "grade_id": "g5", "name": "الخامس ب"}))
        for bad in ({"grade": "g13", "letter": "a"}, {"grade": "g5", "letter": "z"}, {"grade": "", "letter": ""}):
            with self.assertRaises(AppError) as e:
                self.svc.admin_class_add(bad)
            self.assertEqual(e.exception.status, 400)
        with self.assertRaises(AppError) as e:
            self.svc.admin_class_add({"grade": "g4", "letter": "a"})                            # g4-a is already there
        self.assertEqual((e.exception.code, e.exception.status), ("duplicate", 409))

    def test_an_older_server_without_the_counts_view_still_counts(self):
        class NoView(Srv):
            def select(self, table, query="select=*"):
                if table == "class_student_counts":
                    raise AppError("cloud_error", "Could not find the table", status=502, http=404, server_code="PGRST205")
                return super().select(table, query)
        self.login("admin", NoView())
        self.assertEqual(self.svc.admin_classes()["classes"][0]["students"], 2)
