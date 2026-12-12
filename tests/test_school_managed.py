"""Connected to a school means the school's administration edits the timetable, the bell times and the term dates.
Not connected to any school means the teacher edits them himself. A broken internet changes nothing either way."""
import tempfile
import unittest

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core.errors import AppError
from app.core.store import DataStore
from app.server.service import Service


def _svc(**cloud):
    svc = Service(); svc.store = DataStore(tempfile.mkdtemp())
    svc.put_settings({"teacher_name": "T", "subject": "ICT"})
    svc.build_structure({"g4": ["A"]})
    svc.put_calendar(svc.school_calendar())
    if cloud:
        cfg = svc._cloud_cfg(); cfg.update(cloud); svc._cloud_save(cfg)
    return svc


CONNECTED = dict(url="https://x.supabase.co", key="k", mode="online", role="teacher")


class TestSchoolManaged(unittest.TestCase):
    def test_who_is_managed(self):
        self.assertFalse(_svc().school_managed())                                          # never connected
        self.assertFalse(_svc(url="https://x.supabase.co", key="k", mode="offline").school_managed())   # left the school: works alone
        self.assertFalse(_svc(url="https://x.supabase.co", key="k", mode="").school_managed())          # not decided yet
        self.assertFalse(_svc(**dict(CONNECTED, role="admin")).school_managed())           # the administration edits
        self.assertFalse(_svc(**dict(CONNECTED, role="it")).school_managed())
        self.assertTrue(_svc(**CONNECTED).school_managed())
        self.assertTrue(_svc(**dict(CONNECTED, role="")).school_managed())                 # signed in but the role is not known yet (no internet): still the school's
        self.assertTrue(_svc(**dict(CONNECTED, role="parent")).school_managed())

    def test_a_connected_teacher_cannot_change_the_timetable_or_bell(self):
        svc = _svc(**CONNECTED)
        for call in (lambda: svc.put_timetable({"grid": {"Sunday": {"1": "g4-a"}}}),
                     lambda: svc.put_bell({"bell": {}}),
                     lambda: svc.reset_bell()):
            with self.assertRaises(AppError) as e:
                call()
            self.assertEqual((e.exception.code, e.exception.status), ("school_managed", 403))

    def test_the_same_teacher_works_freely_when_not_connected(self):
        svc = _svc(url="https://x.supabase.co", key="k", mode="offline")
        svc.put_timetable({"grid": {"Sunday": {"1": "g4-a"}}})
        self.assertEqual(svc.get_timetable()["grid"]["Sunday"]["1"], "g4-a")
        svc.reset_bell()

    def test_the_administration_can_edit(self):
        svc = _svc(**dict(CONNECTED, role="admin"))
        svc.put_timetable({"grid": {"Sunday": {"1": "g4-a"}}})
        svc.reset_bell()

    def test_calendar_terms_and_holidays_are_the_schools_but_own_notes_stay_free(self):
        svc = _svc(**CONNECTED)
        cal = svc.get_calendar()
        same = {k: cal[k] for k in ("academic_year", "trimesters", "holidays")}
        svc.put_calendar(dict(cal))                                                        # nothing of the school's changed: fine
        mine = dict(cal, events=[{"date": "2026-11-02", "name": "My trip"}]) if "events" in cal else dict(cal)
        svc.put_calendar(mine)
        with self.assertRaises(AppError) as e:
            svc.put_calendar(dict(cal, holidays=same["holidays"] + [{"start": "2026-11-15", "end": "", "name": "Extra"}]))
        self.assertEqual(e.exception.code, "school_managed")
        tri = [dict(t) for t in same["trimesters"]]
        if tri:
            tri[0]["end"] = "2026-12-31"
            with self.assertRaises(AppError):
                svc.put_calendar(dict(cal, trimesters=tri))

    def test_get_cloud_says_managed(self):
        self.assertTrue(_svc(**CONNECTED).get_cloud()["managed"])
        self.assertFalse(_svc().get_cloud()["managed"])


if __name__ == "__main__":
    unittest.main()
