"""The administration panel in a real browser, with a fake school server: the four tabs draw, a role change reaches the server in the right shape,
IT cannot be offered the administrator role, and a teacher account is told it is for the administration only.
    python scripts/admin_panel_check.py          (SHOTS=dir to keep screenshots)"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from page_watch import SLOW      # explicit waits are longer on a slow runner; the checks are not
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
STATE = {"role": "admin", "it": False}
POSTED = []
MARKS = {"parts": [{"key": "quiz", "en": "Quiz", "ar": "اختبار", "max": 10}, {"key": "homework", "en": "Homework", "ar": "واجب", "max": 5}], "term_max": 40, "final_max": 60, "subject_max": {}}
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
    if u.startswith("/api/admin/grade-settings") and r.method == "GET":
        return reply(route, {"rows": [], "grades": [{"id": "g4", "name": "Grade 4", "name_en": "Grade 4"}], "bands": ["UPPER_PRIMARY"]})
    if u.startswith("/api/admin/grade-setup") and r.method == "GET":
        return reply(route, {"setup": MARKS, "custom": False, "code": MARKS, "max_parts": 10})
    if u.startswith("/api/admin/unseen"):
        return reply(route, {"n": 2})
    if r.method == "POST" and u.startswith("/api/admin/people/reset-password"):
        POSTED.append((u, json.loads(r.post_data or "{}")))
        return reply(route, {"id": "t1", "password": "abcdef012345"})
    if r.method == "POST" and u.startswith("/api/admin/"):
        POSTED.append((u, json.loads(r.post_data or "{}")))
        return reply(route, {"id": "x", "changed": ["role"]})
    if u.startswith("/api/admin/classes"):
        return reply(route, {"classes": [{"id": "g4-a", "name": "", "name_en": "Grade 4 A", "grade_id": "g4", "archived": False, "students": 21, "twice": 3},
                                      {"id": "g4-b", "name": "", "name_en": "", "grade_id": "g4", "archived": False, "students": 19, "twice": 0}]})
    if u.startswith("/api/admin/subjects"):
        return reply(route, {"subjects": [{"id": "s1", "name": "ICT", "name_ar": "", "name_en": "", "department": "ICT", "archived": False}]})
    if u.startswith("/api/admin/audit"):
        return reply(route, {"rows": [{"id": 5, "at": "2026-12-12T10:15:00Z", "actor_name": "Mona Admin", "actor_role": "admin", "action": "update", "target": "classes", "key": "g4-a", "label": "g4-a", "detail": {"name_en": ["", "Grade 4 A"]}},
                                    {"id": 6, "at": "2026-12-12T10:20:00Z", "actor_name": "Ali IT", "actor_role": "it", "action": "reset_password", "target": "profiles", "key": "t1", "label": "Sara Emad", "detail": {}, "sensitive": True}]})
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
    pg.route(base + "/api/**", handler)
    pg.goto(base + "/#/today")
    pg.wait_for_selector("#main:not(.busy) .panel, #main:not(.busy) .tl, #main:not(.busy) .page", timeout=20000 * SLOW)
    pg.wait_for_timeout(800)
    if not pg.locator(".nav a[data-page='admin']:not([hidden])").count():
        bad.append("the administration's menu should show the panel")
    pg.evaluate("location.hash='#/admin'")
    pg.wait_for_selector("text=mona@dlis.school", timeout=10000 * SLOW)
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
    # a new password: asked, confirmed, shown once
    POSTED.clear()
    row = pg.locator("tr", has_text="sara@dlis.school")
    row.get_by_role("button", name="New password").click()
    pg.get_by_role("button", name="New password").last.click()                 # the confirmation box
    pg.get_by_text("abcdef012345").wait_for(timeout=5000 * SLOW)
    if POSTED != [("/api/admin/people/reset-password", {"id": "t1"})]:
        bad.append(f"the new password request reached the server wrongly: {POSTED}")
    pg.locator(".btn.primary", has_text="Close").click()
    # the administration has a tab of its own beside the others, holding the pages only it uses; the school tab keeps the pages everybody uses
    if not pg.locator(".tabs .tab[data-group='admin']").is_visible() or pg.locator(".tab[data-group='admin']").get_attribute("aria-selected") != "true":
        bad.append("the administration's tab should be visible and open on its page")
    shown = lambda: [x.strip().split("\n")[0] for x in pg.locator(".nav.sub a:not(.off):not([hidden])").all_inner_texts()]
    if shown() != ["Administration panel", "Class timetables", "Teachers' follow-up"]:
        bad.append(f"the administration tab lists the wrong pages: {shown()}")
    pg.locator(".tabs .tab[data-group='school']").click()
    if shown() != ["Classes", "Messages", "Announcements", "School map"]:
        bad.append(f"the school tab lists the wrong pages: {shown()}")
    pg.locator(".tabs .tab[data-group='admin']").click()
    # the number of steps by others not looked at yet: on the menu, and a bar above the log with the sensitive line marked
    if pg.locator(".tab[data-group='admin'] .nav-dot").inner_text().strip() != "2":
        bad.append("the administration menu should show the number of unseen sensitive steps")
    # the other tabs
    for tab, expect in (("Classes", "g4-a"), ("Subjects", "ICT"), ("Change log", "Mona Admin (Administration) changed class: g4-a")):
        pg.get_by_role("tab", name=tab, exact=True).click()
        pg.locator(".paper:visible").get_by_text(expect, exact=True).first.wait_for(timeout=5000 * SLOW)
        if os.environ.get("SHOTS"):
            pg.screenshot(path=os.path.join(os.environ["SHOTS"], f"admin-{tab.split()[0].lower()}.png"))
    pg.get_by_role("tab", name="Change log", exact=True).click()
    if not pg.locator(".banner", has_text="2 sensitive step").count() or not pg.locator("li.ap-sensitive", has_text="Ali IT (IT) gave a new password to: Sara Emad").count():
        bad.append("the log should say how many steps are unseen and mark the sensitive line, in words")
    if not pg.locator("li.ap-ev", has_text='English name: from «empty» to «Grade 4 A»').count():
        bad.append("a change should read as «field: from … to …»")
    pg.get_by_role("tab", name="Classes", exact=True).click()
    pg.locator("tr", has_text="g4-a").get_by_role("button", name="Save").click()
    pg.wait_for_timeout(500)
    if not any(u == "/api/admin/classes" and d.get("id") == "g4-a" and d.get("name_en") == "Grade 4 A" and d.get("archived") is False for u, d in POSTED):
        bad.append(f"saving a class reached the server wrongly: {POSTED}")
    # a class is opened ahead; one row saved does not wipe what is typed in the other rows; Save all sends every changed row; a doubled name is pointed out
    if not pg.locator("tr", has_text="g4-a").get_by_text("3 names twice").count():
        bad.append("a class with the same name twice should say so next to its students number")
    POSTED.clear()
    pg.get_by_role("button", name="Open the class").click(); pg.wait_for_timeout(500)
    if not any(u == "/api/admin/classes/add" and d == {"grade": "kg1", "letter": "a"} for u, d in POSTED):
        bad.append(f"opening a class reached the server wrongly: {POSTED}")
    POSTED.clear()
    rows = pg.locator(".ap-classes tbody tr")
    rows.nth(0).locator("input[type=text]").first.fill("الصف الرابع أ"); rows.nth(1).locator("input[type=text]").first.fill("الصف الرابع ب")
    rows.nth(0).get_by_role("button", name="Save").click(); pg.wait_for_timeout(500)
    if pg.locator(".ap-classes tbody tr").nth(1).locator("input[type=text]").first.input_value() != "الصف الرابع ب":
        bad.append("saving one class must not wipe what is typed in another row")
    if len([1 for u, d in POSTED if u == "/api/admin/classes"]) != 1:
        bad.append(f"one Save should send one class: {POSTED}")
    POSTED.clear()
    pg.get_by_role("button", name="Save all").click(); pg.wait_for_timeout(600)
    sent = [d["id"] for u, d in POSTED if u == "/api/admin/classes"]
    if sent != ["g4-b"]:
        bad.append(f"Save all should send only the rows that changed since: {sent}")
    if os.environ.get("SHOTS"):
        pg.screenshot(path=os.path.join(os.environ["SHOTS"], "admin-classes2.png"))
    POSTED.clear()
    # the school's marks: the parts, the term and final maximum; one change is saved in the shape the server expects
    pg.get_by_role("tab", name="Grade settings", exact=True).click()
    pg.get_by_text("Marks of the weekly sheet").wait_for(timeout=5000 * SLOW)
    if pg.locator(".marks-box table tbody tr").count() != 2:
        bad.append("the marks editor should list the school's parts")
    POSTED.clear()
    pg.locator(".marks-box table tbody tr").nth(1).locator("input[type=number]").fill("8")
    pg.get_by_role("button", name="Save", exact=True).last.click()
    pg.wait_for_timeout(600)
    got = [d for u, d in POSTED if u == "/api/admin/grade-setup"]
    if not got or [str(p["max"]) for p in got[0]["parts"]] != ["10", "8"] or got[0]["final_max"] != "60":
        bad.append(f"saving the marks reached the server wrongly: {POSTED}")
    # IT is the administration but cannot hand out the administrator role
    STATE["it"] = True
    pg.reload(); pg.wait_for_selector("#main:not(.busy) .page", timeout=20000 * SLOW)
    pg.evaluate("location.hash='#/admin'"); pg.wait_for_selector("text=sara@dlis.school", timeout=10000 * SLOW)
    if pg.locator("tr", has_text="sara@dlis.school").locator("select option", has_text="Administration").count():
        bad.append("IT must not be offered the administrator role for someone else")
    if not pg.locator("tr", has_text="mona@dlis.school").locator("select option", has_text="Administration").count():
        bad.append("an administrator's own row keeps showing its role")
    mona = pg.locator("tr", has_text="mona@dlis.school")
    if not mona.get_by_role("button", name="New password").is_disabled() or not mona.get_by_role("button", name="Save").is_disabled():
        bad.append("IT must not be able to reset or edit an administrator's row")
    if pg.locator("tr", has_text="sara@dlis.school").get_by_role("button", name="New password").is_disabled():
        bad.append("IT may reset a teacher's password")
    pg.wait_for_timeout(800)
    if pg.locator(".nav a[data-page='messages']:not([hidden])").count():
        bad.append("IT must not see the Messages menu")
    # a teacher is told it is for the administration only
    STATE.update(role="teacher", it=False)
    pg.reload(); pg.wait_for_selector("#main:not(.busy) .page, #main:not(.busy) .panel", timeout=20000 * SLOW)
    pg.evaluate("location.hash='#/admin'"); pg.wait_for_timeout(1200)
    if pg.locator("tr", has_text="sara@dlis.school").count():
        bad.append("a teacher must not see the people list")
    if pg.locator(".tabs .tab[data-group='admin']").is_visible():
        bad.append("a teacher must not see the administration tab")
    b.close()
print("admin panel ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
