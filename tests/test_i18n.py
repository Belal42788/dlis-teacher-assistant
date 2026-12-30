"""Arabic and English say the same things: every key exists in both languages, with the same {placeholders}, none empty, and every word used on screen exists.
Covers the teacher app (app/web/js/i18n_en.js, i18n_ar.js) and the family portal (portal/js/i18n.js). Needs Node (skipped where it is missing; CI has it)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and cuts the internet)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

# reads a dictionary written as  `const name = { ... }`  or  `export default { ... }`  out of a browser file and prints it as JSON
READ = r"""
import fs from "node:fs";
import vm from "node:vm";
const [file, name] = process.argv.slice(1);
const src = fs.readFileSync(file, "utf8");
const start = name === "default" ? src.indexOf("export default {") + "export default ".length : src.indexOf(`const ${name} = {`) + `const ${name} = `.length;
const end = src.indexOf(name === "default" ? "\n};" : "\n  };", start) + (name === "default" ? 3 : 5);
console.log(JSON.stringify(vm.runInNewContext("(" + src.slice(start, end).replace(/;\s*$/, "") + ")")));
"""

PLACEHOLDER = re.compile(r"\{(\w+)(?:\|[^|}]*\|[^}]*)?\}")


def words(file, name):
    r = subprocess.run([NODE, "--input-type=module", "-e", READ, str(file), name], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "Node is not installed")
class TestSameWordsInBothLanguages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = ROOT / "app" / "web" / "js"
        cls.app = {"en": words(js / "i18n_en.js", "default"), "ar": words(js / "i18n_ar.js", "default")}
        cls.portal = {"en": words(ROOT / "portal" / "js" / "i18n.js", "en"), "ar": words(ROOT / "portal" / "js" / "i18n.js", "ar")}

    def keys_match(self, d):
        self.assertEqual(sorted(set(d["en"]) - set(d["ar"])), [], "only in English")
        self.assertEqual(sorted(set(d["ar"]) - set(d["en"])), [], "only in Arabic")

    def same_placeholders(self, d):
        bad = {k: (sorted(set(PLACEHOLDER.findall(str(d["en"][k])))), sorted(set(PLACEHOLDER.findall(str(d["ar"][k]))))) for k in d["en"] if k in d["ar"]
               and set(PLACEHOLDER.findall(str(d["en"][k]))) != set(PLACEHOLDER.findall(str(d["ar"][k])))}
        self.assertEqual(bad, {}, "a {placeholder} is in one language and not in the other")

    def nothing_empty_by_mistake(self, d):
        self.assertEqual(sorted(k for l in ("en", "ar") for k, v in d[l].items() if isinstance(v, str) and not v.strip() and not d["en" if l == "ar" else "ar"].get(k, "x") == v), [],
                         "empty in one language only")

    def test_teacher_app_keys(self):
        self.assertGreater(len(self.app["en"]), 1500)
        self.keys_match(self.app)

    def test_teacher_app_placeholders(self):
        self.same_placeholders(self.app)

    def test_teacher_app_nothing_empty_by_mistake(self):
        self.nothing_empty_by_mistake(self.app)

    def test_portal_keys(self):
        self.assertGreater(len(self.portal["en"]), 100)
        self.keys_match(self.portal)

    def test_portal_placeholders(self):
        self.same_placeholders(self.portal)

    def test_every_word_used_on_screen_exists(self):
        r = subprocess.run(["sh", str(ROOT / "scripts" / "check_i18n.sh")], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-1000:])
        unused = r.stdout.split(" unused: ")[-1].split()
        # keys built at run time are used, not unused: t(`qt_${k}`), word("au_n_", k), t(cond ? "a" : "b")
        for key in ("qt_mcq", "au_n_classes", "bh_reopen", "hide_pw"):
            self.assertNotIn(key, unused)


if __name__ == "__main__":
    unittest.main()
