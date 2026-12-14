"""A connected teacher sees «the administration changed ...» under the top bar, «later» hides it, «update now» takes it and the notice goes;
an information-only notice (the student lists) has only «OK»; a teacher who is not connected sees nothing.
    python scripts/school_notice_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
S = {"connected": True, "kinds": ["timetable", "calendar"], "changes": 5, "upto": 7, "applied": 0, "seen": 0}


def handler(route):
    u = route.request.url.replace(base, "")
    m = route.request.method
    if u.startswith("/api/cloud") and m == "GET":
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"role": "teacher", "it": False, "signed_in": S["connected"], "state": "ok", "email": "t@x", "url": "https://x", "mode": "online", "managed": S["connected"]}))
    if u.startswith("/api/school-changes/apply"):
        S["applied"] += 1; S["kinds"] = []
        return route.fulfill(status=200, content_type="application/json", body=json.dumps({"timetable": {"applied": True, "lessons": 4}, "calendar": None}))
    if u.startswith("/api/school-changes/seen"):
        S["seen"] += 1; S["kinds"] = []
        return route.fulfill(status=200, content_type="application/json", body='{"ok": true}')
    if u.startswith("/api/school-changes"):
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"active": S["connected"], "kinds": S["kinds"] if S["connected"] else [], "changes": S["changes"], "upto": S["upto"]}))
    route.continue_()


bad = []
notice = "#school-notice .banner"
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)

    pg.goto(base + "/#/today"); pg.reload()
    pg.wait_for_selector(notice, timeout=20000)
    text = pg.inner_text(notice)
    if "timetable" not in text or "calendar" not in text or "5 changes" not in text:
        bad.append(f"the notice should name what changed and how many: {text!r}")
    if pg.locator(notice + " button", has_text="Update now").count() != 1:
        bad.append("«Update now» is missing")
    pg.screenshot(path="/tmp/notice.png")
    pg.locator(notice + " button", has_text="Later").click()
    pg.wait_for_timeout(300)
    if pg.locator(notice).count():
        bad.append("«Later» should hide the notice")
    pg.evaluate("window.dispatchEvent(new Event('focus'))"); pg.wait_for_timeout(600)
    if pg.locator(notice).count():
        bad.append("after «Later» the same changes must not come back on the next look")

    S["upto"] = 9; pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_selector(notice, timeout=5000)                         # something NEWER does show it again
    pg.locator(notice + " button", has_text="Update now").click()
    pg.wait_for_selector(notice, state="detached", timeout=8000)
    if S["applied"] != 1:
        bad.append(f"«Update now» should call the server once, called {S['applied']}")

    pg.wait_for_timeout(1500)                                            # the page redraws itself after an update
    S["kinds"] = ["students"]; S["upto"] = 11; pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_selector(notice, timeout=5000)
    if pg.locator(notice + " button", has_text="Update now").count() or pg.locator(notice + " button", has_text="OK").count() != 1:
        bad.append("an information notice has only «OK»")
    pg.locator(notice + " button", has_text="OK").click()
    pg.wait_for_selector(notice, state="detached", timeout=8000)
    if S["seen"] != 1:
        bad.append("«OK» should tell the server it was seen")

    S["connected"] = False; S["kinds"] = ["timetable"]; S["upto"] = 20
    pg.goto(base + "/#/today"); pg.reload(); pg.wait_for_timeout(1500)
    if pg.locator(notice).count():
        bad.append("a teacher who is not connected must see no notice")
    b.close()
print("school notice ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
