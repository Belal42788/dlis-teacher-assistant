"""The computer's own safe for the AI key: which one is used, what it is asked, and that a failure never breaks the app (the real safe is tried in test_security)."""
import os
import subprocess
import sys
import unittest
from unittest import mock

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app.core import secret_store as S


def done(code=0, out=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr="")


class Env(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"DLIS_KEYCHAIN_SERVICE": "Test Service"})
        self.env.start(); os.environ.pop("DLIS_NO_KEYCHAIN", None)
        self.addCleanup(self.env.stop)


class TestBackend(Env):
    def test_turned_off(self):
        with mock.patch.dict(os.environ, {"DLIS_NO_KEYCHAIN": "1"}):
            self.assertEqual(S.backend(), "")
            self.assertFalse(S.save("k", "v")); self.assertIsNone(S.load("k")); S.delete("k")

    def test_each_system(self):
        for platform, want in (("win32", "windows"), ("darwin", "macos"), ("freebsd", "")):
            with mock.patch.object(sys, "platform", platform):
                self.assertEqual(S.backend(), want, platform)

    def test_linux_needs_secret_tool(self):
        with mock.patch.object(sys, "platform", "linux"):
            with mock.patch.object(S.subprocess, "run", return_value=done()):
                self.assertEqual(S.backend(), "linux")
            for boom in (FileNotFoundError(), subprocess.TimeoutExpired("secret-tool", 5)):
                with mock.patch.object(S.subprocess, "run", side_effect=boom):
                    self.assertEqual(S.backend(), "")

    def test_the_service_name(self):
        self.assertEqual(S._service(), "Test Service")
        os.environ.pop("DLIS_KEYCHAIN_SERVICE"); self.assertEqual(S._service(), "DLIS Teacher Assistant")


class TestTools(Env):
    def test_run_never_raises(self):
        with mock.patch.object(S.subprocess, "run", side_effect=OSError()):
            self.assertIsNone(S._run(["x"]))
        with mock.patch.object(S.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 15)):
            self.assertIsNone(S._run(["x"]))

    def test_macos(self):
        calls = []
        def run(cmd, **kw):
            calls.append(cmd); return done(0, "secret\n")
        with mock.patch.object(S.subprocess, "run", run):
            self.assertTrue(S._mac_set("k", "v")); self.assertEqual(S._mac_get("k"), "secret"); self.assertTrue(S._mac_delete("k"))
        self.assertEqual(calls[0][:3], ["security", "add-generic-password", "-U"]); self.assertIn("Test Service", calls[0]); self.assertIn("v", calls[0])
        with mock.patch.object(S.subprocess, "run", return_value=done(44)):
            self.assertFalse(S._mac_set("k", "v")); self.assertIsNone(S._mac_get("k")); self.assertFalse(S._mac_delete("k"))
        with mock.patch.object(S.subprocess, "run", side_effect=OSError()):
            self.assertFalse(S._mac_set("k", "v")); self.assertIsNone(S._mac_get("k")); self.assertFalse(S._mac_delete("k"))

    def test_linux_the_secret_goes_in_through_the_input_not_the_command_line(self):
        seen = {}
        def run(cmd, input=None, **kw):
            seen["cmd"], seen["input"] = cmd, input; return done(0, "found")
        with mock.patch.object(S.subprocess, "run", run):
            self.assertTrue(S._lin_set("k", "topsecret"))
        self.assertEqual(seen["input"], "topsecret"); self.assertNotIn("topsecret", seen["cmd"])
        with mock.patch.object(S.subprocess, "run", return_value=done(0, "found")):
            self.assertEqual(S._lin_get("k"), "found"); self.assertTrue(S._lin_delete("k"))
        with mock.patch.object(S.subprocess, "run", return_value=done(0, "")):
            self.assertIsNone(S._lin_get("k"))                                                   # an empty answer is "nothing there"
        with mock.patch.object(S.subprocess, "run", return_value=done(1, "x")):
            self.assertFalse(S._lin_set("k", "v")); self.assertIsNone(S._lin_get("k")); self.assertFalse(S._lin_delete("k"))


class Memory:
    """A pretend safe: the three operations of one system kept in a dict."""
    def __init__(self, set_ok=True):
        self.d, self.set_ok = {}, set_ok

    def ops(self):
        def set_(n, v):
            if self.set_ok: self.d[n] = v
            return self.set_ok
        return (set_, lambda n: self.d.get(n), lambda n: self.d.pop(n, None) is not None)


