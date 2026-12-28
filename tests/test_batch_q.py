"""Batch Q: the smaller faults from the outside review - who is signed in, announcement pictures and old servers, grade labels, certificates for an empty
class, a part list sent in pieces, and a teacher booked in two places at once."""
from unittest import mock

from helpers import AiCase
from app.core import results as R
from app.core.cloud import Cloud
from app.core.errors import AppError
from app.server import announcements_service

from test_batch_m import AdminFake
from test_batch_p import TeacherCase

AID = "22222222-2222-2222-2222-222222222222"


class TestWhoIsSignedIn(AiCase):
    def test_a_failed_user_lookup_never_returns_somebody_elses_profile(self):
        calls = []

        def call(self, method, path, body=None, token=None, **kw):
            calls.append(path)
            if path.startswith("/auth/v1/user"):
                raise AppError("cloud_offline", "no")
            return [{"role": "admin", "full_name": "Somebody else"}]          # what an administrator's unfiltered profile list starts with
        with mock.patch.object(Cloud, "_call", call), mock.patch.object(Cloud, "_token", lambda self: "T"):
            with self.assertRaises(AppError):
                Cloud("http://x", "k", "r").role()
        self.assertFalse([p for p in calls if "profiles" in p])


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


class TestGradeLabels(AiCase):
    def test_a_scale_is_checked_before_it_is_saved(self):
        good = R.validate_scale([{"min": "60", "ar": "ناجح", "en": "Pass"}, {"min": 0, "ar": "راسب", "en": "Fail"}, {"min": 90, "ar": "ممتاز", "en": ""}])
        self.assertEqual([(r["min"], r["en"]) for r in good], [(90, "ممتاز"), (60, "Pass"), (0, "Fail")])
        for bad in ([{"min": 90, "ar": "ممتاز"}, {"min": 60, "ar": "ناجح"}],                                 # nothing starts at 0
                    [{"min": 0, "ar": "ناجح"}, {"min": 75, "ar": "جيد"}, {"min": 75, "ar": "جيد جدًا"}],       # two at the same percentage
                    [], [{"min": 0, "ar": ""}], [{"min": "x", "ar": "a"}], [{"min": 120, "ar": "a"}, {"min": 0, "ar": "b"}],
                    [{"min": i, "ar": "x"} for i in range(11)]):
            with self.assertRaises(AppError, msg=str(bad)) as e:
                R.validate_scale(bad)
            self.assertEqual(e.exception.code, "scale_invalid")

    def test_saving_a_bad_scale_changes_nothing_on_the_server(self):
        f = AdminFake()
        with self.assertRaises(AppError):
            self.svc_run(f, lambda: self.svc.results_scale_put({"scale": [{"min": 90, "ar": "ممتاز"}, {"min": 60, "ar": "ناجح"}]}))
        self.assertFalse([c for c in f.calls if c[1] == "school_settings"])

    def svc_run(self, fake, fn):
        cfg = {"role": "admin", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=fake):
            return fn()

    def test_certificates_are_refused_for_a_class_with_no_results(self):
        f = AdminFake(); f.results = [r for r in f.results if r["student_code"] == "s9"]            # only another class has results
        with self.assertRaises(AppError) as e:
            self.svc_run(f, lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0}))
        self.assertEqual(e.exception.code, "results_none")


class TestPartsSentInPieces(AiCase):
    def test_a_part_sent_without_a_mark_keeps_the_mark_it_has_and_a_part_not_sent_is_taken_away(self):
        self.svc.grade_parts_put({"parts": [{"key": "behavior", "max": 12}, {"key": "homework", "max": 18}, {"key": "quiz", "max": 20}]})
        out = self.svc.grade_parts_put({"parts": [{"key": "homework"}, {"key": "quiz", "max": 25}]})["parts"]
        self.assertEqual({p["key"]: p["max"] for p in out}, {"homework": 18, "quiz": 25})


class CF:
    def __init__(self, rows): self.rows = rows
    def select(self, table, q): return list(self.rows)


class TestOneTeacherTwoPlaces(AiCase):
    def clashes(self, mine, others):
        return type(self.svc)._teacher_clashes(CF(others), "g4-a", mine)

    def test_two_lessons_that_overlap_on_the_clock_clash_even_with_different_period_numbers(self):
        mine = [{"day": "Sunday", "period": "4", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "sara  emad", "start_time": "10:30", "end_time": "11:10"}]
        self.assertEqual([(c["class_id"], c["period"]) for c in self.clashes(mine, other)], [("kg1-a", "3")])

    def test_the_same_period_number_on_a_different_clock_is_not_a_clash(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "09:30", "end_time": "10:10"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        self.assertEqual(self.clashes(mine, other), [])

    def test_without_clock_times_the_period_number_decides_as_before(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "", "end_time": ""}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "3", "teacher": "Sara Emad"}, {"class_id": "g5-a", "day": "Sunday", "period": "4", "teacher": "Sara Emad"},
                 {"class_id": "g6-a", "day": "Monday", "period": "3", "teacher": "Sara Emad"}]
        self.assertEqual([c["class_id"] for c in self.clashes(mine, other)], ["kg1-a"])

    def test_back_to_back_lessons_do_not_clash(self):
        mine = [{"day": "Sunday", "period": "3", "teacher": "Sara Emad", "start_time": "10:15", "end_time": "10:55"}]
        other = [{"class_id": "kg1-a", "day": "Sunday", "period": "4", "teacher": "Sara Emad", "start_time": "10:55", "end_time": "11:35"}]
        self.assertEqual(self.clashes(mine, other), [])


# TeacherCase is imported only so its module-level helpers stay shared; it adds no tests here
del TeacherCase
