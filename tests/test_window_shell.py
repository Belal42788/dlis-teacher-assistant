"""The app window's behaviour (hide to the tray, show, quit, full screen, reminders ringing), run without a screen, pywebview or Windows: the pieces are handed fakes."""
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import helpers  # noqa: F401  (sets the import path and blocks the real internet)
from app import launcher
from app.core import paths
from app.window_shell import PAGE_CALLS, Native, Ringer, Shell, Tray, WindowControls


class Window:
    def __init__(self):
        self.calls = []
        self.events = SimpleNamespace(closing=Ev(), shown=Ev(), loaded=Ev())

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: self.calls.append(name)


class Ev:
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self


class Icon:
    def __init__(self):
        self.said, self.stopped = [], False

    def notify(self, message, title):
        self.said.append((message, title))

    def stop(self):
        self.stopped = True


def native(state=None, tray_ok=True, **over):
    """A computer with a tray (or not) and a window in the given state (0 normal, 1 minimised, 2 maximised)."""
    box = SimpleNamespace(state=state, icons=[], autostart=[], played=[], purged=0)
    n = Native(play=lambda k: box.played.append(k) or 0.01, purge_sound=lambda: setattr(box, "purged", box.purged + 1), drag=lambda w: None,
               keep_taskbar=lambda w: None, enable_minimize=lambda w: None, set_icon=lambda w: None, window_state=lambda w: box.state,
               set_autostart=box.autostart.append, tray_available=lambda: tray_ok, make_tray=lambda show, quit_: box.icons.append(Icon()) or box.icons[-1], can_autostart=True)
    return n._replace(**over), box


def shell(state=None, tray_ok=True, was_max=False, **over):
    n, box = native(state, tray_ok, **over)
    with mock.patch.object(paths, "read_prefs", return_value={"window_max": was_max}):
        sh = Shell(SimpleNamespace(background_support={"tray": tray_ok, "autostart": True}, get_background=lambda: {}), n, Ringer(n.play, n.purge_sound))
    sh.window = Window()
    return sh, box


class TestRinger(unittest.TestCase):
    def test_it_rings_until_stopped_and_stopping_also_stops_the_tone_playing(self):
        n, box = native()
        r = Ringer(n.play, n.purge_sound)
        r.start(60, "chime")
        time.sleep(0.15)
        r.stop()
        count = len(box.played)
        time.sleep(0.1)
        self.assertGreater(count, 1)
        self.assertEqual(len(box.played), count, "it kept ringing after stop")
        self.assertEqual(set(box.played), {"chime"})
        self.assertGreaterEqual(box.purged, 1)

    def test_a_new_ring_replaces_the_old_one(self):
        n, box = native()
        r = Ringer(n.play, n.purge_sound)
        r.start(60, "bell")
        first = r.flag
        r.start(60, "chime")
        self.assertTrue(first.is_set(), "the old ring must be told to stop")
        self.assertIsNot(r.flag, first)
        r.stop()

    def test_the_preview_plays_one_tone(self):
        n, box = native()
        Ringer(n.play, n.purge_sound).preview("soft")
        time.sleep(0.1)
        self.assertEqual(box.played, ["soft"])


class TestTray(unittest.TestCase):
    def test_it_starts_once_and_only_where_the_computer_can_show_one(self):
        n, box = native(tray_ok=False)
        t = Tray(n)
        t.start(None, None)
        self.assertIsNone(t.icon)
        n, box = native()
        t = Tray(n)
        t.start(None, None); t.start(None, None)
        self.assertEqual(len(box.icons), 1)
        t.notify("hello", "title")
        self.assertEqual(box.icons[0].said, [("hello", "title")])
        t.stop(); t.stop()
        self.assertTrue(box.icons[0].stopped)
        self.assertIsNone(t.icon)


class TestShowAndHide(unittest.TestCase):
    def test_a_visible_window_is_only_brought_forward(self):
        sh, _ = shell(state=0)
        sh.show()
        self.assertEqual(sh.window.calls, ["show"])

    def test_a_minimised_window_comes_back_and_full_screen_if_it_was(self):
        sh, _ = shell(state=1, was_max=True)
        sh.show()
        self.assertEqual(sh.window.calls, ["show", "restore", "maximize"])
        sh2, _ = shell(state=1, was_max=False)
        sh2.show()
        self.assertEqual(sh2.window.calls, ["show", "restore"])
        sh3, _ = shell(state=1, was_max=False)
        sh3.show(force_max=True)
        self.assertEqual(sh3.window.calls, ["show", "restore", "maximize"])

    def test_a_window_that_was_hidden_comes_back_and_is_no_longer_hidden(self):
        sh, _ = shell(state=0, was_max=True)
        sh.hidden = True
        sh.show()
        self.assertEqual(sh.window.calls, ["show", "restore", "maximize"])
        self.assertFalse(sh.hidden)

    def test_when_the_state_cannot_be_known_the_window_is_restored(self):
        sh, _ = shell(state=None)
        sh.show()
        self.assertIn("restore", sh.window.calls)

    def test_no_window_yet_does_nothing(self):
        sh, _ = shell()
        sh.window = None
        sh.show()


