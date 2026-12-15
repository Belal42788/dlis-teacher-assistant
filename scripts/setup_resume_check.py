"""A setup that was cut off asks the school question again (M1); Enter signs in and the teacher SEES it working while a slow server thinks (M3, R6);
a connected teacher with no calendar is told what to do (R2).
    python scripts/setup_resume_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

boot = call("GET", "/api/bootstrap")
S = {"mode": "", "setup_done": False, "logins": 0, "held": None, "managed": False}


def handler(route):
    u = route.request.url.replace(base, "")
    json_ok = lambda body, status=200: route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
    if u.startswith("/api/bootstrap"):
        return json_ok({**boot, "language": "en", "data_folder": boot.get("data_folder") or "/tmp/x", "setup_done": S["setup_done"]})
    if u.startswith("/api/overview") and S["managed"]:
        return json_ok({"trimesters": [], "position": {"state": "none"}})
    if u.startswith("/api/school-calendar/pull"):
        S["pulled"] = S.get("pulled", 0) + 1
        return json_ok({})
    if u.startswith("/api/cloud/login"):
        S["logins"] += 1
        S["held"] = route                       # the server "thinks": the answer is given later by the test
        return None
    if u.startswith("/api/cloud"):
        return json_ok({"configured": True, "school": "DLIS", "email": "", "signed_in": False, "mode": S["mode"], "role": "", "managed": S["managed"], "url": "", "key_set": True, "state": ""})
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1100, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)

    pg.goto(base + "/"); pg.wait_for_selector(".wiz", timeout=20000)
    if "work with the school" not in pg.inner_text(".wiz-card").lower() and "school server" not in pg.inner_text(".wiz-card").lower():
        bad.append("an interrupted setup with no answer to the school question must resume at that question: " + pg.inner_text(".wiz-card")[:120])
    first = pg.inner_text(".wiz-card")

    # open the sign-in form and press Enter in the password box: the request must go out, and the button must show it is working meanwhile
    pg.locator(".wiz-card button.big", has_text="Sign").first.click() if pg.locator(".wiz-card button.big", has_text="Sign").count() else pg.locator(".wiz-card button.primary.big").first.click()
    inputs = pg.locator(".wiz-card input[type=email]")
    inputs.fill("t@x.com"); pg.locator(".wiz-card input[type=password]").fill("secret1")
    pg.locator(".wiz-card input[type=password]").press("Enter")
    pg.wait_for_timeout(700)
    status = pg.locator(".wiz-card [role=status]").inner_text()
    btn = pg.locator(".wiz-card form, .wiz-card .panel").locator("button.primary").inner_text()
    if "Connecting" not in status and "Connecting" not in btn:
        bad.append(f"the teacher must see that the sign-in is working (status {status!r}, button {btn!r})")
    S["held"].fulfill(status=502, content_type="application/json", body=json.dumps({"error": "cloud_offline", "message": "x", "details": {"timeout": 12}}))
    pg.wait_for_timeout(800)
    if S["logins"] != 1:
        bad.append(f"Enter must send the sign-in once, it sent {S['logins']}")
    if "did not answer within 12 seconds" not in pg.inner_text("#toasts"):
        bad.append("a server that does not answer must be told as such: " + pg.inner_text("#toasts"))
    again = pg.locator(".wiz-card .panel button.primary")
    if again.count() != 1 or again.is_disabled() or again.inner_text() != "Sign in":
        bad.append("after a failure the button must be usable again")

    # the question was answered before: setup resumes at «about you»
    S["mode"] = "online"
    pg.goto(base + "/"); pg.reload(); pg.wait_for_selector(".wiz", timeout=20000)
    if "How should we call you" not in pg.inner_text(".wiz-card") and "Your name" not in pg.inner_text(".wiz-card"):
        bad.append("when the school question was answered, setup resumes at «about you»: " + pg.inner_text(".wiz-card")[:100])
    if pg.inner_text(".wiz-card") == first:
        bad.append("the two resumes must differ")
    # a teacher connected to a school who has no calendar: told what happened and offered the way out, not a link to a page he cannot edit
    S["setup_done"] = True; S["managed"] = True; S["mode"] = "online"
    pg.goto(base + "/#/grades"); pg.reload(); pg.wait_for_selector(".banner.warn", timeout=20000)
    text = pg.inner_text(".banner.warn")
    if "has not reached you yet" not in text:
        bad.append("a connected teacher without a calendar must be told it comes from the administration: " + text[:120])
    pg.locator(".banner.warn button", has_text="Get the school calendar").click()
    pg.wait_for_timeout(800)
    if S.get("pulled") != 1:
        bad.append("the button must pull the calendar from the school")
    b.close()
print("setup resume ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
