"""What the app window does, apart from the window library itself: ring a reminder, live near the clock (the tray), hide / show / quit, remember full screen.

launcher.py used to hold all of this inside one 257-line function. Here every piece is a small class that is handed what it needs (the computer's own functions, a fake window),
so a test can run it without a screen, without pywebview and without Windows. launcher.py only wires the pieces to the real window.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, NamedTuple

from .core import paths


class Native(NamedTuple):
    """The computer-specific things the window needs. launcher.py fills it with the real ones (Windows calls, pystray); a test fills it with fakes."""
    play: Callable[[str], float]                   # plays one tone, returns the seconds to wait before the next
    purge_sound: Callable[[], None]                # stops a tone that is playing right now
    drag: Callable[[object], None]                 # moves the window while the mouse button is held
    keep_taskbar: Callable[[object], None]
    enable_minimize: Callable[[object], None]
    set_icon: Callable[[object], None]
    window_state: Callable[[object], int | None]   # 0 normal, 1 minimised, 2 maximised; None: cannot be known
    set_autostart: Callable[[bool], None]
    tray_available: Callable[[], bool]
    make_tray: Callable[[Callable, Callable], object]   # (show, quit) -> a running tray icon with .stop() and .notify(message, title)
    can_autostart: bool


class Ringer:
    """Rings a reminder with the computer's own sound (a minimised web page may not make sound). One ring at a time."""
    def __init__(self, play: Callable[[str], float], purge: Callable[[], None]):
        self._play, self._purge = play, purge
        self.flag: threading.Event | None = None

    def stop(self) -> None:
        if self.flag:
            self.flag.set()
        self._purge()                                      # the tone that is playing stops too

    def start(self, seconds: int, kind: str = "bell") -> None:
        self.stop()              # every ring has its own stop flag, so an old one can never keep going beside the new one
        ev = self.flag = threading.Event()

        def run():
            end = time.time() + (seconds if seconds > 0 else 3600)
            while not ev.is_set() and time.time() < end:
                ev.wait(self._play(kind))
        threading.Thread(target=run, daemon=True).start()

    def preview(self, kind: str = "bell") -> None:
        """The preview in Settings (and the test reminder): one tone."""
        self.stop()
        self.flag = threading.Event()
        threading.Thread(target=self._play, args=(kind,), daemon=True).start()


class Tray:
    """The icon near the clock, started only when it is needed and when this computer can show one."""
    def __init__(self, native: Native):
        self._native = native
        self.icon = None

    def start(self, show: Callable, quit_: Callable) -> None:
        if self.icon or not self._native.tray_available():
            return
        self.icon = self._native.make_tray(show, quit_)

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception as e:
                paths.note_problem("tray.stop", e)
            self.icon = None

    def notify(self, message: str, title: str) -> None:
        if self.icon:
            self.icon.notify(message, title)


