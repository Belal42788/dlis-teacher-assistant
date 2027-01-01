"""Importing the first version's data folder, with a small made-up folder (the real school sample is private and never committed)."""
import json
import unittest
from pathlib import Path

from helpers import tmp   # sets the import path and blocks the real internet
from app.core.errors import AppError
from app.core.legacy import _csv_names, _copy_tree, import_legacy, looks_like_legacy
from app.core.store import DataStore


def old_folder() -> Path:
    src = Path(tmp())
    (src / "structure.json").write_text(json.dumps({
        "stages": [{"id": "primary", "name": "Primary"}, {"id": "primary", "name": "Primary again"}, {"name": "no id"}, "junk"],
        "grades": [{"id": "g5", "stage_id": "primary", "settings": {"lms_stage_name": "Primary"}}, {"id": "g6", "stage_id": "no-such-stage"},
                   {"id": "g4", "stage_id": "primary", "settings": {"age_band": "not-a-band"}}],
        "rooms": [{"id": "g5-a", "grade_id": "g5", "name": "5 A", "students": ["Ali", " Sara ", "Ali", ""]},
                  {"id": "g5-a", "grade_id": "g5", "name": "5 A", "students": ["Omar", "Sara"]},
                  {"id": "g4-a", "grade_id": "g4", "name": "4 A"}, {"id": "x-a", "grade_id": "no-such-grade"}],
    }), encoding="utf-8")
    (src / "schedule.json").write_text(json.dumps({
        "periods": [{"name": "1", "start_time": "08:00", "end_time": "08:45"}, "junk"],
        "grid": {"Sunday": {"1": "g5-a", "2": "g4-a", "3": "g2-b", "4": "", "5": "kg1-a"}, "Monday": {"1": "nowhere-q"}},
    }), encoding="utf-8")
    (src / "calendar.json").write_text(json.dumps({"trimesters": [{"name": "T1", "week1_start": "2026-09-06", "end": "2026-12-31"}],
                                                   "holidays": [{"name": "Break", "start": "2026-10-06", "end": "2026-10-08"}]}), encoding="utf-8-sig")
    (src / "rooms" / "g4-a").mkdir(parents=True)
    (src / "rooms" / "g4-a" / "students.csv").write_text("name\nLaila\n\nKarim\n", encoding="utf-8-sig")
    (src / "rooms" / "g4-a" / "T1").mkdir()
    (src / "rooms" / "g4-a" / "T1" / "week.txt").write_text("kept", encoding="utf-8")
    (src / "rooms" / "g4-a" / "notes").mkdir()
    (src / "grades").mkdir()
    (src / "grades" / "g.csv").write_text("x", encoding="utf-8")
    return src


class TestLegacyImport(unittest.TestCase):
    def test_a_folder_is_old_data_when_it_has_one_of_the_old_files(self):
        self.assertFalse(looks_like_legacy(Path(tmp())))
        for name in ("structure.json", "schedule.json", "calendar.json"):
            d = Path(tmp()); (d / name).write_text("{}", encoding="utf-8"); self.assertTrue(looks_like_legacy(d), name)

    def test_the_wrong_folders_are_refused(self):
        store = DataStore(tmp())
        for bad in (Path(tmp()), Path(tmp()) / "missing"):
            with self.assertRaises(AppError) as e:
                import_legacy(bad, store)
            self.assertEqual(e.exception.code, "not_legacy_folder")
        (store.root / "structure.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(AppError) as e:
            import_legacy(store.root, store)
        self.assertEqual(e.exception.code, "same_folder")

    def test_the_old_structure_students_timetable_calendar_and_files_come_across(self):
        src, store = old_folder(), DataStore(tmp())
        rep = import_legacy(src, store)
        st = store.load_structure()
        self.assertEqual(sorted(r.id for r in st.rooms), ["g2-b", "g4-a", "g5-a", "kg1-a"])      # the two rooms the timetable uses are made, the one of a missing grade is not
        self.assertEqual(sorted(g.id for g in st.grades), ["g2", "g4", "g5", "kg1"])             # g6 has no stage and is dropped
        self.assertEqual(sorted(s.id for s in st.stages), ["kg", "primary"])
        self.assertEqual(rep["duplicates_removed"], 2)                                           # the repeated stage and the repeated room
        self.assertEqual(store.load_students("g5-a"), ["Ali", "Sara", "Omar"])                   # every copy is merged, in order, without repeats
        self.assertEqual(store.load_students("g4-a"), ["Laila", "Karim"])                        # the old csv counts too
        self.assertEqual(rep["students"], 5)
        self.assertEqual(rep["timetable"], "imported")
        self.assertEqual(store.load_timetable().grid["Sunday"]["1"], "g5-a")
        self.assertEqual(rep["calendar"], "imported")
        self.assertEqual(store.load_calendar().trimesters[0].week1_start, "2026-09-06")
        self.assertIn("created_room:g2-b", rep["notes"])
        self.assertEqual(rep["files_copied"], 2)
        self.assertEqual((store.root / "rooms" / "g4-a" / "T1" / "week.txt").read_text(encoding="utf-8"), "kept")
        self.assertTrue((store.root / "grades" / "g.csv").is_file())
        self.assertFalse((store.root / "rooms" / "g4-a" / "notes").exists(), "only the week folders (T1 ...) are copied")

    def test_importing_twice_changes_nothing_and_a_current_timetable_and_calendar_are_kept(self):
        src, store = old_folder(), DataStore(tmp())
        import_legacy(src, store)
        again = import_legacy(src, store)
        self.assertEqual((again["stages"], again["grades"], again["rooms"], again["students"], again["files_copied"]), (0, 0, 0, 0, 0))
        self.assertEqual((again["timetable"], again["calendar"]), ("kept_current", "kept_current"))

    def test_a_dry_run_writes_nothing(self):
        src, store = old_folder(), DataStore(tmp())
        rep = import_legacy(src, store, dry_run=True)
        self.assertEqual((rep["rooms"], rep["timetable"], rep["calendar"]), (4, "imported", "imported"))
        self.assertEqual(store.load_structure().rooms, [])
        self.assertEqual(store.load_students("g5-a"), [])
        self.assertFalse(store.load_calendar().trimesters)
        self.assertFalse((store.root / "grades").exists())

    def test_damaged_old_files_are_skipped_and_the_rest_still_comes_across(self):
        src, store = Path(tmp()), DataStore(tmp())
        (src / "structure.json").write_text("{ not json", encoding="utf-8")
        (src / "calendar.json").write_text("[]", encoding="utf-8")
        rep = import_legacy(src, store)
        self.assertEqual((rep["rooms"], rep["timetable"], rep["calendar"]), (0, "skipped", "skipped"))

    def test_the_small_helpers(self):
        d = Path(tmp())
        self.assertEqual(_csv_names(d / "missing.csv"), [])
        (d / "s.csv").write_text("name,english\nA , a\n\n,x\nB\n", encoding="utf-8-sig"); self.assertEqual(_csv_names(d / "s.csv"), ["A", "B"])
        (d / "a").mkdir(); (d / "a" / "f.txt").write_text("1", encoding="utf-8")
        self.assertEqual(_copy_tree(d / "a", d / "b"), 1)
        (d / "a" / "f.txt").write_text("2", encoding="utf-8")
        self.assertEqual(_copy_tree(d / "a", d / "b"), 0)                                        # an existing file is never overwritten
        self.assertEqual((d / "b" / "f.txt").read_text(encoding="utf-8"), "1")


if __name__ == "__main__":
    unittest.main()
