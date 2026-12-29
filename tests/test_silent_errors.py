"""A failure may be ignored on purpose, never by accident.

Every `except ...: pass` in app/ must say WHY in a comment (on the except line, the pass line, or the line before pass); and a broad `except Exception: pass`
is not allowed at all (except the two writers of the log files themselves and one print fallback): it must name what it expects, or write the problem to error.log
with paths.note_problem(where, error)."""
import ast
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and cuts the internet)

ROOT = Path(__file__).resolve().parent.parent
BROAD = {"Exception", "BaseException"}
# (file, function) that may stay silent and broad: the log writers cannot log their own failure, and a console that is not there cannot be told
ALLOWED_BROAD = {("app/core/paths.py", "startup_mark"), ("app/core/paths.py", "log_error"), ("app/launcher.py", "_main")}


def silent_handlers():
    for p in sorted((ROOT / "app").rglob("*.py")):
        src = p.read_text(encoding="utf-8")
        lines = src.splitlines()
        tree = ast.parse(src)
        parents = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                parents[c] = n
        for n in ast.walk(tree):
            if isinstance(n, ast.ExceptHandler) and all(isinstance(b, ast.Pass) or (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant)) for b in n.body):
                fn = n
                while fn in parents and not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fn = parents[fn]
                kinds = [ast.unparse(t) for t in (n.type.elts if isinstance(n.type, ast.Tuple) else [n.type])] if n.type else ["bare"]
                near = lines[n.lineno - 1: n.end_lineno]
                if n.body[0].lineno - 2 >= n.lineno:                   # the line before `pass` (a comment of its own)
                    near.append(lines[n.body[0].lineno - 2])
                yield (p.relative_to(ROOT).as_posix(), getattr(fn, "name", ""), n.lineno, kinds, any("#" in x for x in near))


class TestSilentErrors(unittest.TestCase):
    def test_there_are_silent_handlers_to_check(self):
        self.assertGreater(len(list(silent_handlers())), 30)          # the scan itself works

    def test_every_silent_handler_says_why(self):
        missing = [f"{f}:{ln} ({fn})" for f, fn, ln, kinds, said in silent_handlers() if not said]
        self.assertEqual(missing, [], "a silent `except` needs a comment saying why nothing is done")

    def test_no_broad_silent_handler(self):
        broad = [f"{f}:{ln} ({fn})" for f, fn, ln, kinds, said in silent_handlers() if (set(kinds) & BROAD or "bare" in kinds) and (f, fn) not in ALLOWED_BROAD]
        self.assertEqual(broad, [], "name the errors you expect, or log with paths.note_problem(where, error)")

    def test_the_noted_problem_reaches_the_log_once(self):
        from unittest import mock

        from app.core import paths
        paths._NOTED.discard(("test.place", "ValueError"))
        with mock.patch.object(paths, "log_error") as log:
            paths.note_problem("test.place", ValueError("boom"))
            paths.note_problem("test.place", ValueError("boom again"))
            paths.note_problem("test.other", ValueError("x"))
        self.assertEqual(log.call_count, 2)
        self.assertIn("[test.place] ValueError: boom", log.call_args_list[0].args[0])


if __name__ == "__main__":
    unittest.main()
