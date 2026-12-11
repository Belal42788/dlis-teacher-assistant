"""Writes portal/calendar.json, the school calendar the parents' portal shows (terms, holidays, events for the child's grade).
It is made from resources/school_calendar.json, the same file the teacher app uses, so there is one calendar, not two (the builder lives in app/core/portal_calendar.py).
Staff-only days are left out. `--check` only says whether portal/calendar.json is up to date (a test runs it).
Run it again whenever resources/school_calendar.json changes (e.g. the new school year)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.core.portal_calendar import GRADES, build, grades_of  # noqa: F401  (build and grades_of are also used by the tests)

SRC, OUT = ROOT / "resources/school_calendar.json", ROOT / "portal/calendar.json"


def text() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text(encoding="utf-8") == text()
        print("portal/calendar.json is up to date" if ok else "portal/calendar.json is out of date: run python3 scripts/make_portal_calendar.py")
        sys.exit(0 if ok else 1)
    OUT.write_text(text(), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