class Shell:
    """The window's life: hidden or shown, full screen or not, quitting. `window` is set once the real window exists."""
    def __init__(self, svc, native: Native, ringer: Ringer):
        self.svc, self.native, self.ringer = svc, native, ringer
        self.tray = Tray(native)
        self.window = None
        self.quitting = False
        self.hidden = False
        self.was_max = bool(paths.read_prefs().get("window_max"))
        self._toggled: bool | None = None                  # what the maximise button last did (None: not pressed yet)

    # ---- full screen is remembered, so the window comes back the same way after being hidden or after a restart
    def remember_max(self) -> None:
        st = self.native.window_state(self.window)
        if st in (0, 2):
            self.was_max = st == 2
            try:
                paths.write_prefs(window_max=self.was_max)
            except OSError as e:
                paths.note_problem("window.save_size_on_close", e)

    def show(self, force_max: bool = False) -> None:
        w = self.window
        if not w:
            return
        try:
            w.show()
            st = self.native.window_state(w)
            minimized = True if st is None else st == 1    # only un-minimize: restore() on a maximized window would shrink it back to its small size
            if minimized or self.hidden:
                w.restore()
                if force_max or self.was_max:               # coming back from the tray or the taskbar: full screen, like it was
                    w.maximize()
            self.hidden = False
        except Exception as e:
            paths.note_problem("window.restore", e)

    def start_tray(self) -> None:
        self.tray.start(self.show, self.quit)

    def quit(self) -> None:
        self.remember_max()
        self.quitting = True
        self.tray.stop()
        try:
            self.window.destroy()
        except Exception as e:
            paths.note_problem("window.destroy", e)

    def close_clicked(self) -> None:
        """Our own close button: hide near the clock when there is a tray, otherwise quit."""
        if self.tray.icon and not self.quitting:
            self.remember_max()
            self.window.hide()
            self.hidden = True
        else:
            self.quit()

    def on_closing(self):
        """The system close button / Alt+F4: hide near the clock instead of quitting (False cancels the close)."""
        if self.tray.icon and not self.quitting:
            self.remember_max()
            self.window.hide()
            self.hidden = True
            return False
        self.remember_max()
        return None

    def on_shown(self) -> None:
        paths.startup_mark("window shown")
        self.native.keep_taskbar(self.window)
        self.native.enable_minimize(self.window)
        self.native.set_icon(self.window)
        if self.was_max and not self.hidden and self.native.window_state(self.window) == 0:
            try:
                self.window.maximize()
            except Exception as e:
                paths.note_problem("window.maximize", e)

    def toggle_maximize(self) -> None:
        self.native.keep_taskbar(self.window)
        now_max = self._toggled if self._toggled is not None else self.was_max
        (self.window.restore if now_max else self.window.maximize)()
        self._toggled = not now_max
        self.was_max = self._toggled
        try:
            paths.write_prefs(window_max=self.was_max)
        except OSError as e:
            paths.note_problem("window.save_size", e)

    # ---- a reminder is due, a message arrived
    def reminder_alert(self, text: str = "", sound: bool = True, seconds: int = 60, kind: str = "bell") -> None:
        """Bring the window up, ring, and show a balloon if it was hidden."""
        was_hidden = self.hidden
        if sound:
            self.ringer.start(int(seconds or 0), kind)
        self.show(force_max=True)
        if was_hidden and self.tray.icon:
            try:
                self.tray.notify(str(text)[:200], paths.APP_NAME)
            except Exception as e:
                paths.note_problem("window.notify", e)

    def notify(self, title: str, text: str) -> None:
        """A balloon from the notification area, also when the window is behind another or minimised. With no tray running yet, one is shown for a few seconds."""
        try:
            started = False
            if not self.tray.icon and self.svc.background_support["tray"]:
                self.start_tray(); started = True; time.sleep(1.5)
            if self.tray.icon:
                self.tray.notify(str(text)[:200], str(title)[:60] or paths.APP_NAME)
            if started and not self.svc.get_background().get("keep_running"):
                threading.Timer(10, lambda: None if self.svc.get_background().get("keep_running") else self.tray.stop()).start()
        except Exception as e:
            paths.note_problem("window.notify_tray", e)

    # ---- the "keep running in the background" setting
    def apply_background(self, cfg: dict) -> None:
        if cfg.get("keep_running"):
            self.start_tray()
        else:
            self.tray.stop()
            self.show()
        if self.svc.background_support["autostart"]:
            try:
                self.native.set_autostart(bool(cfg.get("autostart")))
            except Exception as e:
                paths.note_problem("window.autostart", e)

    def tick_if_hidden(self) -> None:
        """A hidden window may slow its timers down: nudge the reminder check."""
        if self.hidden:
            try:
                self.window.evaluate_js("window.__dlisTick && window.__dlisTick()")
            except Exception as e:
                paths.note_problem("window.tick", e)


class WindowControls:
    """What the PAGE may call (pywebview offers every public method of this object to the page). Only these; the rest of Shell stays out of reach."""
    def __init__(self, shell: Shell):
        self._shell = shell

    def minimize(self):
        self._shell.window.minimize()

    def toggle_maximize(self):
        self._shell.toggle_maximize()

    def start_drag(self):
        """Move the window while the mouse button is held (our own title bar; works on every Windows version)."""
        self._shell.native.drag(self._shell.window)

    def close(self):
        self._shell.close_clicked()

    def notify(self, title="", text=""):
        threading.Thread(target=self._shell.notify, args=(title, text), daemon=True).start()

    def reminder_stop(self):
        self._shell.ringer.stop()

    def play_sound(self, kind="bell"):
        self._shell.ringer.preview(kind)

    def reminder_alert(self, text="", sound=True, seconds=60, kind="bell"):
        self._shell.reminder_alert(text, sound, seconds, kind)


PAGE_CALLS = ("close", "minimize", "notify", "play_sound", "reminder_alert", "reminder_stop", "start_drag", "toggle_maximize")   # a test pins this: nothing else may reach the page
