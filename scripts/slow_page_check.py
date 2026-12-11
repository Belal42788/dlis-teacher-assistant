"""A page that draws its frame and then waits for slow numbers must keep its frame (no grey blocks over it, no numbers drawn into nothing).
    python scripts/slow_page_check.py
Uses the administration's results page with the server's answers delayed 1.5 s, and the teacher's results page with no school year."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
rooms = [r["id"] for r in call("GET", "/api/structure")["rooms"]]
DELAY = 1.5
page_data = {"class_id": rooms[0], "trimester": 0, "students": 3, "subjects": [{"subject": "Math", "students": 3, "complete": 3}], "expected": ["Math"], "missing": [], "short": [],
             "released": False, "released_at": "", "scale": [{"min": 0, "ar": "مقبول", "en": "Fair"}]}


def reply(route, body, delay=0):
    time.sleep(delay)
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def handler(route):
    u = route.request.url.replace(base, "")
    if u.startswith("/api/cloud") and "check" not in u:
        return reply(route, {"role": "admin", "signed_in": True, "email": "a@x", "url": "https://x", "mode": "online"})
    if u.startswith("/api/results/admin/classes"):
        return reply(route, {"classes": rooms[:2]})
    if u.startswith("/api/results/admin?"):
        return reply(route, page_data, DELAY)
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)
    pg.goto(base + "/#/today")
    pg.wait_for_selector("#main:not(.busy) .panel, #main:not(.busy) .tl, #main:not(.busy) .page", timeout=20000)
    pg.evaluate("location.hash='#/resultsadmin'")
    pg.wait_for_timeout(int(DELAY * 1000) + 2000)
    text = pg.inner_text("#main")
    if "Math" not in text or pg.locator("#main .skeleton").count():
        bad.append("the administration's results page did not draw its numbers after a slow answer: " + text[-250:].replace("\n", " | "))
    # no trimester dates: the page says what is missing and links to the calendar
    cal = call("GET", "/api/calendar")
    for t in cal["trimesters"]:
        t["start"] = ""; t["end"] = ""
    call("PUT", "/api/calendar", cal)
    pg.reload()
    pg.wait_for_selector("#main:not(.busy) .panel, #main:not(.busy) .tl, #main:not(.busy) .page", timeout=20000)
    for route in ("resultsadmin", "results", "grades", "insights"):
        pg.evaluate("location.hash='#/today'"); pg.wait_for_timeout(300)
        pg.evaluate(f"location.hash='#/{route}'"); pg.wait_for_timeout(1500)
        text = pg.inner_text("#main")
        if "school year dates are not set" not in text or "Add your classes first" in text or not pg.locator("#main a[href='#/calendar']").count():
            bad.append(f"{route}: with no trimester dates the page should say the dates are missing and link to the calendar: " + text[-250:].replace("\n", " | "))
    b.close()
print("slow page ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
