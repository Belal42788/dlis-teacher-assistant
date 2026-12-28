"""Cover for an absent teacher: the administration picks a FREE teacher for each lesson, the substitute gets it on Today (and one notice), nobody else is bothered."""
import datetime as _d
import tempfile
import unittest
import urllib.parse

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server import cover_service
from app.server.service import Service

DAY = "2026-10-28"        # a Wednesday
URL = "https://x.supabase.co"
real = _d.date


class Fixed(real):
    @classmethod
    def today(cls):
        return real.fromisoformat(DAY)


def _row(cls, day, period, subject, teacher, a, b):
    return {"class_id": cls, "day": day, "period": period, "subject": subject, "teacher": teacher, "start_time": a, "end_time": b}


TIMETABLE = [_row("g4-a", "Wednesday", "1", "Math", "Ali", "08:15", "08:55"), _row("g4-a", "Wednesday", "2", "Math", "Ali", "08:55", "09:35"),
             _row("g4-b", "Wednesday", "1", "Science", "Mona", "08:15", "08:55"), _row("g5-a", "Wednesday", "2", "Art", "Sara", "08:55", "09:35"),
             _row("g4-b", "Thursday", "1", "Science", "Ali / Mona", "08:15", "08:55"), _row("g4-b", "Thursday", "2", "", "", "08:55", "09:35")]
PEOPLE = [{"id": "u-ali", "full_name": "Ali", "role": "teacher", "disabled_at": None}, {"id": "u-mona", "full_name": "Mona", "role": "teacher", "disabled_at": None},
          {"id": "u-sara", "full_name": "Sara", "role": "teacher", "disabled_at": None}, {"id": "u-gone", "full_name": "Gone", "role": "teacher", "disabled_at": "2026-01-01"},
          {"id": "u-it", "full_name": "Ita", "role": "it", "disabled_at": None}]


class FakeServer:
    """Enough of the school server for these pages: select with eq./gte. filters, upsert and delete by key."""
    def __init__(self):
        self.t = {"class_timetable": list(TIMETABLE), "profiles": list(PEOPLE), "substitutions": [], "school_changes": []}

    def select(self, table, query):
        q = {k: v[0] for k, v in urllib.parse.parse_qs(query.replace("+", "%2B")).items()}
        rows = list(self.t[table])
        for k, v in q.items():
            if k in ("select", "order", "limit"):
                continue
            if v == "is.null":
                rows = [r for r in rows if not r.get(k)]
            elif v.startswith("in."):
                rows = [r for r in rows if r.get(k) in v[4:-1].split(",")]
            elif v.startswith("eq."):
                rows = [r for r in rows if str(r.get(k)) == v[3:]]
            elif v.startswith("gte."):
                rows = [r for r in rows if str(r.get(k)) >= v[4:]]
            elif v.startswith("gt."):
                rows = [r for r in rows if int(r.get(k)) > int(v[3:])]
        return rows

    def upsert(self, table, rows, on=""):
        keys = on.split(",")
        for r in rows:
            r = {**r, "at": f"2026-10-27T10:00:0{len(self.t[table]) % 10}+00:00"}
            self.t[table] = [x for x in self.t[table] if any(x[k] != r[k] for k in keys)] + [r]
        return rows

    def delete(self, table, query):
        q = dict(p.split("=", 1) for p in query.split("&"))
        self.t[table] = [r for r in self.t[table] if not all(str(r[k]) == urllib.parse.unquote(v)[3:] for k, v in q.items())]


def _svc(srv, role, uid="u-admin", structure=None):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.build_structure(structure or {"g5": ["A"]})
    svc.put_settings({"teacher_name": "Sara", "subject": "Art"})
    svc.put_timetable({"grid": {"Wednesday": {"2": "g5-a"}}})
    svc.put_calendar(svc.school_calendar())
    cfg = svc._cloud_cfg(); cfg.update(url=URL, key="k", mode="online", role=role, uid=uid, refresh="r"); svc._cloud_save(cfg)
    svc._cloud_client = lambda: srv
    svc._identity_done = True
    return svc


