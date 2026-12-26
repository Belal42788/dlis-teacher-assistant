"""End of the year: backup, archive, classes move up one grade, students leaving, the parents' codes follow the students."""
import json
import os
import time
import unittest
from pathlib import Path

import helpers
from app.core.errors import AppError


class FakeCloud:
    def __init__(self):
        self.calls = []

    def select(self, table, query="select=*"):
        self.calls.append(("select", table))
        return [{"id": "p1", "file_path": "g4-a/x.pdf"}, {"id": "p2", "file_path": "g4-a/x.pdf"}, {"id": "p3", "file_path": ""}] if table == "publications" else []

    def update(self, table, query, row):
        self.calls.append(("update", table, query, row))

    def delete(self, table, query):
        self.calls.append(("delete", table, query))

    def rpc(self, name, params=None):
        self.calls.append(("rpc", name, params))
        if name.startswith("admin_backup"):
            raise AppError("not_found", "no such function", status=404, http=404)          # this fake is an older server for the backup: it reads the tables the usual way
        return {"moved": 3, "graduated": 1, "left_school": 1, "stayed": 1, "stayed_classes": ["g4-b"], "publications": 3, "paths": ["g4-a/x.pdf", "", "g4-a/y.pdf"],
                "marks": {"grades": 4, "results": 2, "results_release": 1}}

    def remove_object(self, bucket, path):
        self.calls.append(("remove", bucket, path))
        return True                                                                                                  # like the real helper: True or False, never an exception



