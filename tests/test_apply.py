"""Applications from the school page: the administration's list, the menu number, done and delete; only the administration reaches them."""
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from test_cover import _svc
from test_leave import LeaveServer

from app.core.errors import AppError

ID1 = "11111111-1111-4111-8111-111111111111"
ID2 = "22222222-2222-4222-8222-222222222222"
ROWS = [
    {"id": ID1, "kind": "student", "name": "Omar", "guardian": "Ali", "phone": "0100", "email": "", "want": "KG2", "notes": "", "status": "done", "at": "2026-10-27T08:00:00+00:00"},
    {"id": ID2, "kind": "teacher", "name": "Mona", "guardian": "", "phone": "0111", "email": "m@x.y", "want": "Math", "notes": "5 years", "status": "new", "at": "2026-10-26T08:00:00+00:00"},
]


class ApplyServer(LeaveServer):
    def __init__(self):
        super().__init__()
        self.t["applications"] = [dict(r) for r in ROWS]
        self.sent = []
        self.nocol = False             # a server that has not had schema.sql part 38: no column «support»

    def select(self, table, query):
        if table == "applications" and "support" in query and self.nocol:
            raise AppError("cloud", "column applications.support does not exist", status=400)
        return super().select(table, query)

    def delete(self, table, query):
        if table != "applications":
            return super().delete(table, query)
        self.sent.append(("delete", query))
        self.t[table] = [r for r in self.t[table] if "id=eq." + r["id"] != query]

    def rpc(self, name, params):
        if name != "set_application":
            return super().rpc(name, params)
        self.sent.append((name, params))
        for r in self.t["applications"]:
            if r["id"] == params["p_id"]:
                r["status"] = params["p_status"]


class TestApply(unittest.TestCase):
    def setUp(self):
        self.srv = ApplyServer()
        self.admin = _svc(self.srv, "admin")

    def test_the_new_ones_come_first_and_are_counted(self):
        out = self.admin.apply_overview()
        self.assertEqual([x["id"] for x in out["items"]], [ID2, ID1])        # the new teacher first although the student is newer
        self.assertEqual(out["new"], 1)
        self.assertEqual(self.admin.apply_pending(), {"n": 1})
        self.assertEqual(out["items"][0]["kind"], "teacher")

    def test_the_special_needs_answer_is_shown_and_an_old_server_still_lists(self):
        self.srv.t["applications"][0]["support"] = "inclusion"
        items = {x["id"]: x for x in self.admin.apply_overview()["items"]}
        self.assertEqual((items[ID1]["support"], items[ID2]["support"]), ("inclusion", ""))              # an application made before the question: no answer
        self.srv.t["applications"][0]["support"] = "made up"
        self.assertEqual({x["id"]: x for x in self.admin.apply_overview()["items"]}[ID1]["support"], "")  # nothing but the three answers
        self.srv.nocol = True
        self.assertEqual([x["id"] for x in self.admin.apply_overview()["items"]], [ID2, ID1])             # without the column: the list still comes

    def test_done_and_new_again_and_delete(self):
        self.admin.apply_mark({"id": ID2, "status": "done"})
        self.assertEqual(self.admin.apply_pending(), {"n": 0})
        self.admin.apply_mark({"id": ID2, "status": "new"})
        self.assertEqual(self.admin.apply_pending(), {"n": 1})
        self.admin.apply_delete({"id": ID2})
        self.assertEqual([x["id"] for x in self.admin.apply_overview()["items"]], [ID1])

    def test_only_a_real_id_and_status_reach_the_server(self):
        for call, bad in ((self.admin.apply_mark, {"id": "x", "status": "done"}), (self.admin.apply_mark, {"id": ID1, "status": "maybe"}), (self.admin.apply_mark, {}),
                          (self.admin.apply_delete, {"id": "x"}), (self.admin.apply_delete, {})):
            with self.assertRaises(AppError, msg=str(bad)) as e:
                call(bad)
            self.assertEqual(e.exception.code, "bad_request")
        self.assertEqual(self.srv.sent, [])

    def test_a_teacher_does_not_reach_the_list(self):
        t = _svc(self.srv, "teacher", "u-sara")
        for call in (t.apply_overview, t.apply_pending, lambda: t.apply_mark({"id": ID1, "status": "done"}), lambda: t.apply_delete({"id": ID1})):
            with self.assertRaises(AppError) as e:
                call()
            self.assertEqual(e.exception.code, "cloud_admin_only")

    def test_a_server_without_the_table_is_an_empty_list_and_other_trouble_is_shown(self):
        def lacks(*a, **k):
            raise AppError("cloud_error", "Could not find the table 'public.applications'", status=502, http=404, server_code="PGRST205")
        self.srv.select = lacks
        self.assertEqual(self.admin.apply_overview(), {"items": [], "new": 0, "no_table": True})
        self.assertEqual(self.admin.apply_pending(), {"n": 0})
        def broken(*a, **k):
            raise AppError("cloud_error", "boom", status=502, http=500)
        self.srv.select = broken
        for call in (self.admin.apply_overview, self.admin.apply_pending):
            with self.assertRaises(AppError):
                call()


if __name__ == "__main__":
    unittest.main()
