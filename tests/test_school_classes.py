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


class LinkedServer(FakeServer):
    """A teacher the administration linked to g5-a directly (teacher_classes), whose name is written in no lesson of the class timetable."""
    def select(self, table, query="select=*"):
        if table == "teacher_classes":
            return [{"class_id": "g5-a"}, {"class_id": "not a class"}]
        return super().select(table, query)


class TestLinkedOnly(unittest.TestCase):
    def test_the_direct_class_link_alone_is_enough_for_the_students(self):
        srv = LinkedServer({"g5-a": ["علي", "منى"]})
        svc = _svc(srv, **CONNECTED)
        svc._school_name = lambda c: "Linked Only"
        look = svc.school_classes_pull()
        self.assertFalse(look.get("mismatch"))
        self.assertTrue(look["linked"])
        self.assertEqual([(c["id"], c["server"]) for c in look["classes"]], [("g5-a", 2)])
        done = svc.school_classes_pull({"apply": True})
        self.assertTrue(done["applied"])
        self.assertEqual([r["id"] for r in svc.get_structure()["rooms"]], ["g5-a"])                 # only the linked class, no timetable was invented
        self.assertEqual(svc.get_students("g5-a")["names"], ["علي", "منى"])

    def test_without_a_link_the_old_name_mismatch_message_stays(self):
        svc = _svc(FakeServer({"g5-a": ["علي"]}), **CONNECTED)
        svc._school_name = lambda c: "Nobody Known"
        self.assertTrue(svc.school_classes_pull()["mismatch"])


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

    def test_a_connected_teacher_cannot_change_the_classes_at_all_not_even_a_name_or_a_subject(self):
        svc = _svc(FakeServer({"g5-a": ["علي"]}), **CONNECTED)
        svc.school_classes_pull({"apply": True})
        s = svc.get_structure()
        rooms = [{k: v for k, v in r.items() if k != "student_count"} for r in s["rooms"]]
        for change in (lambda: rooms[0].update(name="My name"), lambda: rooms[0].update(subject="Math"), lambda: rooms.pop()):
            change()
            with self.assertRaises(AppError) as e:
                svc.put_structure({"stages": s["stages"], "grades": s["grades"], "rooms": rooms})
            self.assertEqual(e.exception.code, "school_managed")
        grades = [dict(g, settings=dict(g["settings"], textbook="Mine")) for g in s["grades"]]
        with self.assertRaises(AppError):
            svc.put_structure({"stages": s["stages"], "grades": grades, "rooms": [{k: v for k, v in r.items() if k != "student_count"} for r in s["rooms"]]})

    def test_a_teacher_working_alone_can_still_rename_a_class(self):
        svc = _svc(FakeServer({}))
        svc.build_structure({"g5": ["A"]})
        s = svc.get_structure()
        rooms = [{k: v for k, v in r.items() if k != "student_count"} for r in s["rooms"]]
        rooms[0]["name"] = "My name"
        self.assertTrue(svc.put_structure({"stages": s["stages"], "grades": s["grades"], "rooms": rooms}))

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

    def test_a_name_that_is_not_written_like_the_timetable_gets_a_clear_answer_and_nothing_is_written(self):
        srv = FakeServer({"g5-a": ["علي"]})
        svc = _svc(srv, **CONNECTED)
        svc._school_name = lambda c: "Nobody"
        r = svc.school_classes_pull({"apply": True})
        self.assertEqual((r["mismatch"], r["applied"], r["classes"]), (True, False, []))
        self.assertIn("Test Teacher", r["near"])
        self.assertEqual(srv.asked, [])                                                  # the school is not even asked for students
        self.assertEqual(svc.store.load_structure().rooms, [])

    def test_a_longer_name_that_only_begins_like_the_timetable_name_is_not_enough(self):
        """The app can find lessons by the start of a name, but the school server only gives students to an exact name: so it is refused here, with the same answer."""
        srv = FakeServer({"g5-a": ["علي"]})
        svc = _svc(srv, **CONNECTED)
        svc._school_name = lambda c: "Test Teacher Ali"
        r = svc.school_classes_pull({"apply": True})
        self.assertTrue(r["mismatch"])
        self.assertEqual(r["near"], ["Test Teacher"])
        self.assertEqual(srv.asked, [])

    def test_spaces_and_capitals_do_not_count(self):
        srv = FakeServer({"g5-a": ["علي"]})
        svc = _svc(srv, **CONNECTED)
        svc._school_name = lambda c: "  test   TEACHER "
        self.assertNotIn("mismatch", svc.school_classes_pull({}))