class TestYearEnd(helpers.AiCase):
    def setUp(self):
        super().setUp()
        self.svc.build_structure({"kg1": ["A"], "kg2": ["A"], "g4": ["A", "B"], "g5": ["A"], "g12": ["A"]})
        self.svc.put_students("kg1-a", ["كيجي واحد"])
        self.svc.put_students("kg2-a", [])
        self.svc.put_students("g4-a", ["سارة علي", "عمر سامي", "منتقل بعيد"], ["Sarah Aly", "", ""])
        self.svc.put_students("g4-b", ["ليلى أحمد"], ["Layla Ahmed"])
        self.svc.put_students("g5-a", ["يوسف حسن"])
        self.svc.put_students("g12-a", ["متخرج واحد"])
        self.root = Path(self.svc.store.root)
        (self.root / "grades.json").write_text(json.dumps({"g4-a|1|1": {"x": 1}}), encoding="utf-8")
        (self.root / "lesson_log.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
        (self.root / "cloud_students.json").write_text(json.dumps({
            "g4-a|سارة علي": {"student": "s1", "activation": "AAAA1111"},
            "g4-a|منتقل بعيد": {"student": "s2", "activation": "BBBB2222"},
            "g5-a|يوسف حسن": {"student": "s3", "activation": "CCCC3333"},
            "g12-a|متخرج واحد": {"student": "s4", "activation": "DDDD4444"}}), encoding="utf-8")

    def test_preview_says_what_will_happen(self):
        p = self.svc.yearend_preview()
        fate = {r["id"]: r["fate"] for r in p["rooms"]}
        self.assertEqual(fate["kg1-a"], "moves"); self.assertEqual(fate["g4-a"], "moves")
        self.assertEqual(fate["g5-a"], "elsewhere"); self.assertEqual(fate["g12-a"], "graduates")
        self.assertIn("grades.json", p["files"])

    def test_nothing_happens_without_the_confirmation(self):
        with self.assertRaises(AppError) as c:
            self.svc.yearend_run({})
        self.assertEqual(c.exception.code, "yearend_confirm")
        self.assertEqual(self.svc.get_students("g4-a")["names"][0], "سارة علي")

    def test_the_classes_move_up_and_the_records_are_archived(self):
        r = self.svc.yearend_run({"confirm": True, "leaving": {"g4-a": ["منتقل بعيد"]}})
        self.assertTrue(Path(r["backup"]).exists())
        self.assertEqual(self.svc.get_students("kg2-a")["names"], ["كيجي واحد"])
        self.assertEqual(self.svc.get_students("g5-a")["names"], ["سارة علي", "عمر سامي"])        # the old g4-a, without the one who left
        self.assertEqual(self.svc.get_students("g4-a")["names"], [])                               # nobody moves into Grade 4: waits for the newcomers
        self.assertEqual(self.svc.get_students("g4-b")["names"], [])
        self.assertEqual(self.svc.get_students("g12-a")["names"], [])                              # Grade 12 left the school
        self.assertIn("Grade 4 A", r["empty"])
        self.assertEqual((r["moved"], r["left"], r["graduated"], r["elsewhere"]), (3, 1, 1, 2))
        arch = Path(r["archive"])
        self.assertTrue((arch / "grades.json").exists())
        self.assertFalse((self.root / "grades.json").exists())                                     # the new year starts clean
        self.assertIn("متخرج واحد", (arch / "left_the_school.csv").read_text(encoding="utf-8-sig"))
        self.assertIn("سارة علي", (arch / "rooms" / "g4-a" / "students.csv").read_text(encoding="utf-8-sig"))

    def test_the_parents_codes_follow_the_students(self):
        self.svc.yearend_run({"confirm": True, "leaving": {"g4-a": ["منتقل بعيد"]}})
        m = json.loads((self.root / "cloud_students.json").read_text(encoding="utf-8"))
        self.assertEqual(m["g5-a|سارة علي"]["student"], "s1")                                      # same student code: the family stays linked
        self.assertEqual(m["g6-a|يوسف حسن"]["student"], "s3")                                      # moves to a class this app does not have
        self.assertNotIn("g4-a|منتقل بعيد", m)
        self.assertNotIn("g12-a|متخرج واحد", m)
        todo = json.loads((self.root / "yearend.json").read_text(encoding="utf-8"))["server"]
        self.assertEqual(sorted(todo["removed"]), ["s2", "s4"])
        self.assertIn({"code": "s1", "class_id": "g5-a", "grade_id": "g5"}, todo["moved"])

    def test_names_whose_next_class_is_missing_are_kept_for_the_day_it_is_added(self):
        r = self.svc.yearend_run({"confirm": True, "leaving": {"g4-a": ["منتقل بعيد"]}})
        self.assertEqual(r["waiting"], {"g5-b": 1, "g6-a": 1})                                    # Layla (4B -> 5B) and Yousef (5A -> 6A): no such class here yet
        self.assertEqual(self.svc.store.load_students_full("g6-a"), [{"name": "يوسف حسن", "english": ""}])
        self.assertEqual(self.svc.store.load_students("g5-b"), ["ليلى أحمد"])
        self.svc.build_structure({"kg2": ["A"], "g4": ["A", "B"], "g5": ["A", "B"], "g6": ["A"], "g12": ["A"]})   # the classes are added later
        self.assertEqual(self.svc.get_students("g6-a")["names"], ["يوسف حسن"])
        self.assertEqual(self.svc.get_students("g5-b")["names"], ["ليلى أحمد"])

    def test_restoring_a_backup_from_before_the_year_end_takes_the_year_end_back_completely(self):
        from app.core import restore
        made = self.svc.store.make_backup_zip()                                             # a backup made before the year end (the year end makes its own in the same second: keep this one apart)
        before = made.with_name("DLIS_backup_2026-01-01_000000.zip"); made.rename(before)
        rid = f"Exports/{before.name}"
        os.utime(before, (time.time() - 3600, time.time() - 3600))
        self.svc.yearend_run({"confirm": True, "leaving": {"g4-a": ["منتقل بعيد"]}})
        self.assertTrue((self.root / "rooms" / "g5-b" / "students.csv").exists())           # Layla is waiting for a class that does not exist here
        keep = self.root / "rooms" / "g4-a" / "notes_made_after.txt"; keep.write_text("mine", encoding="utf-8")       # something unrelated, made after
        out = restore.restore(self.svc.store, rid)
        self.assertTrue(out["year_end_undone"])
        self.assertFalse((self.root / "rooms" / "g5-b").exists())                           # the folder the year end made is gone: no second copy of her
        self.assertFalse((self.root / "rooms" / "g6-a").exists())
        self.assertFalse((self.root / "yearend.json").exists())                             # the panel no longer says the year is done
        self.assertTrue(keep.exists())                                                      # nothing unrelated was touched
        self.assertEqual(self.svc.store.load_students("g4-b"), ["ليلى أحمد"])
        self.svc.build_structure({"kg1": ["A"], "kg2": ["A"], "g4": ["A", "B"], "g5": ["A", "B"], "g12": ["A"]})      # the class is added later
        self.assertEqual(self.svc.get_students("g5-b")["names"], [])                        # she is in 4B only
        self.assertEqual(self.svc.yearend_preview()["last"], {"server": {"pending": False, "done": False, "moved": 0, "removed": 0}})     # no record of a finished year end

    def test_restoring_a_backup_made_after_the_year_end_leaves_the_year_end_alone(self):
        from app.core import restore
        self.svc.yearend_run({"confirm": True})
        made = self.svc.store.make_backup_zip()
        after = made.with_name("DLIS_backup_2027-01-01_000000.zip"); made.rename(after)
        rid = f"Exports/{after.name}"
        os.utime(after, (time.time() + 3600, time.time() + 3600))
        out = restore.restore(self.svc.store, rid)
        self.assertFalse(out["year_end_undone"])
        self.assertTrue((self.root / "yearend.json").exists())
        self.assertTrue((self.root / "rooms" / "g5-b" / "students.csv").exists())

    def test_a_folder_left_by_a_removed_class_keeps_its_names_and_is_not_taken_away(self):
        self.svc.store.save_students_full("g5-b", [{"name": "قديمة", "english": ""}])        # names left in a folder by a class that was removed earlier
        self.svc.yearend_run({"confirm": True})
        self.assertEqual(self.svc.store.load_students("g5-b"), ["قديمة", "ليلى أحمد"])
        self.assertNotIn("rooms/g5-b/students.csv", json.loads((self.root / "yearend.json").read_text(encoding="utf-8"))["created"])

    def test_english_spelling_travels_with_the_student(self):
        self.svc.yearend_run({"confirm": True})
        self.assertEqual(self.svc.get_students("g5-a")["english"][0], "Sarah Aly")

    def test_it_cannot_be_run_twice_by_mistake(self):
        self.svc.yearend_run({"confirm": True})
        with self.assertRaises(AppError) as c:
            self.svc.yearend_run({"confirm": True})
        self.assertEqual(c.exception.code, "yearend_done")
        self.svc.yearend_run({"confirm": True, "again": True})
    def _admin(self, role="admin"):
        self.fake = FakeCloud()
        self.svc._cloud_client = lambda: self.fake
        cfg = self.svc._cloud_cfg()
        self.svc._cloud_cfg = lambda: {**cfg, "role": role}

    def test_the_server_does_the_whole_school_in_one_step_asked_for_by_the_local_year_end(self):
        self.svc.yearend_run({"confirm": True, "leaving": {"g4-a": ["منتقل بعيد"]}})
        self.assertEqual(self.svc.yearend_preview()["last"]["server"], {"pending": True, "done": False, "moved": 2, "removed": 2})
        self._admin()
        r = self.svc.yearend_server_run({"confirm": True})
        self.assertTrue(Path(r["backup_path"]).exists())
        calls = self.fake.calls
        rpc = [c for c in calls if c[0] == "rpc" and c[1] == "run_year_end"]
        self.assertEqual(len(rpc), 1)                                                                                # ONE call: the server moves, archives and clears by itself, all or nothing
        self.assertEqual(sorted(rpc[0][2]["p_leaving"]), ["s2", "s4"])                                               # only who this computer marked as leaving travels
        self.assertTrue(rpc[0][2]["p_label"])
        self.assertEqual([c for c in calls if c[0] in ("update", "delete")], [])                                    # nothing is changed table by table from here any more
        self.assertEqual([c[2] for c in calls if c[0] == "remove"], ["g4-a/x.pdf", "g4-a/y.pdf"])                   # the stored files are removed afterwards (an empty path is skipped)
        self.assertEqual((r["moved"], r["graduated"], r["removed"], r["stayed"], r["stayed_classes"]), (3, 1, 2, 1, [{"id": "g4-b", "name": "Grade 4 B", "name_ar": "الصف الرابع B"}]))
        self.assertEqual((r["publications"], r["files"], r["files_failed"], r["marks_archived"]), (3, 2, 0, 7))
        self.assertTrue(self.svc.yearend_preview()["last"]["server"]["done"])
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual(c.exception.code, "yearend_done")

    def test_the_server_refusing_a_second_run_or_missing_the_function_gets_a_clear_answer(self):
        self.svc.yearend_run({"confirm": True})
        self._admin()
        orig_rpc = self.fake.rpc
        def boom(name, params=None):
            if name.startswith("admin_backup"):
                return orig_rpc(name, params)
            raise AppError("cloud_error", "the end of the year 2026-2027 was already done on the server", status=400)
        self.fake.rpc = boom
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual((c.exception.code, c.exception.status), ("yearend_done", 409))
        self.assertFalse(self.svc.yearend_preview()["last"]["server"]["done"])                                      # nothing was recorded as done
        def old(name, params=None):
            if name.startswith("admin_backup"):
                return orig_rpc(name, params)
            raise AppError("cloud_error", "Could not find the function public.run_year_end(p_label, p_leaving)", status=404, http=404)
        self.fake.rpc = old
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual(c.exception.code, "server_not_updated")

    def test_any_other_server_refusal_says_it_rolled_back_and_that_trying_again_is_safe(self):
        self.svc.yearend_run({"confirm": True})
        self._admin()
        orig_rpc = self.fake.rpc
        def boom(name, params=None):
            if name.startswith("admin_backup"):
                return orig_rpc(name, params)
            raise AppError("cloud_error", "The server said no (400). DELETE requires a WHERE clause", status=502, http=400)
        self.fake.rpc = boom
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual((c.exception.code, c.exception.status), ("yearend_server_failed", 502))
        self.assertIn("undid everything", c.exception.message)
        self.assertIn("safe", c.exception.message)
        self.assertIn("WHERE clause", c.exception.details["server_message"])                                        # the technical text is kept for whoever fixes it
        self.assertFalse(self.svc.yearend_preview()["last"]["server"]["done"])                                      # still pending: pressing again is allowed

    def test_a_file_that_cannot_be_removed_does_not_undo_the_year(self):
        self.svc.yearend_run({"confirm": True})
        self._admin()
        self.fake.remove_object = lambda bucket, path: False                                                         # what the real helper does: it answers False, it never raises
        r = self.svc.yearend_server_run({"confirm": True})
        self.assertEqual((r["files"], r["files_failed"]), (0, 2))
        self.assertTrue(self.svc.yearend_preview()["last"]["server"]["done"])

    def test_the_classes_that_stayed_come_back_with_names_not_ids(self):
        self.svc.yearend_run({"confirm": True})
        self._admin()
        r = self.svc.yearend_server_run({"confirm": True})
        self.assertEqual(r["stayed_classes"], [{"id": "g4-b", "name": "Grade 4 B", "name_ar": "الصف الرابع B"}])

    def test_only_the_administration_and_only_after_the_local_step(self):
        self._admin("teacher")
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual(c.exception.code, "cloud_admin_only")
        self._admin()
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({"confirm": True})
        self.assertEqual(c.exception.code, "yearend_first")
        self.svc.yearend_run({"confirm": True})
        with self.assertRaises(AppError) as c:
            self.svc.yearend_server_run({})
        self.assertEqual(c.exception.code, "yearend_confirm")
        self.assertEqual(self.fake.calls, [])                                                                        # nothing touched without the confirmation


if __name__ == "__main__":
    unittest.main()
