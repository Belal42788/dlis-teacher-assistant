"""A teacher who is not linked to a class is told that (T9), and the timetable link is never made with an empty subject (T10)."""
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError


class Server:
    def __init__(self, links):
        self.links, self.inserted = links, []

    def select(self, table, q):
        if table == "students":
            return []                                                   # a teacher's view of a class they are not linked to: nothing
        if table == "teacher_classes":
            return [dict(r) for r in self.links if f"class_id=eq.{r['class_id']}" in q or "class_id=eq." not in q]
        return []

    def insert(self, table, row):
        self.inserted.append(row)
        return [row]


class TestSchoolLink(AiCase):
    def upload(self, srv, role="teacher"):
        cfg = {"role": role, "uid": "u1", "url": "http://x", "key": "k", "refresh": "r", "mode": "online"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv):
            return self.svc.grades_upload({"room_id": "g4-a", "trimester": 0, "week": 1})

    def test_not_linked_says_so_and_how_to_fix_it(self):
        self.svc.put_students("g4-a", ["Ali Omar"])
        with self.assertRaises(AppError) as cm:
            self.upload(Server(links=[]))
        self.assertEqual(cm.exception.code, "class_not_linked")
        self.assertIn("timetable", cm.exception.message.lower())

    def test_linked_but_nothing_on_the_server_keeps_the_old_message(self):
        self.svc.put_students("g4-a", ["Ali Omar"])
        with self.assertRaises(AppError) as cm:
            self.upload(Server(links=[{"class_id": "g4-a", "subject": "ICT"}]))
        self.assertEqual(cm.exception.code, "no_server_students")

    def test_no_subject_makes_no_link(self):
        self.svc.put_settings({"subject": "  "})
        tt = self.svc.store.load_timetable()
        tt.grid = {"Sunday": {"1": "g4-a"}}
        self.svc.store.save_timetable(tt)
        srv = Server(links=[])
        cfg = {"role": "teacher", "uid": "u1", "url": "http://x", "key": "k", "refresh": "r", "mode": "online"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv):
            out = self.svc.cloud_sync_classes()
        self.assertTrue(out["no_subject"])
        self.assertEqual(srv.inserted, [])
