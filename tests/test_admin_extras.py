"""Grade settings written by the administration, the school map (only the administration draws it) and taking an account away."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
import app.core.school_config as SC
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service

CONNECTED = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher", uid="t1")
ADMIN = dict(url="https://x.supabase.co", key="k", mode="online", role="admin", uid="a1")
IT = dict(ADMIN, it=True, uid="i1")


class Server:
    def __init__(self):
        self.tables, self.down, self.calls, self.rows = {}, False, [], {}

    def select(self, table, query=""):
        if self.down:
            raise AppError("cloud_offline", "down", status=503)
        if table == "profiles":
            return [r for r in self.tables.get("profiles", []) if f"id=eq.{r['id']}" in query] if "id=eq." in query else self.tables.get("profiles", [])
        rows = list(self.tables.get(table, []))
        if "key=eq." in query:
            rows = [r for r in rows if r.get("key") == query.split("key=eq.")[1].split("&")[0]]
        if "user_id=eq." in query:
            rows = [r for r in rows if r.get("user_id") == query.split("user_id=eq.")[1].split("&")[0]]
        return rows

    def upsert(self, table, rows, on_conflict=""):
        if self.down:
            raise AppError("cloud_offline", "down", status=503)
        keys = on_conflict.split(",") if on_conflict else []
        have = self.tables.setdefault(table, [])
        for r in rows:
            for i, o in enumerate(have):
                if keys and all(o.get(k) == r.get(k) for k in keys):
                    have[i] = dict(r); break
            else:
                have.append(dict(r))
        return rows

    def update(self, table, query, row):
        self.calls.append(("update", table, query, row))

    def delete(self, table, query):
        self.calls.append(("delete", table, query))
        if "key=eq." in query:
            self.tables[table] = [r for r in self.tables.get(table, []) if r.get("key") != query.split("key=eq.")[1].split("&")[0]]
            return
        gid = query.split("grade_id=eq.")[1].split("&")[0]
        sub = query.split("subject=eq.")[1] if "subject=eq." in query else ""
        self.tables[table] = [r for r in self.tables.get(table, []) if not (r["grade_id"] == gid and r["subject"] == sub)]

    def rpc(self, name, params=None):
        self.calls.append(("rpc", name, params))
        return getattr(self, "rpc_result", {}).get(name)


def _svc(cfg=None, srv=None, subject="ICT"):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": subject})
    svc.build_structure({"g4": ["A"], "g5": ["A"]})
    if cfg:
        c = svc._cloud_cfg(); c.update(cfg); svc._cloud_save(c)
    svc._cloud_client = lambda: srv
    return svc


def _grade(svc, gid):
    return next(g for g in svc.get_structure()["grades"] if g["id"] == gid)["settings"]


class TestGradeSettings(unittest.TestCase):
    def test_the_administration_writes_a_row_and_it_is_checked(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        svc.admin_grade_setting_save({"grade_id": "g4", "subject": "", "period_minutes": "45", "textbook": " Our  book ", "lms_stage_name": "Grade 4", "age_band": "UPPER_PRIMARY"})
        row = srv.tables["grade_settings"][0]
        self.assertEqual((row["grade_id"], row["period_minutes"], row["textbook"], row["age_band"]), ("g4", 45, "Our book", "UPPER_PRIMARY"))
        for bad in ({"grade_id": "nope"}, {"grade_id": "g4", "period_minutes": "3"}, {"grade_id": "g4", "period_minutes": "x"}, {"grade_id": "g4", "age_band": "OLD"}):
            with self.assertRaises(AppError) as e:
                svc.admin_grade_setting_save(bad)
            self.assertEqual(e.exception.status, 400)
        svc.admin_grade_setting_save({"grade_id": "g4", "subject": "", "delete": True})
        self.assertEqual(srv.tables["grade_settings"], [])
        listed = svc.admin_grade_settings()
        self.assertTrue(listed["grades"] and "UPPER_PRIMARY" in listed["bands"])

    def test_a_teacher_cannot_write_them(self):
        svc = _svc(CONNECTED, Server())
        with self.assertRaises(AppError) as e:
            svc.admin_grade_setting_save({"grade_id": "g4", "textbook": "x"})
        self.assertEqual(e.exception.code, "cloud_admin_only")

    def test_a_connected_teacher_takes_them_and_his_subject_goes_on_top(self):
        srv = Server()
        srv.tables["grade_settings"] = [
            {"grade_id": "g4", "subject": "", "period_minutes": 45, "textbook": "All book", "lms_stage_name": "G4", "age_band": "UPPER_PRIMARY"},
            {"grade_id": "g4", "subject": "ict", "period_minutes": None, "textbook": "ICT book", "lms_stage_name": "", "age_band": None}]
        svc = _svc(CONNECTED, srv)
        self.assertEqual(svc.grade_settings_from_school()["grades"], 1)
        st = _grade(svc, "g4")
        self.assertEqual((st["textbook"], st["period_minutes"], st["lms_stage_name"], st["age_band"]), ("ICT book", 45, "G4", "UPPER_PRIMARY"))
        self.assertEqual(_grade(svc, "g5")["textbook"], "")                       # no row for that grade: untouched

    def test_the_subject_row_alone_is_used_and_empty_boxes_change_nothing(self):
        srv = Server()
        srv.tables["grade_settings"] = [{"grade_id": "g4", "subject": "", "period_minutes": 50, "textbook": "", "lms_stage_name": "", "age_band": None}]
        svc = _svc(CONNECTED, srv)
        before = dict(_grade(svc, "g4"))
        svc.grade_settings_from_school()
        after = _grade(svc, "g4")
        self.assertEqual((after["period_minutes"], after["textbook"], after["lms_stage_name"]), (50, before["textbook"], before["lms_stage_name"]))
        self.assertEqual(svc.grade_settings_from_school()["grades"], 0)             # nothing new: nothing changed

    def test_a_teacher_alone_and_an_old_server_are_left_alone(self):
        alone = _svc(None, Server())
        self.assertEqual(alone.grade_settings_from_school(), {"grades": 0})
        srv = Server(); srv.select = lambda t, q="": (_ for _ in ()).throw(AppError("cloud_error", "no table", status=502, http=404))
        self.assertEqual(_svc(CONNECTED, srv).grade_settings_from_school()["grades"], 0)
        srv.select = lambda t, q="": (_ for _ in ()).throw(AppError("cloud_offline", "down", status=502))
        with self.assertRaises(AppError):
            _svc(CONNECTED, srv).grade_settings_from_school()

    def test_the_notice_knows_the_new_kind(self):
        self.assertIn("grades", Service._CHANGE_KINDS)


class TestMap(unittest.TestCase):
    MAP = {"floors": [{"id": "f1", "name": "Ground", "rooms": [{"id": "abcdef1", "name": "Office", "kind": "admin", "x": 0, "y": 0, "w": 3, "h": 3}]}]}

    def test_a_connected_teacher_sees_the_schools_map_and_cannot_change_it(self):
        srv = Server(); srv.tables["school_map"] = [{"id": 1, "map": self.MAP}]
        svc = _svc(CONNECTED, srv)
        m = svc.get_map()
        self.assertEqual((m["locked"], m["floors"][0]["name"]), (True, "Ground"))
        with self.assertRaises(AppError) as e:
            svc.put_map(self.MAP)
        self.assertEqual(e.exception.code, "school_managed")
        srv.down = True                                                         # no connection: the last copy
        self.assertEqual(svc.get_map()["floors"][0]["name"], "Ground")

    def test_the_administration_draws_it_and_it_reaches_the_server(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        first = svc.get_map()                                                    # the school has none yet: this computer's one becomes the start
        self.assertFalse(first["locked"])
        self.assertEqual(len(srv.tables["school_map"]), 1)
        out = svc.put_map(self.MAP)
        self.assertEqual((out["pushed"], srv.tables["school_map"][0]["map"]["floors"][0]["name"]), (True, "Ground"))
        srv.down = True
        self.assertFalse(svc.put_map(self.MAP)["pushed"])                        # saved here, and it says it did not reach the server

    def test_a_teacher_alone_has_his_own_map(self):
        svc = _svc(None, Server())
        self.assertFalse(svc.get_map()["locked"])
        self.assertTrue(svc.put_map(self.MAP)["pushed"])
        self.assertEqual(svc.get_map()["floors"][0]["name"], "Ground")


class TestDisable(unittest.TestCase):
    def _srv(self):
        srv = Server()
        srv.tables["profiles"] = [{"id": "t9", "role": "teacher", "full_name": "Gone", "email": "g@x", "disabled_at": None},
                                  {"id": "a2", "role": "admin", "full_name": "Boss", "email": "b@x", "disabled_at": None}]
        return srv

    def test_the_administration_takes_an_account_away_and_gives_it_back(self):
        srv = self._srv(); svc = _svc(ADMIN, srv)
        self.assertEqual(svc.admin_person_disable({"id": "t9"}), {"id": "t9", "disabled": True})
        self.assertEqual(srv.calls[-1], ("rpc", "set_account_disabled", {"p_user": "t9", "p_disabled": True}))
        svc.admin_person_disable({"id": "t9", "disabled": False})
        self.assertEqual(srv.calls[-1][2]["p_disabled"], False)

    def test_nobody_disables_themselves_and_it_cannot_disable_an_administrator(self):
        srv = self._srv()
        with self.assertRaises(AppError) as e:
            _svc(ADMIN, srv).admin_person_disable({"id": "a1"})
        self.assertEqual(e.exception.code, "admin_self_disable")
        with self.assertRaises(AppError) as e:
            _svc(IT, srv).admin_person_disable({"id": "a2"})
        self.assertEqual(e.exception.code, "it_cannot_disable_admin")
        _svc(IT, srv).admin_person_disable({"id": "t9"})                         # but a teacher, yes
        with self.assertRaises(AppError):
            _svc(CONNECTED, srv).admin_person_disable({"id": "t9"})
        self.assertEqual([c for c in srv.calls if c[0] == "rpc"][-1][2]["p_user"], "t9")

    def test_the_people_list_says_who_is_disabled(self):
        srv = self._srv(); srv.tables["profiles"][0]["disabled_at"] = "2026-12-17T10:00:00Z"
        srv.tables["user_roles"] = []
        people = _svc(ADMIN, srv).admin_people()["people"]
        self.assertEqual({p["id"]: p["disabled"] for p in people}, {"t9": True, "a2": False})


class TestResetAndNumber(unittest.TestCase):
    def _srv(self):
        srv = Server()
        srv.tables["profiles"] = [{"id": "t9", "role": "teacher", "full_name": "Tea", "email": "t@x", "disabled_at": None},
                                  {"id": "a2", "role": "admin", "full_name": "Boss", "email": "b@x", "disabled_at": None}]
        srv.tables["user_roles"] = [{"user_id": "t9", "role": "teacher"}, {"user_id": "a2", "role": "admin"}]
        srv.rpc_result = {"admin_reset_password": "abcdef012345", "audit_unseen": 3}
        return srv

    def test_a_new_password_the_administration_anyone_it_not_an_administrator(self):
        srv = self._srv()
        self.assertEqual(_svc(ADMIN, srv).admin_person_reset_password({"id": "a2"}), {"id": "a2", "password": "abcdef012345"})      # the administration: anyone
        self.assertEqual(_svc(IT, srv).admin_person_reset_password({"id": "t9"})["password"], "abcdef012345")                        # IT: a teacher
        self.assertEqual(srv.calls[-1], ("rpc", "admin_reset_password", {"p_user": "t9"}))
        calls = len(srv.calls)
        with self.assertRaises(AppError) as e:
            _svc(IT, srv).admin_person_reset_password({"id": "a2"})
        self.assertEqual((e.exception.code, e.exception.status), ("it_cannot_reset_admin", 403))
        with self.assertRaises(AppError) as e:
            _svc(ADMIN, srv).admin_person_reset_password({"id": "a1"})                       # one's own
        self.assertEqual(e.exception.code, "admin_self_reset")
        with self.assertRaises(AppError):
            _svc(CONNECTED, srv).admin_person_reset_password({"id": "t9"})                   # a teacher cannot
        self.assertEqual(len(srv.calls), calls)                                              # none of the refusals reached the server

    def test_the_number_and_seeing_it(self):
        srv = self._srv(); svc = _svc(ADMIN, srv)
        self.assertEqual(svc.admin_unseen(), {"n": 3})
        svc.admin_seen()
        self.assertEqual(srv.calls[-1][1], "audit_mark_seen")
        old = Server(); old.rpc = lambda n, p=None: (_ for _ in ()).throw(AppError("cloud_error", "no function", status=502, http=404))
        self.assertEqual(_svc(ADMIN, old).admin_unseen(), {"n": 0})                          # an older school server just has no number

    def test_the_log_marks_what_the_administration_is_told_about(self):
        srv = self._srv()
        srv.tables["audit_log"] = [{"id": 1, "action": "reset_password", "target": "profiles"}, {"id": 2, "action": "insert", "target": "parent_students"}, {"id": 3, "action": "update", "target": "classes"}]
        rows = _svc(ADMIN, srv).admin_audit()["rows"]
        self.assertEqual([r["sensitive"] for r in rows], [True, True, False])

    def test_it_does_not_edit_an_administrator(self):
        srv = self._srv()
        with self.assertRaises(AppError) as e:
            _svc(IT, srv).admin_person_save({"id": "a2", "name": "Hacked"})
        self.assertEqual((e.exception.code, e.exception.status), ("it_cannot_edit_admin", 403))
        self.assertFalse([c for c in srv.calls if c[0] == "update"])
        _svc(IT, srv).admin_person_save({"id": "t9", "name": "Tea 2"})                       # a teacher, yes
        _svc(ADMIN, srv).admin_person_save({"id": "a2", "name": "Boss 2"})                   # the administration edits an administrator


class TestSchoolBasics(unittest.TestCase):
    def test_a_connected_teacher_cannot_change_the_school_name_or_days_and_takes_the_schools(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        mine = svc.get_settings()
        self.assertTrue(mine["school_locked"])
        svc.put_settings({"school_name": "My own school", "working_days": ["Sunday"], "subject": "Math"})
        got = svc.get_settings()
        self.assertEqual((got["school_name"], got["working_days"], got["subject"]), (mine["school_name"], mine["working_days"], "Math"))      # only what is his own changed
        srv.tables["school_settings"] = [{"key": "school_name", "value": "Our School"}, {"key": "working_days", "value": ["Sunday", "Monday", "Tuesday"]}, {"key": "grade_scale", "value": []}]
        self.assertTrue(svc.grade_settings_from_school()["school"])
        got = svc.get_settings()
        self.assertEqual((got["school_name"], got["working_days"]), ("Our School", ["Sunday", "Monday", "Tuesday"]))
        self.assertFalse(svc.grade_settings_from_school()["school"])                          # nothing new
        srv.tables["school_settings"][1]["value"] = ["Funday"]                                 # a day the app does not know is not taken
        svc.grade_settings_from_school()
        self.assertEqual(svc.get_settings()["working_days"], ["Sunday", "Monday", "Tuesday"])

    def test_the_administration_sends_them_and_a_teacher_alone_keeps_his_own(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        self.assertFalse(svc.get_settings()["school_locked"])
        out = svc.put_settings({"school_name": "Our School", "working_days": ["Sunday", "Monday"]})
        self.assertNotIn("school_pushed", out)
        rows = {r["key"]: r["value"] for r in srv.tables["school_settings"]}
        self.assertEqual(rows, {"school_name": "Our School", "working_days": ["Sunday", "Monday"]})
        svc.put_settings({"subject": "Art"})                                                   # nothing about the school: nothing sent
        srv.down = True
        self.assertFalse(svc.put_settings({"school_name": "Other"})["school_pushed"])           # saved here, and it says the server did not get it
        alone = _svc(None, Server())
        alone.put_settings({"school_name": "Mine"})
        self.assertEqual(alone.get_settings()["school_name"], "Mine")
        self.assertFalse(alone.get_settings()["school_locked"])

    def test_the_notice_knows_the_school_kind(self):
        self.assertIn("school", Service._CHANGE_KINDS)


SETUP = {"parts": [{"en": "Quiz", "ar": "اختبار قصير", "max": 10}, {"en": "Homework", "ar": "واجب", "max": 5}], "term_max": 40, "final_max": 60, "subject_max": {"Art": {"term_max": 30, "final_max": 30}}}


class TestSchoolMarks(unittest.TestCase):
    def tearDown(self):
        SC.apply_setup(None)

    def test_the_administration_saves_the_marks_and_they_are_checked(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        first = svc.admin_grade_setup()
        self.assertFalse(first["custom"])
        self.assertEqual(first["setup"], first["code"])
        out = svc.admin_grade_setup_save(SETUP)
        self.assertTrue(out["custom"])
        self.assertEqual([p["key"] for p in SC.PARTS], ["quiz", "homework"])
        self.assertEqual((SC.TERM_MAX, SC.FINAL_MAX, SC.SUBJECT_MAX["Art"]["final_max"]), (40, 60, 30))
        self.assertEqual(srv.tables["school_settings"][0]["key"], "grade_setup")
        for bad in ({**SETUP, "parts": []}, {**SETUP, "parts": [{"en": "", "max": 5}]}, {**SETUP, "parts": [{"en": "A", "max": 0}]}, {**SETUP, "parts": [{"en": "A", "max": 101}]},
                    {**SETUP, "parts": [{"en": "A", "max": 5}, {"en": "a", "max": 5}]}, {**SETUP, "final_max": ""}, {**SETUP, "parts": [{"en": f"P{i}", "max": 5} for i in range(11)]}):
            with self.assertRaises(AppError) as e:
                svc.admin_grade_setup_save(bad)
            self.assertEqual(e.exception.status, 400)
        self.assertEqual(len(SC.PARTS), 2)                                                    # a refused save changes nothing
        svc.admin_grade_setup_save({"term_max": "", "final_max": 50, "parts": [{"en": "Test", "max": 20}]})
        self.assertIsNone(SC.TERM_MAX)                                                        # blank = no conversion

    def test_going_back_to_the_programs_marks(self):
        srv = Server(); svc = _svc(ADMIN, srv)
        code = SC.code_setup()
        svc.admin_grade_setup_save(SETUP)
        out = svc.admin_grade_setup_save({"reset": True})
        self.assertFalse(out["custom"])
        self.assertEqual(SC.current_setup(), code)
        self.assertEqual(srv.tables["school_settings"], [])

    def test_a_connected_teacher_takes_them_and_cannot_change_the_parts(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        srv.tables["school_settings"] = [{"key": "grade_setup", "value": SETUP}]
        self.assertTrue(svc.grade_settings_from_school()["numbers"])
        self.assertEqual([p["key"] for p in SC.PARTS], ["quiz", "homework"])
        self.assertFalse(svc.grade_settings_from_school()["numbers"])                          # nothing new
        with self.assertRaises(AppError) as e:
            svc.grade_parts_put({"parts": [{"key": "x", "en": "X", "ar": "x", "max": 5}]})
        self.assertEqual(e.exception.code, "school_managed")
        srv.tables["school_settings"] = []                                                     # the administration went back to the program's
        self.assertTrue(svc.grade_settings_from_school()["numbers"])
        self.assertEqual(SC.current_setup(), SC.code_setup())

    def test_a_restart_keeps_the_copy_and_a_teacher_alone_never_uses_it(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        srv.tables["school_settings"] = [{"key": "grade_setup", "value": SETUP}]
        svc.grade_settings_from_school()
        SC.apply_setup(None)
        svc.school_numbers_apply()                                                             # as on starting the program
        self.assertEqual(len(SC.PARTS), 2)
        alone = _svc(None, Server())
        alone.store.write_json(alone._numbers_path(), SETUP)
        alone.school_numbers_apply()
        self.assertEqual(SC.current_setup(), SC.code_setup())
        damaged = _svc(CONNECTED, srv)
        damaged.store.write_json(damaged._numbers_path(), {"parts": "bad"})
        damaged.school_numbers_apply()                                                         # a damaged copy: the program's own
        self.assertEqual(SC.current_setup(), SC.code_setup())

    def test_a_teacher_cannot_write_them_and_the_notice_knows_the_kind(self):
        srv = Server(); svc = _svc(CONNECTED, srv)
        with self.assertRaises(AppError):
            svc.admin_grade_setup_save(SETUP)
        self.assertIn("grades", Service._CHANGE_KINDS)


if __name__ == "__main__":
    unittest.main()
