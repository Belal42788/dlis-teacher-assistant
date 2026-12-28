"""Batch L: an announcement has an Arabic side and an English side (title, text, picture); one side is enough."""
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError
from app.server import announcements_service

AID = "11111111-1111-1111-1111-111111111111"


class Fake:
    def __init__(self, rows=None, old_server=False, broken=False):
        self.rows, self.calls, self.old_server, self.broken = rows or [], [], old_server, broken

    def select(self, table, q):
        self.calls.append(("select", q))
        if self.old_server and "title_en" in q.split("&")[0]:
            # exactly what app/core/cloud.py raises when the server has an older schema.sql: PostgREST answers 400 with Postgres' 42703
            raise AppError("cloud_error", "The server said no (400). column announcements.title_en does not exist", status=502, http=400, server_code="42703")
        if self.broken and "title_en" in q.split("&")[0]:
            # the server is up and the Arabic columns are fine; only the question that asks for the English columns is answered with a 500
            raise AppError("cloud_error", "The server said no (500). internal server error", status=502, http=500, server_code="")
        return [dict(r) for r in self.rows]

    def insert(self, table, row): self.calls.append(("insert", row))
    def upsert(self, table, rows, on_conflict=""): [self.insert(table, r) for r in rows]; return rows
    def update(self, table, q, row): self.calls.append(("update", row))
    def delete(self, table, q): self.calls.append(("delete", q))
    def upload(self, bucket, path, data, ctype): self.calls.append(("upload", path))
    def remove_object(self, bucket, path): self.calls.append(("remove", path))


class TestAnnouncementsBatchL(AiCase):
    def run_with(self, fake, fn, role="admin"):
        cfg = {"role": role, "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake), \
                mock.patch.object(announcements_service, "_small_jpeg", return_value=b"jpg"):
            return fn()

    def post(self, fake, **b):
        return self.run_with(fake, lambda: self.svc.post_announcement({"audience": "all", **b}))

    def test_one_language_is_enough_and_both_can_be_given(self):
        f = Fake(); self.post(f, title_en="  Trip   day ", body_en="Bring food")
        row = next(c[1] for c in f.calls if c[0] == "insert")
        self.assertEqual((row["title"], row["title_en"], row["body_en"]), ("", "Trip day", "Bring food"))
        f = Fake(); self.post(f, title="رحلة", title_en="Trip")
        row = next(c[1] for c in f.calls if c[0] == "insert")
        self.assertEqual((row["title"], row["title_en"]), ("رحلة", "Trip"))
        with self.assertRaises(AppError):
            self.post(Fake(), title="  ", title_en="")

    def test_each_side_has_its_own_picture(self):
        f = Fake(); self.post(f, title="a", image={"data_b64": "x"}, image_en={"data_b64": "y"})
        row = next(c[1] for c in f.calls if c[0] == "insert")
        self.assertTrue(row["image_path"].endswith(".jpg") and row["image_path_en"].endswith(".jpg"))
        self.assertNotEqual(row["image_path"], row["image_path_en"])
        self.assertEqual(len([c for c in f.calls if c[0] == "upload"]), 2)

    def test_changing_one_side_leaves_the_other_alone_and_removes_the_old_picture(self):
        old = {"image_path": "ar.jpg", "image_path_en": "en.jpg", "title": "عنوان", "title_en": "Title"}
        f = Fake([old])
        self.run_with(f, lambda: self.svc.update_announcement(AID, {"title_en": "New title", "remove_image_en": True}))
        row = next(c[1] for c in f.calls if c[0] == "update")
        self.assertEqual(row, {"title_en": "New title", "image_path_en": ""})      # the Arabic side is untouched
        self.assertEqual([c[1] for c in f.calls if c[0] == "remove"], ["en.jpg"])

    def test_an_update_cannot_leave_the_announcement_without_any_title(self):
        f = Fake([{"image_path": "", "image_path_en": "", "title": "", "title_en": "Title"}])
        with self.assertRaises(AppError):
            self.run_with(f, lambda: self.svc.update_announcement(AID, {"title_en": ""}))
        self.assertFalse([c for c in f.calls if c[0] == "update"])

    def test_delete_removes_both_pictures(self):
        f = Fake([{"image_path": "ar.jpg", "image_path_en": "en.jpg"}])
        self.run_with(f, lambda: self.svc.delete_announcement(AID))
        self.assertEqual(sorted(c[1] for c in f.calls if c[0] == "remove"), ["ar.jpg", "en.jpg"])

    def test_the_list_gives_picture_links_for_both_sides_and_works_on_an_old_server(self):
        row = {"id": AID, "title": "ع", "body": "", "audience": "all", "starts_on": "2020-01-01", "ends_on": None, "created_at": "", "image_path": "ar.jpg"}
        out = self.run_with(Fake([row]), lambda: self.svc.list_announcements())
        it = out["items"][0]
        self.assertTrue(it["image_url"].endswith("/announce/ar.jpg")); self.assertEqual((it["image_url_en"], it["title_en"]), ("", ""))
        old = self.run_with(Fake([row], old_server=True), lambda: self.svc.list_announcements())
        self.assertTrue(old["connected"]); self.assertEqual(old["items"][0]["title"], "ع")

    def test_a_broken_server_is_not_mistaken_for_an_old_one(self):
        """A 500 must reach the teacher as a problem. Before this, every failure fell back to the Arabic-only question, which
        succeeded on a server that was otherwise fine: the English side of the news simply vanished and nobody was told."""
        f = Fake(broken=True)
        out = self.run_with(f, lambda: self.svc.list_announcements())
        self.assertEqual((out["connected"], out["items"], out["problem"]), (False, [], "cloud_error"))
        self.assertEqual(len([c for c in f.calls if c[0] == "select"]), 1)        # it did not quietly ask again without the English columns

    def test_an_english_announcement_reaches_the_list_and_the_page(self):
        row = {"id": AID, "title": "رحلة", "title_en": "School trip", "body": "أحضر طعامًا", "body_en": "Bring food", "audience": "all",
               "starts_on": "2026-11-28", "ends_on": "", "created_at": "2026-11-28T07:00:00Z", "image_path": "ar.jpg", "image_path_en": "en.jpg"}
        out = self.run_with(Fake([row]), lambda: self.svc.list_announcements())
        it = out["items"][0]
        self.assertEqual((it["title"], it["title_en"], it["body_en"]), ("رحلة", "School trip", "Bring food"))
        self.assertTrue(it["image_url_en"].endswith("/announce/en.jpg"))
