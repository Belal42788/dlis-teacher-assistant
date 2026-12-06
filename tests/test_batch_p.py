"""Batch P: results must not reach the families wrongly - publishing a class that is not complete, a subject kept twice, a student who left,
two teachers of one subject, and a half-written weekly upload."""
import re
import urllib.parse
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError

ME = "u-me"


def _match(row, q):
    for col, vals in urllib.parse.parse_qs(q).items():
        if col in ("select", "limit", "order", "offset"):
            continue
        v = vals[0]
        got = str(row.get(col))
        if v.startswith("eq.") and got != v[3:]:
            return False
        if v.startswith("neq.") and got == v[4:]:
            return False
        if v.startswith("in.") and got not in [x.strip('"') for x in v[4:-1].split(",")]:
            return False
    return True


class Server:
    """A school server in memory: students, the class timetable, results and releases."""
    def __init__(self, forbid_write=False):
        self.students = [{"code": "s1", "display_name": "Sara Ali Hassan", "class_id": "g4-a"}, {"code": "s2", "display_name": "Omar Samy", "class_id": "g4-a"},
                         {"code": "s3", "display_name": "Left Student", "class_id": "g4-a"}]
        self.ctt = [{"class_id": "g4-a", "subject": s} for s in ("ICT", "Math", "Science")]
        self.results, self.release, self.calls, self.forbid_write = [], [], [], forbid_write
        self.grades = []

    def uid(self): return ME

    def select(self, table, q):
        rows = {"students": self.students, "class_timetable": self.ctt, "results": self.results, "results_release": self.release, "school_settings": []}.get(table, [])
        return [dict(r) for r in rows if _match(r, q)]

    def upsert(self, table, rows, on=""):
        self.calls.append(("upsert", table, rows))
        if self.forbid_write:
            raise AppError("cloud_error", "The server said no (403). new row violates row-level security policy", status=502, http=403, server_code="42501")
        store = {"results": self.results, "results_release": self.release, "grades": self.grades}[table]
        keys = on.split(",") if on else []
        for r in rows:
            store[:] = [x for x in store if not (keys and all(x.get(k) == r.get(k) for k in keys))]
            store.append({"teacher_id": ME, "released_at": "2026-12-05T00:00:00Z", **r})

    def delete(self, table, q):
        self.calls.append(("delete", table, q))
        store = {"results": self.results, "results_release": self.release, "grades": self.grades}[table]
        store[:] = [r for r in store if not _match(r, q)]


