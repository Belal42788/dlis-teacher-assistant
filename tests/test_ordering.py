"""Lists are shown with numbers counted as numbers: 'Unit 10' after 'Unit 9', 'Grade 10' after 'Grade 9', youngest class first."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.ordering import class_key, natural_key
from app.core.store import DataStore
from app.server.service import Service

ADMIN = dict(url="https://x.supabase.co", key="k", mode="online", role="admin", uid="a1")


class Server:
    """Hands back its rows in the order it was given them: the program, not the server, must put them in order."""
    def __init__(self, **tables):
        self.t = tables

    def select(self, table, query=""):
        return [dict(r) for r in self.t.get(table, [])]


def _admin(server):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": "ICT"})
    c = svc._cloud_cfg(); c.update(ADMIN); svc._cloud_save(c)
    svc._cloud_client = lambda: server
    return svc


class TestKeys(unittest.TestCase):
    def test_numbers_count_as_numbers_and_capitals_do_not_matter(self):
        words = ["Unit 10", "unit 2", "Unit 1", "Unit 9", "Unit 11", "Intro", "unit 2b"]
        self.assertEqual(sorted(words, key=natural_key), ["Intro", "Unit 1", "unit 2", "unit 2b", "Unit 9", "Unit 10", "Unit 11"])

    def test_empty_and_odd_values_do_not_break_it(self):
        self.assertEqual(sorted(["b", "", None, "10", "9"], key=natural_key), ["", None, "9", "10", "b"])

    def test_classes_go_youngest_first_then_by_letter(self):
        ids = ["g10-a", "g4-b", "g4-a", "kg2-a", "g12-c", "kg1-b", "g9-a", "lab-2", "lab-10"]
        self.assertEqual(sorted(ids, key=class_key), ["kg1-b", "kg2-a", "g4-a", "g4-b", "g9-a", "g10-a", "g12-c", "lab-2", "lab-10"])


class TestListsAreInOrder(unittest.TestCase):
    def test_the_administration_sees_the_classes_in_order(self):
        rows = [{"id": i, "name": "", "name_en": "", "grade_id": i.split("-")[0], "archived_at": None} for i in ("g10-a", "g4-a", "g9-b", "g9-a", "kg1-a")]
        out = _admin(Server(classes=rows, class_student_counts=[]) ).admin_classes()
        self.assertEqual([c["id"] for c in out["classes"]], ["kg1-a", "g4-a", "g9-a", "g9-b", "g10-a"])

    def test_the_classes_to_publish_results_for_are_in_order(self):
        srv = Server(students=[{"class_id": c} for c in ("g10-a", "g2-a", "g10-a", "g9-a")])
        self.assertEqual(_admin(srv).results_admin_classes()["classes"], ["g2-a", "g9-a", "g10-a"])

    def test_grade_settings_go_by_grade_then_subject(self):
        row = lambda g, s: {"grade_id": g, "subject": s, "period_minutes": 45, "textbook": "", "lms_stage_name": "", "age_band": None}
        srv = Server(grade_settings=[row("g10", "Math"), row("g2", "Science 10"), row("g2", "Science 9"), row("g1", "")])
        got = [(r["grade_id"], r["subject"]) for r in _admin(srv).admin_grade_settings()["rows"]]
        self.assertEqual(got, [("g1", ""), ("g2", "Science 9"), ("g2", "Science 10"), ("g10", "Math")])

    def test_question_bank_topics_are_in_order(self):
        svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
        qs = [{"id": str(i), "grade_id": "g4", "topic": t, "level": "easy", "added": "2026-01-01"} for i, t in enumerate(["Unit 10", "Unit 2", "unit 1", ""])]
        svc._bank_data = lambda: {"questions": qs}
        svc._bank_view = lambda e: e
        self.assertEqual(svc.bank_list({"grade_id": "g4"})["topics"], ["unit 1", "Unit 2", "Unit 10"])
        self.assertEqual([c["topic"] for c in svc.bank_topics({"grade_id": "g4"})["cards"]], ["unit 1", "Unit 2", "Unit 10", ""])


if __name__ == "__main__":
    unittest.main()
