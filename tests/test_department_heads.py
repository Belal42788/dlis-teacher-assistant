"""A head of department: the administration names him (one of the departments written on the subjects), his program asks for the follow-up of his department,
and everything he gets back is filtered again here. The school server's own rules (tests/test_rls.py) are the real lock; these are the program's side."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service

TEACHER = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="t1", head_of="")
ADMIN = dict(url="https://x.supabase.co", key="k", mode="online", role="admin", uid="a1")


class Server:
    def __init__(self, head=""):
        self.head, self.calls, self.old = head, [], False
        self.t = {
            "subjects": [{"name": "ICT", "department": "Technology"}, {"name": "Math", "department": "Science"}, {"name": "Art", "department": ""}],
            "profiles": [{"id": "t1", "full_name": "Sara", "email": "s@x", "role": "teacher"}, {"id": "p1", "full_name": "P", "email": "p@x", "role": "parent"}],
            "user_roles": [], "staff": [{"user_id": "t1", "head_of": ""}],
            "teacher_status": [{"teacher_name": "Omar", "subject": "ict ", "week": 3, "trimester": 1, "done": 1, "total": 2, "progress_percent": 50, "items": [], "updated_at": "x"},
                               {"teacher_name": "Sara", "subject": "Math", "week": 3, "trimester": 1, "done": 2, "total": 2, "progress_percent": 100, "items": [], "updated_at": "x"},
                               {"teacher_name": "Nour", "subject": "Art", "week": 3, "trimester": 1, "done": 0, "total": 2, "progress_percent": 0, "items": [], "updated_at": "x"}],
            "followup_columns": [],
            "results": [{"subject": "ict", "trimester": 1, "student_code": "a", "avg_score": 70, "avg_max": 85, "final_score": 12, "final_max": 15},
                        {"subject": "ICT", "trimester": 1, "student_code": "b", "avg_score": 60, "avg_max": 85, "final_score": None, "final_max": 15},
                        {"subject": "Math", "trimester": 1, "student_code": "a", "avg_score": 10, "avg_max": 85, "final_score": 1, "final_max": 15}],
            "teacher_classes": [{"teacher_id": "o1", "teacher_name": "Omar", "subject": "ICT"}, {"teacher_id": "t1", "teacher_name": "Sara", "subject": "Math"}],
            "publications": [{"teacher_id": "o1", "class_id": "g4-a", "kind": "quiz", "title": "Quiz 1", "approved": False, "created_at": "2026-11-02T10:00:00Z"},
                             {"teacher_id": "t1", "class_id": "g5-a", "kind": "link", "title": "Math site", "approved": True, "created_at": "2026-11-03T10:00:00Z"}],
        }

    def rpc(self, name, params=None):
        if name == "my_head_of":
            if self.old:
                raise AppError("cloud_error", "gone", status=404, http=404)
            return self.head
        raise AssertionError(name)

    def head_of(self):
        return "" if self.old else self.head

    def select(self, table, query=""):
        if self.old and table == "staff":
            raise AppError("cloud_error", "column staff.head_of does not exist", status=502, http=400, server_code="42703")
        rows = [dict(r) for r in self.t[table]]
        for part in query.split("&"):                                # the filters the program really sends
            for col in ("id", "user_id"):
                if part.startswith(f"{col}=eq."):
                    rows = [r for r in rows if r.get(col) == part.split("=eq.")[1]]
        return rows

    def update(self, table, query, row):
        self.calls.append(("update", table, query, row))

    def insert(self, table, row):
        self.calls.append(("insert", table, row))
        return [row]


def _svc(cfg, srv):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": "ICT"})
    c = svc._cloud_cfg(); c.update(cfg); svc._cloud_save(c)
    svc._cloud_client = lambda: srv
    svc._calendar_service = lambda: type("C", (), {"position": lambda self, d: {"state": "in_term", "trimester": 1, "week": 3}})()
    return svc


class TestDepartmentPage(unittest.TestCase):
    def test_a_head_gets_the_results_and_files_of_his_department_only(self):
        d = _svc(dict(TEACHER, head_of="Technology"), Server(head="Technology")).department_status()
        self.assertEqual(d["results"], [{"subject": "ict", "trimester": 1, "students": 2, "avg_pct": 76.5, "final_pct": 80.0}])        # «ict» and «ICT» are one subject; Math (Science) is not his
        self.assertEqual([(f["teacher_name"], f["title"], f["approved"], f["created_at"]) for f in d["files"]], [("Omar", "Quiz 1", False, "2026-11-02")])

    def test_a_head_sees_only_the_teachers_of_his_department(self):
        svc = _svc(TEACHER, Server(head="Technology"))
        d = svc.department_status()
        self.assertEqual(d["department"], "Technology")
        self.assertEqual([r["teacher_name"] for r in d["rows"]], ["Omar"])            # «ict » matches «ICT»; Sara (Science) and Nour (no department) are not his
        self.assertEqual(svc.get_cloud()["head_of"], "Technology")                    # asked again, and remembered for the menu

    def test_the_menu_forgets_it_when_the_administration_takes_it_away(self):
        svc = _svc({**TEACHER, "head_of": "Technology"}, Server(head=""))
        self.assertEqual(svc.get_cloud()["head_of"], "Technology")
        with self.assertRaises(AppError) as e:
            svc.department_status()
        self.assertEqual((e.exception.code, e.exception.status), ("not_department_head", 403))
        self.assertEqual(svc.get_cloud()["head_of"], "")

    def test_nobody_else_gets_in(self):
        for cfg in ({**TEACHER, "role": "admin"}, {**TEACHER, "uid": ""}, {**TEACHER, "role": ""}):
            with self.assertRaises(AppError) as e:
                _svc(cfg, Server(head="Technology")).department_status()
            self.assertEqual(e.exception.code, "not_department_head")

    def test_a_server_that_is_not_updated_makes_nobody_a_head(self):
        srv = Server(head="Technology"); srv.old = True
        with self.assertRaises(AppError) as e:
            _svc(TEACHER, srv).department_status()
        self.assertEqual(e.exception.code, "not_department_head")


class TestTheClientMethod(unittest.TestCase):
    def test_it_asks_the_server_and_an_old_server_means_nobody(self):
        from app.core.cloud import Cloud as CloudClient

        class Ok:
            def rpc(self, name, params=None):
                return "  Science "

        class Old:
            def rpc(self, name, params=None):
                raise AppError("cloud_error", "no such function", status=404, http=404)

        class Nothing:
            def rpc(self, name, params=None):
                return None
        self.assertEqual(CloudClient.head_of(Ok()), "Science")
        self.assertEqual(CloudClient.head_of(Old()), "")
        self.assertEqual(CloudClient.head_of(Nothing()), "")


class TestNamingAHead(unittest.TestCase):
    def test_the_people_list_shows_who_heads_what_and_the_departments_to_choose_from(self):
        srv = Server(); srv.t["staff"] = [{"user_id": "t1", "head_of": "Science"}]
        d = _svc(ADMIN, srv).admin_people()
        self.assertEqual(d["departments"], ["Science", "Technology"])
        self.assertEqual({p["id"]: p["head_of"] for p in d["people"]}, {"t1": "Science", "p1": ""})

    def test_the_administration_names_a_head_and_removes_him(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        self.assertIn("head_of", svc.admin_person_save({"id": "t1", "head_of": " technology "})["changed"])
        self.assertEqual(srv.calls[-1], ("update", "staff", "user_id=eq.t1", {"head_of": "Technology"}))          # the department as it is written on the subjects
        srv.t["staff"] = [{"user_id": "t1", "head_of": "Technology"}]
        svc.admin_person_save({"id": "t1", "head_of": ""})
        self.assertEqual(srv.calls[-1], ("update", "staff", "user_id=eq.t1", {"head_of": ""}))
        srv.t["staff"] = [{"user_id": "t1", "head_of": ""}]
        n = len(srv.calls)
        self.assertNotIn("head_of", svc.admin_person_save({"id": "t1", "head_of": ""})["changed"])                  # already none: nothing is written
        self.assertEqual(len(srv.calls), n)

    def test_a_person_with_no_staff_row_gets_one(self):
        srv = Server(); srv.t["staff"] = []
        _svc(ADMIN, srv).admin_person_save({"id": "t1", "head_of": "Science"})
        self.assertEqual(srv.calls[-1], ("insert", "staff", {"user_id": "t1", "full_name": "Sara", "head_of": "Science"}))

    def test_a_department_nobody_wrote_on_a_subject_is_refused(self):
        with self.assertRaises(AppError) as e:
            _svc(ADMIN, Server()).admin_person_save({"id": "t1", "head_of": "Sports"})
        self.assertEqual(e.exception.code, "department_unknown")

    def test_a_family_member_is_never_a_head(self):
        srv = Server(); _svc(ADMIN, srv).admin_person_save({"id": "p1", "head_of": "Science"})
        self.assertEqual([c for c in srv.calls if c[1] == "staff"], [])

    def test_an_old_server_says_so(self):
        srv = Server(); srv.old = True
        with self.assertRaises(AppError) as e:
            _svc(ADMIN, srv).admin_person_save({"id": "t1", "head_of": "Science"})
        self.assertEqual(e.exception.code, "server_not_updated")
        self.assertEqual(len(_svc(ADMIN, srv).admin_people()["people"]), 2)          # the list itself still opens


if __name__ == "__main__":
    unittest.main()
