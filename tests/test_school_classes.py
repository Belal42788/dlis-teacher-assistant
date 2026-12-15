"""A teacher who works with a school does not type classes or students: they come from the school. Nobody else is affected."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service

CONNECTED = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="u1")


class FakeServer:
    def __init__(self, lists):
        self.lists = lists                                # class_id -> [names]
        self.asked = []

    def select(self, table, query="select=*"):
        if table == "class_timetable":
            return [{"class_id": "g5-a", "day": "Sunday", "period": "1", "teacher": "Test Teacher"},
                    {"class_id": "g5-b", "day": "Sunday", "period": "2", "teacher": "Test Teacher"},
                    {"class_id": "g6-a", "day": "Monday", "period": "1", "teacher": "Someone Else"}]
        return []

    def rpc(self, name, params=None):
        self.asked.append((name, params))
        return [{"code": f"{c}{i}", "class_id": c, "display_name": n, "display_name_en": ""}
                for c in params["p_classes"] for i, n in enumerate(self.lists.get(c, []))]


def _svc(srv, **cloud):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "Test Teacher", "subject": "ICT"})
    cfg = svc._cloud_cfg(); cfg.update(cloud); svc._cloud_save(cfg)
    svc._cloud_client = lambda: srv
    svc._school_name = lambda c: "Test Teacher"
    svc._bell = lambda: {"periods": [{"name": "1"}, {"name": "2"}]}
    svc.cloud_sync_classes = lambda: {}
    return svc


class TestSchoolClasses(unittest.TestCase):
    def test_a_connected_teacher_cannot_type_students_or_add_classes(self):
        svc = _svc(FakeServer({}), **CONNECTED)
        with self.assertRaises(AppError) as e:
            svc.build_structure({"g5": ["A"]})
        self.assertEqual(e.exception.code, "school_managed")
        with self.assertRaises(AppError) as e:
            svc.put_students("g5-a", ["Ali"])
        self.assertEqual(e.exception.code, "school_managed")

    def test_a_teacher_working_alone_still_types_everything(self):
        svc = _svc(FakeServer({}))                       # not connected
        svc.build_structure({"g5": ["A"]})
        self.assertEqual(svc.put_students("g5-a", ["علي"])["names"], ["علي"])

    def test_a_connected_teacher_can_still_rename_a_class_but_not_add_or_remove_one(self):
        svc = _svc(FakeServer({"g5-a": ["علي"]}), **CONNECTED)
        svc.school_classes_pull({"apply": True})
        s = svc.get_structure()
        rooms = [{k: v for k, v in r.items() if k != "student_count"} for r in s["rooms"]]
        rooms[0]["name"] = "My name"
        ok = svc.put_structure({"stages": s["stages"], "grades": s["grades"], "rooms": rooms})
        self.assertTrue(ok)
        with self.assertRaises(AppError) as e:
            svc.put_structure({"stages": s["stages"], "grades": s["grades"], "rooms": rooms[:1]})
        self.assertEqual(e.exception.code, "school_managed")

    def test_the_preview_writes_nothing_and_counts_adds_and_removes(self):
        srv = FakeServer({"g5-a": ["علي", "منى"], "g5-b": []})
        svc = _svc(srv, **CONNECTED)
        svc.school_classes_pull({"apply": True})
        srv.lists["g5-a"] = ["علي", "هدى"]                # the school: Mona left, Huda came
        p = svc.school_classes_pull({})
        a = {c["id"]: c for c in p["classes"]}
        self.assertEqual((p["applied"], a["g5-a"]["add"], a["g5-a"]["remove"], a["g5-a"]["local"]), (False, 1, 1, 2))
        self.assertEqual(svc.store.load_students("g5-a"), ["علي", "منى"])        # nothing changed yet

    def test_apply_takes_the_classes_and_lists_and_a_class_without_a_school_list_is_left_alone(self):
        srv = FakeServer({"g5-a": ["علي", "منى"], "g5-b": []})
        svc = _svc(srv, **CONNECTED)
        r = svc.school_classes_pull({"apply": True})
        self.assertTrue(r["applied"])
        self.assertEqual(svc.store.load_students("g5-a"), ["علي", "منى"])
        self.assertEqual({x.id for x in svc.store.load_structure().rooms}, {"g5-a", "g5-b"})
        self.assertEqual(svc.store.load_students("g5-b"), [])
        self.assertEqual(srv.asked[-1][1]["p_classes"], ["g5-a", "g5-b"])            # only the classes he teaches, never g6-a
        svc.store.save_students_full("g5-b", [{"name": "كريم", "english": ""}])    # a list that is here but empty at the school is not wiped
        svc.school_classes_pull({"apply": True})
        self.assertEqual(svc.store.load_students("g5-b"), ["كريم"])
        srv.lists["g5-a"] = ["علي"]
        svc.school_classes_pull({"apply": True})
        self.assertEqual(svc.store.load_students("g5-a"), ["علي"])

    def test_no_lessons_gives_the_names_to_choose_from_and_writes_nothing(self):
        srv = FakeServer({"g5-a": ["علي"]})
        svc = _svc(srv, **CONNECTED)
        svc._school_name = lambda c: "Nobody"
        r = svc.school_classes_pull({"apply": True})
        self.assertEqual((r["lessons"], r["applied"]), (0, False))
        self.assertIn("Test Teacher", r["candidates"])
        self.assertEqual(srv.asked, [])


if __name__ == "__main__":
    unittest.main()
