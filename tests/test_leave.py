"""Leave requests: a teacher asks, the administration answers, the teacher reads the answer; the checks of what may be asked and who may answer."""
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from test_cover import DAY, FakeServer, Fixed, _svc

from app.core.errors import AppError
from app.server import leave_service

ID1 = "11111111-1111-4111-8111-111111111111"
ID2 = "22222222-2222-4222-8222-222222222222"


class LeaveServer(FakeServer):
    """The school server for this page: the table, the insert the server's trigger completes, the delete by filter and the decide_leave function."""
    def __init__(self):
        super().__init__()
        self.t["leave_requests"] = []
        self.sent = []

    def insert(self, table, row):
        self.sent.append(row)
        row = {"id": ID1 if not self.t[table] else ID2, "teacher_name": "Sara", "status": "pending", "answer": "", "at": "2026-10-28T08:00:00+00:00", "decided_at": None, **row}
        self.t[table].append(row)
        return [row]

    def delete(self, table, query):
        q = dict(p.split("=", 1) for p in query.split("&"))
        self.t[table] = [r for r in self.t[table] if not all(str(r[k]) == v[3:] for k, v in q.items())]

    def rpc(self, name, params):
        self.sent.append((name, params))
        for r in self.t["leave_requests"]:
            if r["id"] == params["p_id"]:
                r.update(status=params["p_status"], answer=params["p_answer"], decided_at="2026-10-28T09:00:00+00:00")


class _Base(unittest.TestCase):
    def setUp(self):
        self.srv = LeaveServer()
        self._old = leave_service.date; leave_service.date = Fixed

    def tearDown(self):
        leave_service.date = self._old


class TestLeaveTeacher(_Base):
    def setUp(self):
        super().setUp()
        self.svc = _svc(self.srv, "teacher", "u-sara")

    def test_he_asks_for_one_day_or_several_and_reads_his_requests(self):
        r = self.svc.leave_ask({"from_day": "2026-10-30", "reason": "  family   matter \n"})
        self.assertEqual(self.srv.sent[-1], {"from_day": "2026-10-30", "to_day": "2026-10-30", "reason": "family matter"})      # the same day when no end; the spaces are tidied
        self.assertEqual(r["item"]["status"], "pending")
        self.svc.leave_ask({"from_day": DAY, "to_day": "2026-11-02", "reason": ""})
        mine = self.svc.leave_mine()
        self.assertTrue(mine["connected"])
        self.assertEqual(len(mine["items"]), 2)

    def test_the_days_are_checked_before_anything_is_sent(self):
        for bad in ({"from_day": "28/10"}, {"from_day": ""}, {"from_day": "2026-10-20"}, {"from_day": "2026-11-02", "to_day": "2026-11-01"}, {"from_day": DAY, "to_day": "2026-12-30"}):
            with self.assertRaises(AppError, msg=str(bad)) as e:
                self.svc.leave_ask(bad)
            self.assertEqual(e.exception.code, "bad_date")
        self.svc.leave_ask({"from_day": "2026-10-27"})            # yesterday still goes (the two clocks may differ)
        self.svc.leave_ask({"from_day": DAY, "to_day": "2026-12-27"})      # exactly 60 days
        self.assertEqual(len(self.srv.sent), 2)

    def test_a_long_reason_is_cut_and_he_takes_back_only_what_waits(self):
        self.svc.leave_ask({"from_day": DAY, "reason": "x" * 500})
        self.assertEqual(len(self.srv.sent[-1]["reason"]), 300)
        self.svc.leave_cancel(ID1)
        self.assertEqual(self.srv.t["leave_requests"], [])
        self.svc.leave_ask({"from_day": DAY})
        self.srv.t["leave_requests"][0]["status"] = "approved"
        self.svc.leave_cancel(ID1)                                  # the filter says "still waiting": an answered one stays
        self.assertEqual(len(self.srv.t["leave_requests"]), 1)
        with self.assertRaises(AppError):
            self.svc.leave_cancel("not-an-id")

    def test_the_administration_pages_are_not_his(self):
        for call in (self.svc.leave_overview, self.svc.leave_pending, lambda: self.svc.leave_decide({"id": ID1, "status": "approved"})):
            with self.assertRaises(AppError) as e:
                call()
            self.assertEqual(e.exception.code, "cloud_admin_only")

    def test_not_a_teacher_or_not_signed_in_cannot_ask(self):
        admin = _svc(self.srv, "admin")
        with self.assertRaises(AppError) as e:
            admin.leave_ask({"from_day": DAY})
        self.assertEqual(e.exception.code, "leave_teachers_only")
        self.assertEqual(admin.leave_mine(), {"connected": False, "items": []})
        out = _svc(self.srv, "")
        with self.assertRaises(AppError) as e:
            out.leave_ask({"from_day": DAY})
        self.assertEqual(e.exception.code, "cloud_signed_out")
        self.assertFalse(out.leave_mine()["connected"])

    def test_a_server_that_cannot_be_reached_or_lacks_the_table_means_not_connected_with_the_reason(self):
        def lacks(*a, **k):
            raise AppError("cloud_error", "Could not find the table 'public.leave_requests' in the schema cache", status=502, http=404, server_code="PGRST205")
        self.srv.select = lacks
        self.assertEqual(self.svc.leave_mine(), {"connected": False, "items": [], "problem": "cloud_error"})
        def other(*a, **k):
            raise AppError("bad_request", "boom", status=400)
        self.srv.select = other
        with self.assertRaises(AppError):                  # anything that is not a connection problem is shown
            self.svc.leave_mine()


