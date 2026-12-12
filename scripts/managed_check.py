"""A teacher connected to a school sees the timetable and the term dates as the administration's (no save, no bell-shape, no edit button), and a free teacher still can.
    python scripts/managed_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
STATE = {"managed": True}


def handler(route):
    u = route.request.url.replace(base, "")
    if u.startswith("/api/cloud") and route.request.method == "GET":
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"role": "teacher", "it": False, "signed_in": True, "state": "ok", "email": "t@x", "url": "https://x", "mode": "online", "managed": STATE["managed"]}))
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)
    for managed in (True, False):
        STATE["managed"] = managed
        pg.goto(base + "/#/timetable"); pg.reload()
        pg.wait_for_selector("#main:not(.busy) .panel", timeout=20000)
        pg.wait_for_timeout(600)
        banner = pg.locator(".banner.info", has_text="administration").count()
        if bool(banner) != managed:
            bad.append(f"timetable banner wrong (managed={managed}, found={banner})")
        if managed and pg.locator("#main fieldset[disabled]").count() == 0:
            bad.append("the timetable editor should be locked")
        if not managed and pg.locator("#main fieldset[disabled]").count():
            bad.append("a free teacher's timetable editor must not be locked")
        pg.goto(base + "/#/calendar"); pg.reload()
        pg.wait_for_selector("#main:not(.busy) .tabs, #main:not(.busy) .panel", timeout=20000)
        pg.wait_for_timeout(600)
        edit_visible = pg.locator("#main button:visible", has_text="Edit").count()
        if managed and edit_visible:
            bad.append("the calendar edit button should be hidden when managed")
        pull_visible = pg.locator("#main button:visible", has_text="Get the school calendar").count()
        if bool(pull_visible) != managed:
            bad.append(f"the 'get the school calendar' button should show only when managed (managed={managed}, found={pull_visible})")
        if not managed and not edit_visible:
            bad.append("the calendar edit button should show for a free teacher")
    b.close()
print("managed ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
