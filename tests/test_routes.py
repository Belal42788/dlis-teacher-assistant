"""The table of addresses (app/server/routes.py): every address says who may use it, none is hidden behind another, the page asks only for addresses that exist,
and the ones marked "administration only" really refuse a teacher."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nonet

nonet.install()
os.environ["DLIS_APP_HOME"] = tempfile.mkdtemp()
os.environ["DLIS_NO_OPEN"] = "1"
os.environ["DLIS_SCHOOL_DATA"] = str(Path(__file__).resolve().parent / "fixtures" / "school_data")

from app.core.errors import AppError
from app.core.store import DataStore
from app.server import routes as R
from app.server.service import Service

ROOT = Path(__file__).resolve().parents[1]
# an address in a pattern's brackets, with a value that fits it
_SAMPLES = ((r"\(\[0-9a-f-\]\{36\}\)", "00000000-0000-0000-0000-000000000000"), (r"\(\[0-9a-f\]\{10\}\)", "0123456789"), (r"\([^)]*\)", "x1"))
# these open windows, install, restart or sign in/out: not run blindly by a test
_NOT_RUN = re.compile(r"/api/(fs/native|update/install|update/launch|open|open-url|import/legacy|health/restore|cloud/(login|forget|logout|join))")


def sample(pattern: str) -> str:
    for a, b in _SAMPLES:
        pattern = re.sub(a, b, pattern)
    return pattern


class _NoServer:
    """A school server that is never there: any call to it fails at once, as a lost connection would."""
    def __getattr__(self, name):
        def fail(*a, **k):
            raise AppError("cloud_offline", "no server in this test", status=502)
        return fail


class TestRouteTable(unittest.TestCase):
    def test_every_address_says_who_may_use_it(self):
        for r in R.ROUTES:
            self.assertIn(r.auth, R.AUTH_KINDS, f"{r.verb} {r.pattern} has no `auth` (local / school / admin): decide who may use it")
        self.assertEqual({r.auth for r in R.ROUTES}, set(R.AUTH_KINDS), "every kind is used at least once")

    def test_no_address_is_listed_twice(self):
        seen = [(r.verb, r.pattern) for r in R.ROUTES]
        self.assertEqual(len(seen), len(set(seen)))

    def test_no_row_is_hidden_behind_an_earlier_one(self):
        for r in R.ROUTES:
            found, _m, _k = R.find(r.verb, sample(r.pattern))
            self.assertIs(found, r, f"{r.verb} {r.pattern} is answered by another row")

    def test_a_known_address_with_the_wrong_verb_is_405_and_an_unknown_one_404(self):
        self.assertEqual(R.find("DELETE", "/api/bank")[2], True)
        self.assertEqual(R.find("DELETE", "/api/no-such-thing"), (None, None, False))

    def test_the_server_file_holds_no_addresses_of_its_own(self):
        src = (ROOT / "app" / "server" / "http.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'\("(GET|POST|PUT)", r?"/api/', src), "add addresses to app/server/routes.py, with who may use them")

    def test_the_page_asks_only_for_addresses_that_exist(self):
        lit = re.compile(r"[\"'`](/api/[^\"'`]*)[\"'`]")
        fills = ("x1", "0123456789", "00000000-0000-0000-0000-000000000000")       # what a ${...} in the page may stand for
        missing = []
        for f in sorted((ROOT / "app" / "web" / "js").rglob("*.js")):
            for raw in lit.findall(f.read_text(encoding="utf-8")):
                if raw.count("${") > raw.count("}"):                # the quote was inside the ${...}: keep what is before it
                    raw = raw[:raw.rindex("${")]
                head = raw.split("?")[0]
                if not any(rx.fullmatch(re.sub(r"\$\{[^}]*\}", fill, head)) for fill in fills for _r, rx in R._COMPILED):
                    missing.append(f"{f.name}: {raw}")
        self.assertEqual(missing, [])


class TestAdminOnly(unittest.TestCase):
    """Run every address as a signed-in TEACHER: exactly the ones marked `admin` refuse with cloud_admin_only (and not one more, not one less)."""
    @classmethod
    def setUpClass(cls):
        cls.svc = Service()
        cls.svc.store = DataStore(tempfile.mkdtemp())
        cls.svc.put_settings({"teacher_name": "T", "subject": "ICT"})
        cls.svc.build_structure({"g4": ["A"]})
        cls.svc.put_students("g4-a", ["سارة علي حسن"])
        base = cls.svc._cloud_cfg()
        cls.svc._cloud_cfg = lambda: {**base, "role": "teacher", "url": "https://x.supabase.co", "key": "k", "refresh": "r", "uid": "u1", "mode": "online"}
        cls.svc._cloud_client = lambda: _NoServer()

    def outcome(self, r: R.Route) -> str:
        found, m, _k = R.find(r.verb, sample(r.pattern))
        try:
            found.fn(self.svc, m, {}, {})
        except AppError as e:
            return e.code
        except Exception:                      # a bad empty request is not what this test is about
            return "other"
        return "ok"

    def test_exactly_the_admin_addresses_refuse_a_teacher(self):
        with mock.patch("time.sleep", lambda s: None):
            got = {f"{r.verb} {r.pattern}" for r in R.ROUTES if r.fn is not None and not _NOT_RUN.match(r.pattern) and self.outcome(r) == "cloud_admin_only"}
        want = {f"{r.verb} {r.pattern}" for r in R.ROUTES if r.auth == R.ADMIN}
        self.assertEqual(sorted(want - got), [], "marked admin but a teacher gets in")
        self.assertEqual(sorted(got - want), [], "refuses a teacher but is not marked admin")


if __name__ == "__main__":
    unittest.main()
