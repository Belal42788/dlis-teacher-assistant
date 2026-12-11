"""The school server answers at most 1000 rows per request and says nothing about the rest.
A school-wide read used to lose whole classes silently (administration's results page: most classes "sent nothing"). These tests run the real Cloud client
against a small model of that server (filters, order, the 1000 cap) with a school of 12 classes x 50 students x 6 subjects x 3 trimesters = 10,800 result rows."""
import urllib.parse
from unittest import mock

from helpers import AiCase
from app.core.cloud import Cloud

CLASSES = [f"c{i:02d}" for i in range(12)]
SUBJECTS = ["Math", "Science", "Arabic", "English", "ICT", "Art"]
STUDENTS = [{"code": f"{c}-{n:02d}", "class_id": c, "display_name": f"Student {c} {n}", "display_name_en": ""} for c in CLASSES for n in range(50)]
RESULTS = [{"student_code": s["code"], "trimester": t, "subject": sub, "avg_score": 60.0, "final_score": 10.0, "avg_max": 85, "final_max": 15, "parts": None}
           for s in STUDENTS for t in range(3) for sub in SUBJECTS]
TABLES = {"students": STUDENTS, "results": RESULTS, "results_release": [], "class_timetable": []}


class Model(Cloud):
    """The real client, with the network replaced by a model of PostgREST: eq. and in. filters, order, limit, offset, and the 1000-row cap."""
    def __init__(self):
        super().__init__("https://x.supabase.co", "k")
        self.requests = []

    def _token(self):
        return "t"

    def _call(self, method, path, body=None, token=None, extra=None):
        self.requests.append(path)
        u = urllib.parse.urlparse(path)
        table, qs = u.path.rsplit("/", 1)[1], urllib.parse.parse_qs(u.query, keep_blank_values=True)
        rows = list(TABLES.get(table, []))
        for col, vals in qs.items():
            v = vals[0]
            if v.startswith("eq."):
                rows = [r for r in rows if str(r.get(col)) == urllib.parse.unquote(v[3:])]
            elif v.startswith("in.("):
                want = {urllib.parse.unquote(x) for x in v[4:-1].split(",")}
                rows = [r for r in rows if str(r.get(col)) in want]
        order = [c.split(".")[0] for c in qs.get("order", [""])[0].split(",") if c]
        if order:
            rows.sort(key=lambda r: tuple(str(r.get(c)) for c in order))
        off, lim = int(qs.get("offset", ["0"])[0]), min(int(qs.get("limit", ["1000"])[0]), 1000)       # the server's cap, whatever the request says
        cols = qs.get("select", ["*"])[0].split(",")
        return [{c: r.get(c) for c in cols} if cols != ["*"] else dict(r) for r in rows[off:off + lim]]


class TestReadsPastTheCap(AiCase):
    def test_a_read_that_asks_for_more_than_1000_rows_gets_all_of_them_once(self):
        c = Model()
        rows = c.select("results", "select=student_code,trimester,subject&limit=50000")
        self.assertEqual(len(rows), 10800)
        self.assertEqual(len({(r["student_code"], r["trimester"], r["subject"]) for r in rows}), 10800)      # no row twice, none missed between two pages
        self.assertEqual(len(c.requests), 11)
        c.requests.clear()
        self.assertEqual(len(c.select("students", "select=code&order=display_name&limit=2000")), 600)
        self.assertIn("order=display_name,code", c.requests[0])                                              # a stable order, even where the caller has its own

    def test_a_small_read_is_one_plain_request(self):
        c = Model()
        self.assertEqual(len(c.select("students", "select=code&class_id=eq.c03&limit=1000")), 50)
        self.assertEqual(len(c.requests), 1)
        self.assertNotIn("offset", c.requests[0])

    def test_every_class_of_a_large_school_shows_its_subjects_and_can_be_published(self):
        c = Model()
        cfg = {"role": "admin", "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=c):
            self.assertEqual(self.svc.results_admin_classes()["classes"], CLASSES)
            for cls in (CLASSES[0], CLASSES[5], CLASSES[-1]):
                o = self.svc.results_admin_overview(cls, 1)
                self.assertEqual(o["students"], 50)
                self.assertEqual(sorted(s["subject"] for s in o["subjects"]), sorted(SUBJECTS), cls)
                self.assertTrue(all(s["students"] == 50 and s["complete"] == 50 for s in o["subjects"]), cls)
            out = self.svc.results_certificates({"class_id": CLASSES[-1], "trimester": 2, "lang": "en"})
            self.assertTrue(out)
