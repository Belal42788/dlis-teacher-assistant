"""Pressing «save» again after a bad connection must never make a second announcement or a second shared file (M13, M14, M16 of the 13 Dec list)."""
import unittest
from unittest import mock

from helpers import AiCase   # sets the import path and blocks the real internet
from app.core.errors import AppError
from app.server import announcements_service

ADMIN = {"role": "admin", "url": "http://x", "key": "k", "refresh": "r", "uid": "u1"}


class Server:
    """A school server that keeps rows by id. lose_answers=N: the next N saves REALLY land but the answer never comes back. reads_down: every read fails."""
    def __init__(self):
        self.tables, self.lose_answers, self.reads_down, self.removed, self.uploaded = {}, 0, False, [], []

    def upsert(self, table, rows, on_conflict=""):
        assert on_conflict == "id", "a save that carries its own id must say so"
        for r in rows:
            self.tables.setdefault(table, {})[r["id"]] = {**self.tables.get(table, {}).get(r["id"], {}), **r}
        if self.lose_answers:
            self.lose_answers -= 1
            raise AppError("cloud_offline", "The server's answer was cut off.", status=502)
        return rows

    def select(self, table, q):
        if self.reads_down:
            raise AppError("cloud_offline", "Could not reach the server.", status=502)
        rows = list(self.tables.get(table, {}).values())
        if "&id=eq." in q:
            rows = [r for r in rows if r["id"] == q.split("&id=eq.")[1].split("&")[0]]
        return [dict(r) for r in rows]

    def upload(self, bucket, path, data, ctype): self.uploaded.append(path)
    def remove_object(self, bucket, path): self.removed.append(path); return True
    def delete(self, table, q): self.tables[table].pop(q.split("eq.")[1], None)
    def update(self, table, q, row): self.tables[table][q.split("eq.")[1]].update(row)


class TestSavesAreRepeatable(AiCase):
    def run_with(self, srv, fn, cfg=ADMIN):
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv), \
                mock.patch.object(announcements_service, "_small_jpeg", return_value=b"jpg"):
            return fn()

    # ---------------------------------------------------------------- announcements (M13)
    def test_an_announcement_whose_answer_was_lost_is_saved_and_no_error_is_shown(self):
        srv = Server(); srv.lose_answers = 1
        out = self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "Trip", "client_id": "11111111-1111-4111-8111-111111111111"}))
        self.assertEqual(len(srv.tables["announcements"]), 1)
        self.assertEqual(out["saved"], "11111111-1111-4111-8111-111111111111")          # the one look after the lost answer found it: this is a success (M16)

    def test_pressing_post_again_after_an_unknown_outcome_never_adds_a_second_one(self):
        srv = Server(); srv.lose_answers = 1; srv.reads_down = True                     # the answer was lost AND the server cannot be asked right now
        body = {"audience": "all", "title": "Trip", "image": {"data_b64": "x"}, "client_id": "22222222-2222-4222-8222-222222222222"}
        with self.assertRaises(AppError) as cm:
            self.run_with(srv, lambda: self.svc.post_announcement(body))
        self.assertEqual(cm.exception.code, "cloud_offline")
        self.assertEqual(srv.removed, [])                                              # it may be there: its picture must not be taken out of storage
        srv.reads_down = False
        self.run_with(srv, lambda: self.svc.post_announcement(body))                    # the second press, the same form
        self.assertEqual(len(srv.tables["announcements"]), 1)

    def test_a_refused_announcement_still_takes_its_picture_back(self):
        srv = Server()
        srv.upsert = mock.Mock(side_effect=AppError("cloud_error", "The server said no (403).", status=502, http=403))
        with self.assertRaises(AppError):
            self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "T", "image": {"data_b64": "x"}}))
        self.assertEqual(srv.removed, srv.uploaded)

    def test_two_different_forms_make_two_announcements(self):
        srv = Server()
        self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "A"}))
        self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "A"}))
        self.assertEqual(len(srv.tables["announcements"]), 2)                           # no id from the form: each post is its own

    def test_a_bad_id_from_the_form_is_ignored(self):
        srv = Server()
        self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "A", "client_id": "../../x"}))
        self.assertTrue(all(len(i) == 36 for i in srv.tables["announcements"]))

    def test_the_list_that_cannot_be_read_after_a_save_is_not_an_error(self):
        srv = Server()
        real = srv.upsert
        def save_then_go_down(*a, **k):
            r = real(*a, **k); srv.reads_down = True; return r
        srv.upsert = save_then_go_down
        out = self.run_with(srv, lambda: self.svc.post_announcement({"audience": "all", "title": "A"}))
        self.assertEqual(len(srv.tables["announcements"]), 1)
        self.assertTrue(out["saved"])

    # ---------------------------------------------------------------- shared files (M14)
    def _pub(self, **kw):
        return {"class_ids": ["g4-a", "g4-b"], "kind": "link", "title": "Video", "url": "https://youtu.be/x", **kw}

    def test_sharing_again_after_a_lost_answer_gives_the_same_items(self):
        srv = Server(); srv.lose_answers = 1
        first = self._pub(client_id="33333333-3333-4333-8333-333333333333")
        srv.reads_down = True                                                           # cannot confirm either
        with self.assertRaises(AppError):
            self.run_with(srv, lambda: self.svc.add_publication(first), {**ADMIN, "role": "teacher"})
        srv.reads_down = False
        out = self.run_with(srv, lambda: self.svc.add_publication(first), {**ADMIN, "role": "teacher"})
        self.assertEqual(len(srv.tables["publications"]), 2)                            # one per class, not four
        self.assertEqual(sorted(out["ids"]), ["g4-a", "g4-b"])
        self.assertEqual(sorted(out["ids"].values()), sorted(srv.tables["publications"]))

    def test_the_items_tell_their_ids_even_when_the_list_cannot_be_read_afterwards(self):
        srv = Server()
        real = srv.upsert
        def save_then_go_down(*a, **k):
            r = real(*a, **k); srv.reads_down = True; return r
        srv.upsert = save_then_go_down
        out = self.run_with(srv, lambda: self.svc.add_publication(self._pub()), {**ADMIN, "role": "teacher"})
        self.assertEqual(len(out["ids"]), 2)                                            # the caller no longer has to find them again by reading everything

    def test_the_library_share_button_pressed_twice_shares_once(self):
        self.svc.build_structure({"g4": ["A"]})
        q = self.svc.make_quiz({"grade_id": "g4", "trimester": 0, "week": 8, "number": 1, "text": "1. Q?\na) x\nb) y\nAnswer: a"})
        rel = q["rel"].replace("\\", "/")
        pid = next(i for i in self.svc.library_list()["items"] if i["rel"] == rel)["places"][0]["id"]
        srv = Server(); srv.lose_answers = 1; srv.reads_down = True
        share = lambda: self.svc.library_share({"rel": rel, "pid": pid, "class_id": "g4-a", "public": True, "visible_from": "2026-11-05"})
        with self.assertRaises(AppError):
            self.run_with(srv, share, {**ADMIN, "role": "teacher"})
        srv.reads_down = False
        self.run_with(srv, share, {**ADMIN, "role": "teacher"})
        self.assertEqual(len(srv.tables["publications"]), 1)                           # the parent sees the file once


if __name__ == "__main__":
    unittest.main()
