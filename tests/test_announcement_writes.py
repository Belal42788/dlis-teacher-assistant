"""Announcement writes against a server that is not updated yet, and the website tick."""
from unittest import mock
from helpers import AiCase
from app.core.errors import AppError
from app.server import announcements_service


AID = "22222222-2222-2222-2222-222222222222"


class WFake:
    def __init__(self, rows=None, fail_insert=False, old_server=False, no_site=False):
        self.rows, self.calls, self.fail_insert, self.old_server, self.no_site = rows or [], [], fail_insert, old_server, no_site

    def _old(self, row_or_q):
        text = row_or_q if isinstance(row_or_q, str) else " ".join(row_or_q)
        if self.no_site and "on_website" in text:
            raise AppError("cloud_error", "The server said no (400). Could not find the 'on_website' column of 'announcements' in the schema cache", status=502, http=400, server_code="PGRST204")
        if self.old_server and "_en" in text:
            raise AppError("cloud_error", "The server said no (400). Could not find the 'title_en' column of 'announcements' in the schema cache", status=502, http=400, server_code="PGRST204")

    def select(self, table, q):
        self.calls.append(("select", q)); self._old(q.split("&")[0]); return [dict(r) for r in self.rows]

    def insert(self, table, row):
        self.calls.append(("insert", row))
        if self.fail_insert:
            raise AppError("cloud_error", "The server said no (500).", status=502, http=500)
        self._old(row)

    def upsert(self, table, rows, on_conflict=""): [self.insert(table, r) for r in rows]; return rows

    def update(self, table, q, row): self.calls.append(("update", row)); self._old(row)
    def delete(self, table, q): self.calls.append(("delete", q))
    def upload(self, bucket, path, data, ctype): self.calls.append(("upload", path))
    def remove_object(self, bucket, path): self.calls.append(("remove", path))


class TestAnnouncementWrites(AiCase):
    def run_with(self, fake, fn):
        cfg = {"role": "admin", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake), \
                mock.patch.object(announcements_service, "_small_jpeg", return_value=b"jpg"):
            return fn()

    def test_a_picture_is_taken_back_out_of_storage_when_the_announcement_is_refused(self):
        f = WFake(fail_insert=True)
        with self.assertRaises(AppError):
            self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "a", "image": {"data_b64": "x"}}))
        up = [c[1] for c in f.calls if c[0] == "upload"]
        self.assertEqual(len(up), 1)
        self.assertEqual([c[1] for c in f.calls if c[0] == "remove"], up)

    def test_on_a_server_not_updated_yet_an_arabic_announcement_is_still_saved(self):
        f = WFake(old_server=True)
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "رحلة", "title_en": "", "body_en": ""}))
        inserts = [c[1] for c in f.calls if c[0] == "insert"]
        self.assertEqual(len(inserts), 2)                                          # refused once, then sent without the English columns
        self.assertNotIn("title_en", inserts[1]); self.assertEqual(inserts[1]["title"], "رحلة")

    def test_on_a_server_not_updated_yet_english_text_is_refused_with_the_reason(self):
        f = WFake(old_server=True)
        with self.assertRaises(AppError) as e:
            self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "رحلة", "title_en": "Trip"}))
        self.assertEqual((e.exception.code, e.exception.status), ("server_not_updated", 409))

    def test_on_a_server_not_updated_yet_an_announcement_can_be_edited_and_deleted(self):
        f = WFake([{"image_path": "ar.jpg", "title": "ع"}], old_server=True)
        self.run_with(f, lambda: self.svc.update_announcement(AID, {"title": "جديد", "title_en": ""}))
        self.assertEqual([c[1] for c in f.calls if c[0] == "update"][-1], {"title": "جديد"})
        self.run_with(f, lambda: self.svc.delete_announcement(AID))
        self.assertEqual([c[1] for c in f.calls if c[0] == "remove"], ["ar.jpg"])
        self.assertTrue([c for c in f.calls if c[0] == "delete"])

    def test_the_website_tick_only_travels_with_an_announcement_for_everyone(self):
        f = WFake([{"title": "t"}])
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "a", "on_website": True}))
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "parents", "title": "b", "on_website": True}))      # a ticked box on a parents-only notice is dropped
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "c", "on_website": "yes"}))         # only a real true counts
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "d"}))
        self.assertEqual([c[1].get("on_website") for c in f.calls if c[0] == "insert"], [True, False, False, None])
        self.run_with(f, lambda: self.svc.update_announcement(AID, {"audience": "staff"}))                                     # changing who it is for takes it off the website
        self.assertEqual([c[1] for c in f.calls if c[0] == "update"][-1], {"audience": "staff", "on_website": False})
        self.run_with(f, lambda: self.svc.update_announcement(AID, {"on_website": True}))
        self.assertEqual([c[1] for c in f.calls if c[0] == "update"][-1], {"on_website": True})

    def test_on_a_server_without_the_website_tick_the_rest_still_works(self):
        f = WFake([{"title": "x", "audience": "all"}], no_site=True)
        out = self.run_with(f, lambda: self.svc.list_announcements())
        self.assertEqual([r["on_website"] for r in out["items"]], [False])                                                    # read again without the column
        self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "a", "on_website": False}))
        self.assertNotIn("on_website", [c[1] for c in f.calls if c[0] == "insert"][-1])
        with self.assertRaises(AppError) as e:
            self.run_with(f, lambda: self.svc.post_announcement({"audience": "all", "title": "a", "on_website": True}))
        self.assertEqual((e.exception.code, e.exception.status), ("server_not_updated", 409))
