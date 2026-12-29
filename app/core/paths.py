"""Where things live on this computer (not in the synced data folder)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "DLIS Teacher Assistant"
VERSION = "1.0.0"
DEV_EMAIL = "belal4278@gmail.com"   # where a teacher sends a problem report


def app_support_dir() -> Path:
    """Per-computer folder for tiny local preferences (data folder location, language)."""
    override = os.environ.get("DLIS_APP_HOME")
    if override:
        p = Path(override)
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        p = Path(base) / APP_NAME
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        p = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def bundle_root() -> Path:
    """Folder that contains `app/` and `resources/` (works inside a PyInstaller exe too)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def web_dir() -> Path:
    return bundle_root() / "app" / "web"


def resources_dir() -> Path:
    return bundle_root() / "resources"


def school_file(name: str) -> Path:
    """A file that belongs to one school (its student lists, its teachers' timetables). These are private: they are not in the public code.
    The school puts them in `resources/` before building the installer (the GitHub build writes them from the repository's secrets),
    or in the folder named by DLIS_SCHOOL_DATA (the tests use fake ones)."""
    over = os.environ.get("DLIS_SCHOOL_DATA")
    if over and (Path(over) / name).is_file():
        return Path(over) / name
    return resources_dir() / name


def default_data_folder() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.exists() else Path.home()) / APP_NAME


# ---- local preferences (language + where the data folder is) ----

def _prefs_path() -> Path:
    return app_support_dir() / "local_prefs.json"


def read_prefs() -> dict:
    try:
        with open(_prefs_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_prefs(**changes) -> dict:
    prefs = read_prefs()
    prefs.update({k: v for k, v in changes.items()})
    tmp = _prefs_path().with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(prefs, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _prefs_path())
    return prefs


def bell_schedule() -> dict:
    """The school's fixed period times, break duty and late duty (same for every teacher)."""
    import json
    return json.loads((resources_dir() / "bell_schedule.json").read_text(encoding="utf-8"))


_T0 = __import__("time").perf_counter()   # when this program's files started loading
_MARKS_DONE: set = set()


def startup_mark(name: str, once: bool = True) -> None:
    """Write how many seconds after the start something happened to startup.log (replaced on every start), so a slow start
    shows where the time went. Each name is written only once per run."""
    try:
        import time

        if once and name in _MARKS_DONE:
            return
        _MARKS_DONE.add(name)
        log = app_support_dir() / "startup.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        first = not _MARKS_DONE - {name}
        with log.open("w" if first else "a", encoding="utf-8") as f:
            f.write(f"{time.perf_counter() - _T0:6.2f} s  {name}\n")
    except Exception:
        pass  # a timing note is optional: never stop the start for it


def log_error(text: str) -> None:
    """Append to error.log (a windowed .exe has no console, so printing would itself fail)."""
    try:
        from datetime import datetime

        log = app_support_dir() / "error.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 200_000:
            log.write_text("", encoding="utf-8")
        with log.open("a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}\n")
    except Exception:
        pass  # the error log cannot report its own failure


_NOTED: set = set()


def note_problem(where: str, exc: BaseException) -> None:
    """For a failure that must not stop the work but must not vanish either: one line in error.log (what failed, where), once per place and kind in a run,
    so a worker that fails every few seconds writes one line, not thousands."""
    key = (where, type(exc).__name__)
    if key in _NOTED:
        return
    _NOTED.add(key)
    log_error(f"[{where}] {type(exc).__name__}: {str(exc)[:300]}")