class TestClosing(unittest.TestCase):
    def test_with_a_tray_the_close_buttons_hide_the_window(self):
        for how in ("close_clicked", "on_closing"):
            sh, _ = shell(state=0)
            sh.start_tray()
            with mock.patch.object(paths, "write_prefs") as wp:
                out = getattr(sh, how)()
            self.assertEqual(sh.window.calls, ["hide"], how)
            self.assertTrue(sh.hidden)
            self.assertFalse(sh.quitting)
            wp.assert_called_once_with(window_max=False)
            if how == "on_closing":
                self.assertIs(out, False, "False cancels the real close")

    def test_without_a_tray_closing_quits(self):
        sh, box = shell(state=2, tray_ok=False)
        with mock.patch.object(paths, "write_prefs") as wp:
            sh.close_clicked()
        self.assertTrue(sh.quitting)
        self.assertEqual(sh.window.calls, ["destroy"])
        wp.assert_called_once_with(window_max=True)
        sh2, _ = shell(state=0, tray_ok=False)
        with mock.patch.object(paths, "write_prefs"):
            self.assertIsNone(sh2.on_closing(), "None lets the real close go on")

    def test_quitting_stops_the_tray_first(self):
        sh, box = shell(state=0)
        sh.start_tray()
        with mock.patch.object(paths, "write_prefs"):
            sh.quit()
        self.assertTrue(box.icons[0].stopped)
        self.assertEqual(sh.window.calls, ["destroy"])
        sh.window = None
        sh.quit()                       # no window: still does not raise

    def test_only_a_normal_or_maximised_window_is_remembered(self):
        sh, _ = shell(state=1)
        with mock.patch.object(paths, "write_prefs") as wp:
            sh.remember_max()
        wp.assert_not_called()
        sh, _ = shell(state=2)
        with mock.patch.object(paths, "write_prefs", side_effect=OSError):
            sh.remember_max()           # a full disk must not stop the window from closing
        self.assertTrue(sh.was_max)


class TestMaximiseButton(unittest.TestCase):
    def test_it_toggles_from_what_the_window_was(self):
        sh, _ = shell(was_max=False)
        with mock.patch.object(paths, "write_prefs") as wp:
            sh.toggle_maximize(); sh.toggle_maximize(); sh.toggle_maximize()
        self.assertEqual(sh.window.calls, ["maximize", "restore", "maximize"])
        self.assertTrue(sh.was_max)
        self.assertEqual([c.kwargs for c in wp.call_args_list], [{"window_max": True}, {"window_max": False}, {"window_max": True}])
        sh, _ = shell(was_max=True)
        with mock.patch.object(paths, "write_prefs"):
            sh.toggle_maximize()
        self.assertEqual(sh.window.calls, ["restore"])

    def test_after_the_window_is_shown_it_goes_full_screen_if_it_was(self):
        sh, _ = shell(state=0, was_max=True)
        sh.on_shown()
        self.assertEqual(sh.window.calls, ["maximize"])
        sh, _ = shell(state=0, was_max=True)
        sh.hidden = True
        sh.on_shown()
        self.assertEqual(sh.window.calls, [], "a window that starts hidden stays as it is")


class TestReminders(unittest.TestCase):
    def test_a_reminder_rings_and_brings_the_window_up_full_screen(self):
        sh, box = shell(state=1)
        sh.reminder_alert("Class 4A", True, 30, "chime")
        time.sleep(0.05)
        sh.ringer.stop()
        self.assertIn("chime", box.played)
        self.assertEqual(sh.window.calls, ["show", "restore", "maximize"])

    def test_a_balloon_only_when_the_window_was_hidden_in_the_tray(self):
        sh, box = shell(state=0)
        sh.start_tray(); sh.hidden = True
        sh.reminder_alert("Class 4A", False, 30)
        self.assertEqual(box.icons[0].said, [("Class 4A", paths.APP_NAME)])
        self.assertEqual(box.played, [], "sound off: no ring")
        sh.reminder_alert("Again", False, 30)
        self.assertEqual(len(box.icons[0].said), 1, "the window is up now: no second balloon")

    def test_a_new_message_balloon_uses_the_tray_it_finds(self):
        sh, box = shell(state=0)
        sh.start_tray()
        sh.notify("Mr Ali", "x" * 500)
        self.assertEqual(box.icons[0].said[0][0], "x" * 200)
        self.assertEqual(box.icons[0].said[0][1], "Mr Ali")

    def test_a_balloon_never_raises(self):
        sh, _ = shell(tray_ok=False)
        sh.svc.background_support = {}                  # broken settings: still no exception
        sh.notify("t", "x")

    def test_a_hidden_window_is_nudged_so_its_timers_keep_going(self):
        sh, _ = shell()
        sh.tick_if_hidden()
        self.assertEqual(sh.window.calls, [])
        sh.hidden = True
        sh.tick_if_hidden()
        self.assertEqual(sh.window.calls, ["evaluate_js"])


