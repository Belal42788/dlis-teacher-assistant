"""The administration panel in a real browser, with a fake school server: the four tabs draw, a role change reaches the server in the right shape,
IT cannot be offered the administrator role, and a teacher account is told it is for the administration only.
    python scripts/admin_panel_check.py          (SHOTS=dir to keep screenshots)"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
STATE = {"role": "admin", "it": False}
POSTED = []
PEOPLE = [{"id": "a1", "name": "Mona Admin", "email": "mona@dlis.school", "role": "admin", "roles": ["admin"]},
          {"id": "t1", "name": "Sara Emad", "email": "sara@dlis.school", "role": "teacher", "roles": ["teacher", "parent"]}]


def reply(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def handler(route):
    r = route.request
    u = r.url.replace(base, "")
    if u.startswith("/api/cloud"):
        return reply(route, {"role": STATE["role"], "it": STATE["it"], "signed_in": True, "state": "ok", "email": "a@x", "url": "https://x", "mode": "online"})
    if u.startswith("/api/admin/people") and r.method == "GET":
        return reply(route, {"people": PEOPLE, "searched": "?q=" in u})
    if r.method == "POST" and u.startswith("/api/admin/"):
        POSTED.append((u, json.loads(r.post_data or "{}")))
        return reply(route, {"id": "x", "changed": ["role"]})
    if u.startswith("/api/admin/classes"):
        return reply(route, {"classes": [{"id": "g4-a", "name": "", "name_en": "Grade 4 A", "grade_id": "g4", "archived": False, "students": 21}]})
    if u.startswith("/api/admin/subjects"):
        return reply(route, {"subjects": [{"id": "s1", "name": "ICT", "name_ar": "", "name_en": "", "department": "ICT", "archived": False}]})
    if u.startswith("/api/admin/audit"):
        return reply(route, {"rows": [{"id": 5, "at": "2026-12-12T10:15:00Z", "actor_name": "Mona Admin", "actor_role": "admin", "action": "update", "target": "classes", "key": "g4-a", "detail": {"name_en": ["", "Grade 4 A"]}}]})
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)
    pg.goto(base + "/#/today")
    pg.wait_for_selector("#main:not(.busy) .panel, #main:not(.busy) .tl, #main:not(.busy) .page", timeout=20000)
    pg.wait_for_timeout(800)
    if not pg.locator(".nav a[data-page='admin']:not([hidden])").count():
        bad.append("the administration's menu should show the panel")
    pg.evaluate("location.hash='#/admin'")
    pg.wait_for_selector("text=mona@dlis.school", timeout=10000)
    if os.environ.get("SHOTS"):
        pg.screenshot(path=os.path.join(os.environ["SHOTS"], "admin-people.png"))
    # a role change: Sara becomes IT and stops acting as a parent; the role she had is not kept unless ticked (nobody gets more than was asked)
    row = pg.locator("tr", has_text="sara@dlis.school")
    row.locator("select").select_option("it")
    row.get_by_label("Parent").uncheck()
    row.get_by_role("button", name="Save").click()
    pg.wait_for_timeout(600)
    if POSTED != [("/api/admin/people", {"id": "t1", "name": "Sara Emad", "role": "it", "roles": []})]:
        bad.append(f"the role change reached the server wrongly: {POSTED}")
    # the other tabs
    for tab, expect in (("Classes", "g4-a"), ("Subjects", "ICT"), ("Change log", "classes · g4-a")):
        pg.get_by_role("tab", name=tab, exact=True).click()
        pg.locator(".paper:visible").get_by_text(expect, exact=True).first.wait_for(timeout=5000)
        if os.environ.get("SHOTS"):
            pg.screenshot(path=os.path.join(os.environ["SHOTS"], f"admin-{tab.split()[0].lower()}.png"))
    pg.get_by_role("tab", name="Classes", exact=True).click()
    pg.locator("tr", has_text="g4-a").get_by_role("button", name="Save").click()
    pg.wait_for_timeout(500)
    if not any(u == "/api/admin/classes" and d.get("id") == "g4-a" and d.get("name_en") == "Grade 4 A" and d.get("archived") is False for u, d in POSTED):
        bad.append(f"saving a class reached the server wrongly: {POSTED}")
    # IT is the administration but cannot hand out the administrator role
    STATE["it"] = True
    pg.reload(); pg.wait_for_selector("#main:not(.busy) .page", timeout=20000)
    pg.evaluate("location.hash='#/admin'"); pg.wait_for_selector("text=sara@dlis.school", timeout=10000)
    if pg.locator("tr", has_text="sara@dlis.school").locator("select option", has_text="Administration").count():
        bad.append("IT must not be offered the administrator role for someone else")
    if not pg.locator("tr", has_text="mona@dlis.school").locator("select option", has_text="Administration").count():
        bad.append("an administrator's own row keeps showing its role")
    pg.wait_for_timeout(800)
    if pg.locator(".nav a[data-page='messages']:not([hidden])").count():
        bad.append("IT must not see the Messages menu")
    # a teacher is told it is for the administration only
    STATE.update(role="teacher", it=False)
    pg.reload(); pg.wait_for_selector("#main:not(.busy) .page, #main:not(.busy) .panel", timeout=20000)
    pg.evaluate("location.hash='#/admin'"); pg.wait_for_timeout(1200)
    if pg.locator("tr", has_text="sara@dlis.school").count():
        bad.append("a teacher must not see the people list")
    b.close()
print("admin panel ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