class TestLeaveAdministration(_Base):
    def setUp(self):
        super().setUp()
        self.admin = _svc(self.srv, "admin")
        teacher = _svc(self.srv, "teacher", "u-sara")
        teacher.leave_ask({"from_day": "2026-10-30", "reason": "first"})
        teacher.leave_ask({"from_day": "2026-10-29", "reason": "second"})
        self.teacher = teacher

    def test_those_that_wait_come_first_and_are_counted(self):
        self.admin.leave_decide({"id": ID1, "status": "approved", "answer": "ok"})
        out = self.admin.leave_overview()
        self.assertEqual([x["status"] for x in out["items"]], ["pending", "approved"])
        self.assertEqual(out["pending"], 1)
        self.assertEqual(self.admin.leave_pending(), {"n": 1})

    def test_the_answer_reaches_the_teacher(self):
        self.admin.leave_decide({"id": ID2, "status": "rejected", "answer": " no   cover available "})
        self.assertEqual(self.srv.sent[-1], ("decide_leave", {"p_id": ID2, "p_status": "rejected", "p_answer": "no cover available"}))
        got = {x["id"]: x for x in self.teacher.leave_mine()["items"]}
        self.assertEqual((got[ID2]["status"], got[ID2]["answer"]), ("rejected", "no cover available"))
        self.assertEqual(got[ID1]["status"], "pending")

    def test_only_a_real_answer_about_a_real_id_is_sent(self):
        for bad in ({"id": "x", "status": "approved"}, {"id": ID1, "status": "pending"}, {"id": ID1, "status": "maybe"}, {"id": ID1}, {}):
            with self.assertRaises(AppError, msg=str(bad)) as e:
                self.admin.leave_decide(bad)
            self.assertEqual(e.exception.code, "bad_request")
        self.assertFalse(any(isinstance(x, tuple) for x in self.srv.sent))             # nothing reached the server
        self.admin.leave_decide({"id": ID1, "status": "approved", "answer": "x" * 500})
        self.assertEqual(len(self.srv.sent[-1][1]["p_answer"]), 200)

    def test_the_menu_number_is_zero_on_a_server_without_the_table(self):
        def lacks(*a, **k):
            raise AppError("cloud_error", "relation does not exist", status=502, http=404, server_code="42P01")
        self.srv.select = lacks
        self.assertEqual(self.admin.leave_pending(), {"n": 0})
        def broken(*a, **k):
            raise AppError("cloud_error", "boom", status=502, http=500)
        self.srv.select = broken
        with self.assertRaises(AppError):                  # a real server trouble is not hidden as "nothing waits"
            self.admin.leave_pending()


if __name__ == "__main__":
    unittest.main()