class _Login:
    refresh, user = "R", {"id": "u1"}
    def sign_in(self, e, p): pass
    def role(self): return "teacher"
    def head_of(self): return ""


class TestCalendarAfterSignIn(unittest.TestCase):
    def svc(self):
        svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
        svc._cloud_client = lambda: _Login()
        svc.cloud_sync_classes = lambda: {}
        self.pulled = []
        def pull():
            self.pulled.append(1)
            raise AppError("calendar_not_published", "no", status=409) if self.fail else None
        svc.calendar_from_school = pull
        return svc

    def test_a_teacher_with_no_school_year_gets_the_schools_at_sign_in_and_a_failure_never_blocks_it(self):
        self.fail = True
        svc = self.svc()
        svc.cloud_login({"email": "a@b.c", "password": "x"})
        self.assertEqual(self.pulled, [1])
        self.assertTrue(svc.get_cloud()["signed_in"])

    def test_a_teacher_who_already_has_a_calendar_keeps_it(self):
        self.fail = False
        svc = self.svc()
        from app.core.models import Calendar
        svc.store.save_calendar(Calendar.model_validate({"academic_year": "2026-2027", "trimesters": [{"name": "T1", "start": "2026-09-01", "end": "2026-12-31"}]}))
        svc.cloud_login({"email": "a@b.c", "password": "x"})
        self.assertEqual(self.pulled, [])


class _Profiles:
    def __init__(self, name): self.name = name
    def select(self, table, query=""):
        return [{"full_name": self.name}] if table == "profiles" else []


class TestNameFromTheSchoolAccount(unittest.TestCase):
    def svc(self, name):
        svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
        svc.put_settings({"teacher_name": "Typed Name", "title": "ms", "subject": "ICT"})
        cfg = svc._cloud_cfg(); cfg.update(CONNECTED); svc._cloud_save(cfg)
        svc._cloud_client = lambda: _Profiles(name)
        return svc

    def test_the_account_name_replaces_the_typed_one_and_the_title_goes(self):
        svc = self.svc("  Sara   Emad ")
        svc._sync_identity()
        st = svc.get_settings()
        self.assertEqual((st["teacher_name"], st["title"], st["identity_locked"]), ("Sara Emad", "", True))

    def test_a_connected_teacher_cannot_type_a_name_or_a_title(self):
        svc = self.svc("Sara Emad")
        svc._sync_identity()
        out = svc.put_settings({"teacher_name": "Mr Someone", "title": "mr", "subject": "Math"})
        self.assertEqual((out["teacher_name"], out["title"], out["subject"]), ("Sara Emad", "", "Math"))     # the subject is still his

    def test_a_server_that_gives_no_name_changes_nothing_and_locks_nothing(self):
        svc = self.svc("")
        svc._sync_identity()
        st = svc.get_settings()
        self.assertEqual((st["teacher_name"], st["identity_locked"]), ("Typed Name", False))
        self.assertEqual(svc.put_settings({"teacher_name": "New"})["teacher_name"], "New")

    def test_a_teacher_working_alone_is_free(self):
        svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
        out = svc.put_settings({"teacher_name": "Own Name", "title": "mr"})
        self.assertEqual((out["teacher_name"], out["title"], out["identity_locked"]), ("Own Name", "mr", False))


if __name__ == "__main__":
    unittest.main()


class AdminServer(FakeServer):
    def select(self, table, query="select=*"):
        if table == "classes":
            return [{"id": "g5-a"}, {"id": "g6-a"}]
        return super().select(table, query)


class TestAdministrationBringsTheWholeSchool(unittest.TestCase):
    def test_an_administration_account_gets_every_school_class_not_a_hand_picked_list(self):
        svc = _svc(AdminServer({"g5-a": ["علي"], "g6-a": ["منى"]}), **{**CONNECTED, "role": "admin"})
        svc._school_name = lambda c: "Head Office"
        look = svc.school_classes_pull()
        self.assertTrue(look["linked"] and not look.get("mismatch"))
        self.assertEqual([c["id"] for c in look["classes"]], ["g5-a", "g6-a"])
        svc.school_classes_pull({"apply": True})
        self.assertEqual([r["id"] for r in svc.get_structure()["rooms"]], ["g5-a", "g6-a"])