class TestDispatch(Env):
    def use(self, mem, backend="macos"):
        p = [mock.patch.object(S, "backend", lambda: backend), mock.patch.dict(S._OPS, {backend: mem.ops()})]
        for x in p: x.start(); self.addCleanup(x.stop)

    def test_save_load_delete(self):
        mem = Memory(); self.use(mem)
        self.assertTrue(S.save("k", "v")); self.assertEqual(S.load("k"), "v")
        S.delete("k"); self.assertIsNone(S.load("k"))

    def test_nothing_empty_is_saved_and_a_write_that_does_not_read_back_is_a_failure(self):
        mem = Memory(); self.use(mem)
        self.assertFalse(S.save("k", ""))
        self.use_failing = Memory(set_ok=False)
        with mock.patch.dict(S._OPS, {"macos": self.use_failing.ops()}):
            self.assertFalse(S.save("k", "v"))                                                   # the safe refused the write
        bad = Memory(); ops = list(bad.ops()); ops[1] = lambda n: "something else"
        with mock.patch.dict(S._OPS, {"macos": tuple(ops)}):
            self.assertFalse(S.save("k", "v"))

    def test_an_error_inside_the_safe_is_an_answer_not_a_crash(self):
        def boom(*a): raise RuntimeError("safe broke")
        with mock.patch.object(S, "backend", lambda: "macos"), mock.patch.dict(S._OPS, {"macos": (boom, boom, boom)}):
            self.assertFalse(S.save("k", "v")); self.assertIsNone(S.load("k"))
            with mock.patch.object(S.paths, "note_problem") as note:
                S.delete("k")
            note.assert_called_once()


class FakeAdvapi:
    """Credential Manager's three calls: what was written, a read that fills the answer, a delete."""
    def __init__(self):
        self.written, self.deleted = None, []
        self.CredWriteW = mock.Mock(side_effect=self._write); self.CredReadW = mock.Mock(return_value=False); self.CredDeleteW = mock.Mock(return_value=1); self.CredFree = mock.Mock()

    def _write(self, ref, flags):
        import ctypes
        c = ref._obj
        self.written = (c.TargetName, ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-8"), c.Persist, c.Type)
        return 1


class TestWindows(Env):
    def setUp(self):
        super().setUp()
        import ctypes
        self.adv = FakeAdvapi()
        p = mock.patch.object(ctypes, "WinDLL", create=True, return_value=self.adv); p.start(); self.addCleanup(p.stop)

    def test_write_keeps_the_text_as_utf8_under_the_service_name(self):
        self.assertTrue(S._win_set("ai/key", "abc-\u0634\u0643\u0631\u0627"))
        name, text, persist, kind = self.adv.written
        self.assertEqual((name, text, persist, kind), ("Test Service/ai/key", "abc-\u0634\u0643\u0631\u0627", 2, 1))

    def test_an_empty_or_too_long_value_is_refused_before_windows_is_asked(self):
        self.assertFalse(S._win_set("k", "")); self.assertFalse(S._win_set("k", "x" * 2501)); self.adv.CredWriteW.assert_not_called()
        self.assertTrue(S._win_set("k", "x" * 2500))

    def test_read_gives_back_the_text_and_frees_what_windows_handed_over(self):
        import ctypes
        _c, CRED, _adv = S._win()
        raw = "\u0645\u0641\u062a\u0627\u062d".encode("utf-8"); buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        cred = CRED(CredentialBlobSize=len(raw), CredentialBlob=buf)
        def read(name, kind, flags, ref):
            ref._obj.contents = cred; return 1
        self.adv.CredReadW.side_effect = read
        self.assertEqual(S._win_get("k"), "\u0645\u0641\u062a\u0627\u062d"); self.adv.CredFree.assert_called_once()

    def test_read_a_missing_entry_and_delete(self):
        self.assertIsNone(S._win_get("k"))
        self.assertTrue(S._win_delete("k")); self.adv.CredDeleteW.assert_called_once_with("Test Service/k", 1, 0)
        self.adv.CredDeleteW.return_value = 0; self.assertFalse(S._win_delete("k"))


if __name__ == "__main__":
    unittest.main()