class TeacherCase(AiCase):
    def setUp(self):
        super().setUp()
        self.names = self.svc.get_students("g4-a")["names"]
        for week, marks in ((1, {"behavior": 10, "classwork": 12}), (2, {"behavior": 8, "classwork": 14})):
            self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": week, "rows": [{"name": self.names[0], "marks": marks}]})
        self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: 12}})

    def run_as(self, srv, fn, role="teacher"):
        cfg = {"role": role, "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv):
            return fn()

    def upload(self, srv, role="teacher"):
        return self.run_as(srv, lambda: self.svc.results_upload({"room_id": "g4-a", "trimester": 0}), role)


class TestSubjectName(TeacherCase):
    def test_the_subject_is_written_the_way_the_class_timetable_writes_it(self):
        for typed in ("ict", " ICT ", "تكنولوجيا المعلومات"):
            self.svc.put_settings({"subject": typed})
            srv = Server(); self.upload(srv)
            self.assertEqual({r["subject"] for r in srv.results}, {"ICT"}, typed)               # one course, however it was typed

    def test_a_renamed_subject_shows_the_old_copy_and_it_can_be_removed_on_purpose(self):
        srv = Server(); self.upload(srv)
        self.svc.put_settings({"subject": "Computer"})
        out = self.upload(srv)
        self.assertEqual(out["also_sent_as"], ["ICT"])                                          # the teacher is told, nothing is deleted behind their back
        self.assertEqual({r["subject"] for r in srv.results}, {"ICT", "Computer"})
        self.run_as(srv, lambda: self.svc.results_remove({"room_id": "g4-a", "trimester": 0, "subject": "ICT"}))
        self.assertEqual({r["subject"] for r in srv.results}, {"Computer"})
        d = [c for c in srv.calls if c[0] == "delete"][-1]                                      # the last one is the removal
        self.assertIn(f"teacher_id=eq.{ME}", d[2])                                              # a teacher can only remove what they sent themselves


class TestStudentWhoLeft(TeacherCase):
    def test_a_result_of_a_student_no_longer_in_the_list_is_reported_and_can_be_removed(self):
        srv = Server()
        srv.results.append({"student_code": "s3", "trimester": 0, "subject": "ICT", "avg_score": 50, "final_score": 5, "teacher_id": ME})
        out = self.upload(srv)
        self.assertEqual([o["code"] for o in out["orphans"]], ["s3"])
        self.assertTrue(any(r["student_code"] == "s3" for r in srv.results))                    # still there until the teacher says so
        self.run_as(srv, lambda: self.svc.results_remove({"room_id": "g4-a", "trimester": 0, "subject": "ICT", "codes": ["s3"]}))
        self.assertEqual({r["student_code"] for r in srv.results}, {"s1"})

    def test_remove_only_touches_students_of_this_class(self):
        srv = Server()
        srv.results.append({"student_code": "zz", "trimester": 0, "subject": "ICT", "avg_score": 1, "final_score": 1, "teacher_id": ME})
        self.run_as(srv, lambda: self.svc.results_remove({"room_id": "g4-a", "trimester": 0, "subject": "ICT", "codes": ["zz"]}))
        self.assertTrue(any(r["student_code"] == "zz" for r in srv.results))


class TestTwoTeachers(TeacherCase):
    def test_a_refused_write_says_whose_rows_they_are_instead_of_a_bare_403(self):
        with self.assertRaises(AppError) as e:
            self.upload(Server(forbid_write=True))
        self.assertEqual((e.exception.code, e.exception.status), ("results_not_yours", 409))


class TestNoAverage(TeacherCase):
    def test_a_final_mark_without_any_weekly_mark_is_flagged(self):
        self.svc.results_put({"room_id": "g4-a", "trimester": 0, "finals": {self.names[0]: 12, self.names[1]: 9}})
        out = self.upload(Server())
        self.assertEqual(out["no_average"], [self.names[1]])


class AdminServer(Server):
    def __init__(self):
        super().__init__()
        self.results = [{"student_code": "s1", "trimester": 0, "subject": "ICT", "avg_score": 70, "final_score": 12}, {"student_code": "s2", "trimester": 0, "subject": "ICT", "avg_score": 60, "final_score": 8},
                        {"student_code": "s1", "trimester": 0, "subject": "Math", "avg_score": 80, "final_score": 10}, {"student_code": "s2", "trimester": 0, "subject": "Math", "avg_score": 80, "final_score": 10},
                        {"student_code": "s3", "trimester": 0, "subject": "ICT", "avg_score": 80, "final_score": 10}, {"student_code": "s3", "trimester": 0, "subject": "Math", "avg_score": 80, "final_score": 10}]


class TestPublishNeedsEveryone(TeacherCase):
    def test_the_overview_names_the_subjects_the_class_has_that_nobody_sent(self):
        o = self.run_as(AdminServer(), lambda: self.svc.results_admin_overview("g4-a", 0), "admin")
        self.assertEqual((o["expected"], o["missing"]), (["ICT", "Math", "Science"], ["Science"]))

    def test_publishing_with_a_subject_missing_is_refused_until_the_administration_confirms(self):
        srv = AdminServer()
        with self.assertRaises(AppError) as e:
            self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}), "admin")
        self.assertEqual((e.exception.code, e.exception.status, e.exception.details["missing"]), ("results_incomplete", 409, ["Science"]))
        self.assertFalse(srv.release)
        o = self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True, "confirm_incomplete": True}), "admin")
        self.assertTrue(o["released"])

    def test_a_complete_class_publishes_without_asking(self):
        srv = AdminServer()
        srv.ctt = [r for r in srv.ctt if r["subject"] != "Science"]
        o = self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}), "admin")
        self.assertTrue(o["released"])

    def test_a_student_with_a_subject_not_complete_also_needs_the_confirmation(self):
        srv = AdminServer(); srv.ctt = [r for r in srv.ctt if r["subject"] != "Science"]
        srv.results = [r for r in srv.results if not (r["student_code"] == "s2" and r["subject"] == "Math")]
        with self.assertRaises(AppError) as e:
            self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}), "admin")
        self.assertEqual(e.exception.details["short"], [{"subject": "Math", "students": 2, "complete": 2, "of": 3}])

    def test_the_administration_can_remove_a_whole_copy_of_a_subject(self):
        srv = AdminServer()
        self.run_as(srv, lambda: self.svc.results_remove({"room_id": "g4-a", "trimester": 0, "subject": "Math"}), "admin")
        self.assertEqual({r["subject"] for r in srv.results}, {"ICT"})
        self.assertNotIn("teacher_id", [c for c in srv.calls if c[0] == "delete"][-1][2])
        with self.assertRaises(AppError):
            self.run_as(srv, lambda: self.svc.results_remove({"room_id": "g4-a", "trimester": 0, "subject": "Math"}), "parent")


class TestWeeklyUploadWithADeletedPart(AiCase):
    def test_marks_only_in_a_deleted_part_do_not_build_a_broken_delete(self):
        names = self.svc.get_students("g4-a")["names"]
        key = next(p["key"] for p in self.svc.grade_parts_put({"parts": [{"key": k} for k in ("behavior", "attendance", "classwork", "homework", "quiz")] + [{"key": "", "label": "Monthly exam", "max": 30}]})["parts"] if not p["builtin"])
        self.svc.grades_put({"room_id": "g4-a", "trimester": 0, "week": 1, "rows": [{"name": names[0], "marks": {key: 20}}, {"name": names[1], "marks": {"quiz": 15}}]})
        self.svc.grade_parts_put({"parts": [{"key": k} for k in ("behavior", "attendance", "classwork", "homework", "quiz")], "confirm_drop": True})                                                # the extra part is deleted: Sara's only mark is now in a part that is gone
        srv = Server()
        srv.grades = [{"student_code": "s1", "trimester": 0, "week": 1, "subject": "ICT", "item": "Monthly exam", "score": 20, "max_score": 30, "teacher_id": ME}]
        cfg = {"role": "teacher", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv):
            out = self.svc.grades_upload({"room_id": "g4-a", "trimester": 0, "week": 1})
        deletes = [c[2] for c in srv.calls if c[0] == "delete"]
        self.assertFalse([d for d in deletes if re.search(r"not\.in\.\(\s*\)", d)], deletes)     # the broken filter that the server answers with an error
        self.assertEqual(out["sent"], 1)
        self.assertFalse([g for g in srv.grades if g["student_code"] == "s1"])                 # nothing of the deleted part is left on the portal