class TestCoverAdmin(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer(); self.svc = _svc(self.srv, "admin")
        self._old = cover_service.date; cover_service.date = Fixed

    def tearDown(self):
        cover_service.date = self._old

    def test_only_the_administration_reaches_it(self):
        t = _svc(self.srv, "teacher", "u-sara")
        with self.assertRaises(AppError) as e:
            t.cover_overview({"date": DAY, "teacher": "Ali"})
        self.assertEqual(e.exception.code, "cloud_admin_only")

    def test_the_page_lists_the_absent_teachers_lessons_and_only_the_teachers_who_are_free_then(self):
        top = self.svc.cover_overview()
        self.assertEqual(top["teachers"], ["Ali", "Mona", "Sara"])                   # accounts that can teach: not the disabled one, not IT
        out = self.svc.cover_overview({"date": DAY, "teacher": "Ali"})
        self.assertEqual([(x["class_id"], x["period"], x["subject"]) for x in out["lessons"]], [("g4-a", "1", "Math"), ("g4-a", "2", "Math")])
        free = {x["period"]: [p["name"] for p in x["free"]] for x in out["lessons"]}
        self.assertEqual(free, {"1": ["Sara"], "2": ["Mona"]})                      # Mona teaches at 1, Sara at 2, Ali is the absent one
        self.assertEqual(self.svc.cover_overview({"date": "2026-10-29", "teacher": "Ali"})["lessons"][0]["class_id"], "g4-b")     # "Ali / Mona" on Thursday: his lesson too
        self.assertEqual(self.svc.cover_overview({"date": "2026-10-30", "teacher": "Ali"})["lessons"], [])                         # Friday: none
        with self.assertRaises(AppError):
            self.svc.cover_overview({"date": "28/10", "teacher": "Ali"})

    def test_saving_keeps_one_row_per_lesson_and_takes_it_away_with_an_empty_choice(self):
        r = self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g4-a", "period": "1", "sub_id": "u-sara"}, {"class_id": "g4-a", "period": "2", "sub_id": "u-mona"}]})
        self.assertEqual((r["saved"], r["removed"]), (2, 0))
        rows = {x["period"]: x for x in self.srv.t["substitutions"]}
        self.assertEqual((rows["1"]["sub_name"], rows["1"]["subject"], rows["1"]["absent_name"], rows["1"]["sub_id"]), ("Sara", "Math", "Ali", "u-sara"))
        shown = {x["period"]: x["sub_name"] for x in self.svc.cover_overview({"date": DAY, "teacher": "Ali"})["lessons"]}
        self.assertEqual(shown, {"1": "Sara", "2": "Mona"})
        self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g4-a", "period": "1", "sub_id": "u-sara"}]})      # again: still one row
        self.assertEqual(len(self.srv.t["substitutions"]), 2)
        r = self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g4-a", "period": "2", "sub_id": ""}]})
        self.assertEqual((r["saved"], r["removed"], len(self.srv.t["substitutions"])), (0, 1, 1))

    def test_a_busy_or_wrong_choice_is_refused_even_if_the_page_sent_it(self):
        ok = {"class_id": "g4-a", "period": "1"}
        for sub, code in (("u-mona", "teacher_busy"), ("u-ali", "bad_request"), ("u-gone", "bad_request"), ("u-it", "bad_request"), ("nobody", "bad_request")):
            with self.assertRaises(AppError, msg=sub) as e:
                self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{**ok, "sub_id": sub}]})
            self.assertEqual(e.exception.code, code, sub)
        with self.assertRaises(AppError):                                          # not a lesson of that teacher
            self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g4-b", "period": "1", "sub_id": "u-sara"}]})
        with self.assertRaises(AppError):                                          # the past
            cover_service.date = type("P", (real,), {"today": classmethod(lambda cls: real(2026, 11, 2))})
            self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{**ok, "sub_id": "u-sara"}]})
        self.assertEqual(self.srv.t["substitutions"], [])

    def test_a_substitute_who_already_has_a_cover_then_is_busy_for_the_next_one(self):
        self.srv.t["class_timetable"].append(_row("g6-a", "Wednesday", "1", "Art", "Ali", "08:15", "08:55"))        # Ali teaches two classes in period 1
        self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g4-a", "period": "1", "sub_id": "u-sara"}]})
        with self.assertRaises(AppError) as e:
            self.svc.cover_save({"date": DAY, "teacher": "Ali", "items": [{"class_id": "g6-a", "period": "1", "sub_id": "u-sara"}]})
        self.assertEqual(e.exception.code, "teacher_busy")
        lessons = {x["class_id"]: x for x in self.svc.cover_overview({"date": DAY, "teacher": "Ali"})["lessons"]}
        self.assertNotIn("Sara", [p["name"] for p in lessons["g6-a"]["free"]])

    def test_one_teachers_own_week(self):
        out = self.svc.cover_timetable({"teacher": "Mona"})
        self.assertEqual([(x["class_id"], x["period"]) for x in out["days"]["Wednesday"]], [("g4-b", "1")])
        self.assertEqual([(x["class_id"], x["period"]) for x in out["days"]["Thursday"]], [("g4-b", "1")])
        with self.assertRaises(AppError):
            self.svc.cover_timetable({})


