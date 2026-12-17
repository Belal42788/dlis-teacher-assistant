"""A teacher connected to a school gets classes and students from the school (one button with a preview), cannot type them, and a free teacher still can.
    python scripts/school_classes_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
STATE = {"managed": True, "posts": []}
ROOM = "g4-a"


def handler(route):
    u = route.request.url.replace(base, "")
    if u.startswith("/api/cloud") and route.request.method == "GET":
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"role": "teacher", "it": False, "signed_in": True, "state": "ok", "email": "t@x", "url": "https://x", "mode": "online", "managed": STATE["managed"]}))
    if u.split("?")[0] == "/api/settings" and route.request.method == "GET":
        r = route.fetch(); d = r.json(); d["identity_locked"] = STATE["managed"]
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(d))
    if u.startswith("/api/structure/from-school"):
        body = json.loads(route.request.post_data or "{}")
        STATE["posts"].append(body)
        if STATE.get("mismatch"):
            return route.fulfill(status=200, content_type="application/json", body=json.dumps({"name": "Sara Emad Ali", "matched": [], "lessons": 0, "applied": False, "classes": [], "mismatch": True, "near": ["Sara Emad"]}))
        out = {"name": "Demo", "matched": ["Demo"], "lessons": 4, "applied": bool(body.get("apply")),
               "classes": [{"id": ROOM, "new_class": False, "server": 5, "local": 3, "add": 2, "remove": 0, "empty": False},
                           {"id": "g4-b", "new_class": True, "server": 0, "local": 0, "add": 0, "remove": 0, "empty": True}]}
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(out))
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)
    for managed in (True, False):
        STATE["managed"] = managed
        pg.goto(base + "/#/classes"); pg.reload()
        pg.wait_for_selector("#main:not(.busy) .tree", timeout=20000)
        pg.wait_for_timeout(600)
        count = lambda sel, **k: pg.locator(f"#main {sel}", **k).count()
        pull = count("button:visible", has_text="Get my classes and students from the school")
        add_classes, imp, add_one, trash = count("button:visible", has_text="Add classes"), count("button:visible", has_text="Paste or import"), count("input[data-required]"), count("button.danger")
        if bool(pull) != managed:
            bad.append(f"the pull button should show only when connected (managed={managed}, found={pull})")
        if managed and (add_classes or imp or add_one):
            bad.append(f"a connected teacher must not see add/import/type controls (classes={add_classes}, import={imp}, typebox={add_one})")
        panels = pg.locator("#main details.panel.more").count()
        if managed and panels:
            bad.append(f"a connected teacher must not see the class options or grade settings ({panels})")
        if not managed and panels < 2:
            bad.append("a free teacher must still see the class options and grade settings")
        if managed and pg.locator("#main fieldset[disabled] .students").count() == 0:
            bad.append("the student list should be locked")
        if not managed and not (add_classes and imp and add_one):
            bad.append(f"a free teacher must still add classes and students (classes={add_classes}, import={imp}, typebox={add_one})")
        if managed:
            pg.locator("#main button:visible", has_text="Get my classes and students from the school").first.click()
            pg.wait_for_selector(".modal .sc-list li", timeout=8000)
            text = pg.locator(".modal .sc-list").inner_text()
            if "2 will be added" not in text or "stays as it is" not in text:
                bad.append("the preview should show adds and the class the school has no list for: " + text)
            if any(x.get("apply") for x in STATE["posts"]):
                bad.append("nothing may be applied before the teacher confirms")
            pg.locator(".modal button.primary").click()
            pg.wait_for_timeout(800)
            if not STATE["posts"] or not STATE["posts"][-1].get("apply"):
                bad.append("confirming should apply")
    for managed in (True, False):           # the name (and Ms/Mr) belongs to the school account of a connected teacher
        STATE["managed"] = managed
        pg.goto(base + "/#/settings"); pg.reload()
        pg.wait_for_selector("#main:not(.busy) .panel input[type=text]", timeout=20000)
        locked_name = pg.locator("#main .panel input[type=text]").first.is_disabled()
        titles = pg.get_by_text("Mr.", exact=True).count()
        if locked_name != managed:
            bad.append(f"the name box should be locked only when connected (managed={managed}, disabled={locked_name})")
        if managed and titles:
            bad.append("a connected teacher must not be offered Mr / Ms")
        if not managed and not titles:
            bad.append("a free teacher still picks Mr / Ms")
    STATE.update(managed=True, mismatch=True, posts=[])           # a name that is not written like the timetable: a clear message, no empty classes, nothing applied
    pg.goto(base + "/#/classes"); pg.reload()
    pg.wait_for_selector("#main:not(.busy) .tree", timeout=20000)
    pg.locator("#main button:visible", has_text="Get my classes and students from the school").first.click()
    pg.wait_for_selector(".modal", timeout=8000)
    text = pg.locator(".modal").inner_text()
    if "Sara Emad Ali" not in text or "Sara Emad" not in text.replace("Sara Emad Ali", ""):
        bad.append("the mismatch message should name the account name and the closest timetable name: " + text)
    if any(x.get("apply") for x in STATE["posts"]):
        bad.append("a mismatch must not apply anything")
    b.close()
print("school classes ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
