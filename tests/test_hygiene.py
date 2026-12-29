"""Rules that keep the code from getting tangled again. Each one fails with a message that says what to fix."""
import ast
import collections
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import nonet
nonet.install()
APP = ROOT / "app"


def py_files(folder=APP):
    return [p for p in folder.rglob("*.py") if "__pycache__" not in p.parts]


def module_name(p: Path) -> str:
    parts = list(p.relative_to(ROOT).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


class TestLayers(unittest.TestCase):
    def test_core_never_imports_the_server_or_the_window(self):
        """app/core is the part that knows about files and documents; it must work without the web server on top of it."""
        for p in py_files(APP / "core"):
            for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
                if isinstance(n, ast.ImportFrom):
                    target = ("." * n.level) + (n.module or "")
                    bad = n.module and (n.module.split(".")[0] in ("server", "launcher") or n.module.startswith(("app.server", "app.launcher")))
                    self.assertFalse(bad or target.startswith("..server") or target.startswith("..launcher"), f"{p.name} imports {target}: core must not depend on server")

    def test_no_import_cycles_at_module_level(self):
        mods = {module_name(p): p for p in py_files()}
        graph = collections.defaultdict(set)
        for name, p in mods.items():
            pkg = name if p.name == "__init__.py" else name.rsplit(".", 1)[0]
            for n in ast.parse(p.read_text(encoding="utf-8")).body:   # only imports at the top of the file: the ones inside functions are the usual way out of a cycle
                if isinstance(n, ast.ImportFrom):
                    base = pkg.split(".")
                    if n.level:
                        base = base[:len(base) - (n.level - 1)]
                        target = ".".join(base + ([n.module] if n.module else []))
                    else:
                        target = n.module or ""
                    for cand in [target] + [f"{target}.{a.name}" for a in n.names]:
                        if cand in mods and cand != name:
                            graph[name].add(cand)
        found, seen = [], set()

        def walk(u, path):
            if u in path:
                found.append(" -> ".join(path[path.index(u):] + [u]))
            elif u not in seen:
                seen.add(u)
                for v in sorted(graph[u]):
                    walk(v, path + [u])
        for u in sorted(graph):
            walk(u, [])
        self.assertEqual(found, [], "modules import each other in a circle")


class TestDeadCode(unittest.TestCase):
    # Names that are called from outside Python: the window's JavaScript bridge, the web server's own method names, the HTML parser's hooks.
    ALLOWED = {"toggle_maximize", "start_drag", "reminder_stop", "reminder_alert", "play_sound", "do_PUT", "handle_starttag", "handle_endtag", "handle_data", "redirect_request", "_days", "_time", "_title", "_summer", "_school"}

    def test_every_function_in_app_is_used_somewhere(self):
        texts = {p: p.read_text(encoding="utf-8") for p in py_files(ROOT) if ".git" not in p.parts}
        words = collections.Counter(re.findall(r"[A-Za-z_]\w*", "\n".join(texts.values())))
        dead = []
        for p in py_files():
            for n in ast.walk(ast.parse(texts[p])):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith(("__", "test")) and n.name not in self.ALLOWED and words[n.name] <= 1:
                    dead.append(f"{p.relative_to(ROOT)}:{n.lineno} {n.name}")
        self.assertEqual(dead, [], "nobody calls these: delete them (or add to ALLOWED if the call comes from outside Python)")


class TestWebFiles(unittest.TestCase):
    def test_english_texts_use_real_plurals_not_a_bracketed_s(self):
        """«3 day(s) late» reads badly: counts use the {n|one|many} form instead (topic(s) as a list of topics is allowed)."""
        bad = []
        for p in (APP / "web" / "js" / "i18n_en.js", ROOT / "portal" / "js" / "i18n.js"):
            for line in p.read_text(encoding="utf-8").splitlines():
                for m in re.finditer(r'(\w+): "([^"]*\w\((?:s|es)\)[^"]*)"', line):
                    if m.group(1) not in ("rv_lead", "rv_topic_ph"):
                        bad.append(f"{p.name}: {m.group(1)}")
        self.assertEqual(bad, [])

    def test_every_error_code_has_a_message_in_both_languages_and_no_key_is_written_twice(self):
        """An error the teacher can meet must be said in the teacher's language: a code with no err_ text shows the server's English sentence.
        A key written twice means one of the two texts is never shown."""
        codes = set()
        for p in APP.rglob("*.py"):
            codes |= set(re.findall(r'AppError\(\s*"([a-z0-9_]+)"', p.read_text(encoding="utf-8")))
        for lang in ("ar", "en"):
            text = (APP / "web" / "js" / f"i18n_{lang}.js").read_text(encoding="utf-8")
            allkeys = re.findall(r"\b(err_[a-z0-9_]+): ", text)
            twice = sorted(k for k, n in collections.Counter(allkeys).items() if n > 1)
            self.assertEqual(twice, [], f"{lang}: written twice")
            self.assertEqual(sorted(c for c in codes if f"err_{c}" not in set(allkeys)), [], f"{lang}: codes with no message")

    def test_every_javascript_file_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        tmp = ROOT / "app" / "web" / "_syntax_check.mjs"
        bad = []
        try:
            for p in sorted((APP / "web" / "js").rglob("*.js")):
                tmp.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
                r = subprocess.run([node, "--check", str(tmp)], capture_output=True, text=True)
                if r.returncode:
                    bad.append(f"{p.relative_to(ROOT)}: {r.stderr.strip().splitlines()[0] if r.stderr.strip() else 'error'}")
        finally:
            tmp.unlink(missing_ok=True)
        self.assertEqual(bad, [])

    def test_no_css_declaration_that_never_applies(self):
        import css_dedupe
        dead = css_dedupe.analyse(css_dedupe.CSS.read_text(encoding="utf-8"))
        self.assertEqual([(sel, prop) for _s, _e, sel, prop in dead], [], "the same rule is written again later: run  python scripts/css_dedupe.py --fix")


class TestDocs(unittest.TestCase):
    def test_developer_guide_matches_the_code(self):
        import make_dev_docs
        old = make_dev_docs.DOC.read_text(encoding="utf-8")
        self.assertEqual(make_dev_docs.render(old), old, "docs/DEVELOPER.md is out of date: run  python scripts/make_dev_docs.py")


class TestPageList(unittest.TestCase):
    def test_the_usage_counter_knows_every_page(self):
        """The counter silently ignored 10 newer pages once. Now a new page in main.js must be added to PAGE_IDS too."""
        from app.server.service import Service
        main = (ROOT / "app/web/js/main.js").read_text(encoding="utf-8")
        ids = set(re.findall(r'\{ id: "([a-z_]+)"', main)) - {"titlebar"}
        self.assertEqual(ids, set(Service.PAGE_IDS))


class TestNoInternet(unittest.TestCase):
    """A test that quietly used the real internet passed on the developer's computer and failed on GitHub. Never again."""

    def test_every_test_file_cuts_the_internet(self):
        self.assertIn("nonet.install()", (ROOT / "tests" / "helpers.py").read_text(encoding="utf-8"))   # the shared header the test files import
        for f in sorted((ROOT / "tests").glob("test_*.py")):
            text = f.read_text(encoding="utf-8")
            self.assertTrue("nonet.install()" in text or re.search(r"(?m)^(from helpers import|import helpers)\b", text),
                            f"{f.name} must call nonet.install() (or import helpers, which does) near the top")

    def test_other_computers_are_unreachable_but_this_one_is(self):
        import socket
        import urllib.error
        import urllib.request
        before = len(nonet.ATTEMPTS)
        with self.assertRaises((urllib.error.URLError, OSError)):
            urllib.request.urlopen("https://image.pollinations.ai/prompt/x", timeout=5)
        self.assertGreater(len(nonet.ATTEMPTS), before)
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
        c = socket.create_connection(("127.0.0.1", srv.getsockname()[1]), timeout=2)     # the app's own local server must still work
        c.close(); srv.close()


class TestPrivateSchoolData(unittest.TestCase):
    def test_student_lists_and_timetables_stay_out_of_the_public_code(self):
        """A school's real student names and teachers' timetables are private: git must ignore them (the build reads them from secrets)."""
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for f in ("resources/school_roster.json", "resources/teacher_timetables.json"):
            self.assertIn(f, ignore, f"{f} must be listed in .gitignore")
        if shutil.which("git") and (ROOT / ".git").exists():
            tracked = subprocess.run(["git", "ls-files", "resources"], cwd=ROOT, capture_output=True, text=True).stdout.split()
            self.assertFalse({"resources/school_roster.json", "resources/teacher_timetables.json"} & set(tracked), "private school data is tracked by git")

    def test_github_builds_never_pack_private_school_data(self):
        """The repository is public, so every installer built or released on GitHub is public too: no step may put the lists inside."""
        for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            for bad in ("SCHOOL_ROSTER_JSON", "SCHOOL_TIMETABLES_JSON", "resources/school_roster.json", "resources/teacher_timetables.json"):
                self.assertNotIn(bad, text, f"{wf.name} must not write {bad} into a build")
        import importlib.util
        spec = importlib.util.spec_from_file_location("school_check", ROOT / "scripts" / "school_check.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "resources").mkdir(); (Path(d) / "resources" / "school_server.json").write_text('{"url":"","key":""}', encoding="utf-8")
            (Path(d) / "resources" / "school_roster.json").write_text("{}", encoding="utf-8")
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                self.assertTrue([x for x in mod.problems(Path(d)) if x[0] == "error"], "a GitHub build with the private list must be refused")
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
                self.assertFalse([x for x in mod.problems(Path(d)) if x[0] == "error"], "on the school's own computer it is only a reminder")


class TestSchoolName(unittest.TestCase):
    """The school's English name is written one way everywhere: as on the school's own site, "Dar Lokman International School" (decided by the school's owner)."""
    OLD = re.compile(r"luqman", re.I)

    def test_the_english_name_is_the_same_in_every_file(self):
        from app.core import school_config as SC
        self.assertEqual(SC.SCHOOL_NAME_EN, "Dar Lokman International School")
        bad = []
        for folder in ("app", "portal", "resources", "installer", "scripts", "docs", "."):
            files = (ROOT / folder).glob("*") if folder == "." else (ROOT / folder).rglob("*")
            for f in files:
                if f.is_file() and f.suffix in (".py", ".js", ".html", ".css", ".json", ".md", ".iss", ".txt") and "node_modules" not in f.parts:
                    for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if self.OLD.search(line) and "SCHOOL_NAME_EN_BEFORE" not in line and not line.lstrip().startswith("#"):
                            bad.append(f"{f.relative_to(ROOT)}:{n}")
        self.assertEqual(sorted(set(bad)), [])

    def test_the_arabic_name_is_the_same_in_every_file(self):
        """«مدرسة دار لقمان الدولية» (decided by the school's owner): no «الحكيم» in the name anywhere, and the certificates and Arabic documents print this one."""
        from app.core import result_certificate as RC
        from app.core import school_config as SC
        self.assertEqual(SC.SCHOOL_NAME_AR, "مدرسة دار لقمان الدولية")
        self.assertEqual(RC._TXT["ar"]["school"], "مدرسة دار لقمان الدولية")      # what the certificate prints
        bad = []
        for folder in ("app", "portal", "resources", "installer", "scripts", "docs", "tests", "."):
            files = (ROOT / folder).glob("*") if folder == "." else (ROOT / folder).rglob("*")
            for f in files:
                if f.is_file() and f.suffix in (".py", ".js", ".html", ".css", ".json", ".md", ".iss", ".txt") and "node_modules" not in f.parts and f.name != "test_hygiene.py":
                    for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                        if "لقمان الحكيم" in line:
                            bad.append(f"{f.relative_to(ROOT)}:{n}")
        self.assertEqual(sorted(set(bad)), [])

    def test_the_map_links_search_for_the_same_name(self):
        page = (ROOT / "portal" / "js" / "landing-page.js").read_text(encoding="utf-8")
        links = re.findall(r"(?:query|q)=([^&\"']*)", page)
        self.assertTrue(links)
        for q in links:
            self.assertIn("Dar%20Lokman%20International%20School", q)

    def test_a_saved_old_name_becomes_the_current_one_and_a_teachers_own_name_stays(self):
        from app.core import school_config as SC
        from app.core.models import Settings
        self.assertEqual(Settings().school_name, SC.SCHOOL_NAME_EN)
        for old in SC.SCHOOL_NAME_EN_BEFORE:
            self.assertEqual(Settings(school_name=old).school_name, SC.SCHOOL_NAME_EN)
        self.assertEqual(Settings(school_name="My own school").school_name, "My own school")


if __name__ == "__main__":
    unittest.main()