class TestCoverTeacher(unittest.TestCase):
    def setUp(self):
        self.srv = FakeServer()
        self.svc = _svc(self.srv, "teacher", "u-sara")
        self._old = cover_service.date; cover_service.date = Fixed

    def tearDown(self):
        cover_service.date = self._old

    def _give(self, period="1", n=1):
        self.srv.upsert("substitutions", [{"day": DAY, "class_id": "g4-a", "period": period, "subject": "Math", "absent_name": "Ali", "sub_id": "u-sara", "sub_name": "Sara"}], "day,class_id,period")
        self.srv.t["school_changes"].append({"id": n, "kind": "cover"})

    def test_the_first_look_is_no_news_and_a_new_cover_is_news_once(self):
        self._give("1", 1)
        self.assertNotIn("cover", self.svc.school_changes()["kinds"])             # already there when this computer first looked
        self.assertEqual(self.svc.school_changes()["kinds"], [])
        self._give("2", 2)
        self.assertEqual(self.svc.school_changes()["kinds"], ["cover"])
        self.assertEqual(self.svc.school_changes()["kinds"], ["cover"])           # stays until he has seen it
        self.svc.school_changes_seen(2)
        self.assertEqual(self.svc.school_changes()["kinds"], [])

    def test_somebody_elses_cover_is_not_my_notice_or_my_lesson(self):
        self.srv.upsert("substitutions", [{"day": DAY, "class_id": "g4-a", "period": "1", "subject": "Math", "absent_name": "Ali", "sub_id": "u-mona", "sub_name": "Mona"}], "day,class_id,period")
        self.srv.t["school_changes"].append({"id": 1, "kind": "cover"})
        self.svc.school_changes()
        self.srv.t["school_changes"].append({"id": 2, "kind": "cover"})
        self.assertEqual(self.svc.school_changes()["kinds"], [])
        self.assertEqual([s["room_id"] for s in self.svc.today(DAY)["sessions"]], ["g5-a"])

    def test_the_cover_is_a_lesson_on_today_even_for_a_class_he_does_not_teach_and_is_not_saved(self):
        self.svc.school_changes()
        self._give("1", 1)
        self.svc.school_changes()
        sessions = self.svc.today(DAY)["sessions"]
        cover = next(s for s in sessions if s.get("kind") == "cover")
        self.assertEqual((cover["room_id"], cover["period"], cover["note"], cover["school"], cover["label_en"]), ("g4-a", "1", "Ali", True, "Grade 4 A"))
        self.assertTrue(cover["label_ar"].endswith("A"))
        self.assertEqual({s["room_id"] for s in sessions}, {"g4-a", "g5-a"})
        self.assertEqual(self.svc.store.load_timetable().overrides, {})            # nothing was written into his own timetable
        self.assertEqual([r.id for r in self.svc.store.load_structure().rooms], ["g5-a"])

    def test_no_internet_keeps_the_last_copy(self):
        self.svc.school_changes(); self._give("1", 1); self.svc.school_changes()
        def down(*a, **k):
            raise AppError("cloud_offline", "no internet", status=503)
        self.srv.select = down
        self.svc._covers_refresh(self.svc._cloud_cfg())
        self.assertEqual([s["room_id"] for s in self.svc.today(DAY)["sessions"] if s.get("kind") == "cover"], ["g4-a"])

    def test_a_teacher_on_his_own_has_none(self):
        solo = Service(); solo.store = DataStore(tempfile.mkdtemp())
        self.assertEqual(solo._covers_on(DAY), [])


if __name__ == "__main__":
    unittest.main()