class TestBackgroundSetting(unittest.TestCase):
    def test_keep_running_starts_the_tray_and_off_stops_it_and_shows_the_window(self):
        sh, box = shell(state=0)
        sh.apply_background({"keep_running": True, "autostart": True})
        self.assertEqual(len(box.icons), 1)
        self.assertEqual(box.autostart, [True])
        sh.apply_background({"keep_running": False})
        self.assertTrue(box.icons[0].stopped)
        self.assertIn("show", sh.window.calls)
        self.assertEqual(box.autostart, [True, False])

    def test_autostart_is_left_alone_where_it_is_not_possible(self):
        sh, box = shell()
        sh.svc.background_support = {"tray": True, "autostart": False}
        sh.apply_background({"keep_running": True, "autostart": True})
        self.assertEqual(box.autostart, [])


class TestWhatThePageMayCall(unittest.TestCase):
    def test_exactly_the_window_buttons_are_offered_to_the_page(self):
        """pywebview offers every public method of the object it is given to the page: nothing else (quit, show, the tray...) may be among them."""
        sh, _ = shell()
        offered = sorted(n for n in dir(WindowControls(sh)) if not n.startswith("_") and callable(getattr(WindowControls(sh), n)))
        self.assertEqual(offered, sorted(PAGE_CALLS))

    def test_the_buttons_do_what_they_say(self):
        sh, box = shell(state=0)
        c = WindowControls(sh)
        c.minimize()
        c.reminder_stop()
        self.assertEqual(sh.window.calls, ["minimize"])
        self.assertEqual(box.purged, 1)
        c.play_sound("bell")
        time.sleep(0.05)
        self.assertEqual(box.played, ["bell"])
        done = threading.Event()
        sh.notify = lambda t, x: done.set()
        c.notify("a", "b")
        self.assertTrue(done.wait(1))


class FakeWebview:
    FOLDER_DIALOG = "folder"

    def __init__(self):
        self.made, self.started = [], 0

    def create_window(self, title, url, **kw):
        self.window = Window()
        self.made.append(kw)
        return self.window

    def start(self):
        self.started += 1


class TestLauncherWiring(unittest.TestCase):
    """launcher._run_app_window only connects the pieces to the real window."""
    def run_it(self, prefs, background=False, first_copy=True):
        n, box = native(state=0)
        view = FakeWebview()
        svc = SimpleNamespace(sound_path=lambda k: None, background_support=None, get_background=lambda: {})
        server = SimpleNamespace(service=svc, url="http://127.0.0.1:1/", shutdown=mock.Mock())
        args = SimpleNamespace(custom_titlebar=False, native_titlebar=False, background=background)
        with mock.patch.dict(sys.modules, {"webview": view}), mock.patch.object(paths, "read_prefs", return_value=prefs), \
                mock.patch.object(launcher, "_native", lambda ar: n), mock.patch.object(launcher, "_single_instance", lambda show, quit_: first_copy), \
                mock.patch.object(launcher.threading, "Thread") as th:
            th.side_effect = lambda target=None, **k: SimpleNamespace(start=lambda: target() if target.__name__ == "start_tray" else None)      # the tray starts at once; the endless nudge loop never runs
            rc = launcher._run_app_window(server, args)
        return rc, view, svc, server, box

    def test_a_second_copy_hands_over_and_closes(self):
        rc, view, svc, server, _ = self.run_it({}, first_copy=False)
        self.assertEqual(rc, 0)
        self.assertEqual(view.made, [])
        server.shutdown.assert_called_once()

    def test_the_window_is_made_with_only_the_window_buttons_and_the_hooks_are_set(self):
        rc, view, svc, server, box = self.run_it({})
        self.assertEqual(rc, 0)
        self.assertEqual(view.started, 1)
        self.assertIsInstance(view.made[0]["js_api"], WindowControls)
        self.assertFalse(view.made[0]["hidden"])
        for name in ("quit_hook", "apply_background", "native_folder_dialog"):
            self.assertTrue(callable(getattr(svc, name)), name)
        self.assertEqual(svc.background_support, {"tray": True, "autostart": True})
        self.assertEqual(len(view.window.events.closing.fns), 1)
        self.assertEqual(len(view.window.events.shown.fns), 1)
        server.shutdown.assert_called_once()

    def test_a_start_with_windows_goes_to_the_tray_hidden(self):
        rc, view, svc, server, box = self.run_it({"background": {"keep_running": True}}, background=True)
        self.assertTrue(view.made[0]["hidden"])
        self.assertEqual(len(box.icons), 1)
        self.assertTrue(box.icons[0].stopped, "the tray is taken away when the program ends")

    def test_a_normal_start_without_the_setting_has_no_tray(self):
        rc, view, svc, server, box = self.run_it({"background": {"keep_running": False}}, background=True)
        self.assertFalse(view.made[0]["hidden"])
        self.assertEqual(box.icons, [])


if __name__ == "__main__":
    unittest.main()
