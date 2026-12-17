"""The week follow-up in a real browser: a teacher working alone edits his own columns; a connected teacher sees the administration's columns without an edit button;
the administration sees every teacher's ticks column by column and edits the columns for the whole school.
    python scripts/followup_check.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
S = {"mode": "alone", "saved": []}
COLS = [{"key": "attendance", "ar": "حضور", "en": "Attendance"}, {"key": "c1", "ar": "ورقة", "en": "Paper sheet"}]


def reply(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def handler(route):
    r = route.request
    u = r.url.replace(base, "").split("?")[0]
    if u == "/api/cloud" and r.method == "GET":
        role = {"alone": "", "connected": "teacher", "admin": "admin"}[S["mode"]]
        return reply(route, {"role": role, "it": False, "signed_in": bool(role), "state": "ok", "email": "x@x", "url": "https://x", "mode": "online" if role else "offline", "managed": S["mode"] == "connected"})
    if u == "/api/weekly" and r.method == "GET" and S["mode"] == "connected":
        d = route.fetch().json()
        rows = [{"grade_id": x["grade_id"], "name": x["name"], "states": {"attendance": "done", "c1": "wait"}, "auto": {}} for x in d["rows"]]
        return reply(route, {**d, "columns": COLS, "tasks": ["attendance", "c1"], "source": "school", "stale": False, "locked": True, "rows": rows, "done": len(rows), "total": 2 * len(rows)})
    if u == "/api/followup/columns" and r.method == "PUT":
        S["saved"].append(json.loads(r.post_data)["columns"])
        return reply(route, {"columns": S["saved"][-1]})
    if u == "/api/status/staff":
        return reply(route, {"week": 3, "trimester": 0, "columns": COLS, "rows": [{"teacher_name": "Sara Emad", "subject": "ICT", "trimester": 0, "week": 3, "done": 3, "total": 4, "progress_percent": 70,
                                                                                    "items": [{"name": "Grade 4", "states": {"attendance": "done", "c1": "no"}}], "updated_at": "2026-12-16"}]})
    route.continue_()


bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page()
    pg.route(base + "/api/**", handler)

    S["mode"] = "alone"                                          # his own columns: edit, add one, save
    pg.goto(base + "/#/tasks"); pg.reload()
    pg.wait_for_selector(".wc-panel table.wc", timeout=20000)
    n0 = pg.locator(".wc-panel table.wc thead th.wc-g").count()
    pg.get_by_role("button", name="Edit the columns").click()
    pg.wait_for_selector(".modal .col-row")
    pg.get_by_role("button", name="Add a column").click()
    pg.locator(".modal .col-row").last.locator("input").nth(1).fill("Parent call")
    pg.locator(".modal footer button.primary").click()
    pg.wait_for_selector(".modal", state="detached")
    n1 = pg.locator(".wc-panel table.wc thead th.wc-g").count()
    if (n0, n1) != (8, 9) or "Parent call" not in pg.locator(".wc-panel table.wc thead").inner_text():
        bad.append(f"his own column should be added (columns {n0} -> {n1})")
    call("PUT", "/api/weekly/columns", {"reset": True, "trimester": 0, "week": 1})

    S["mode"] = "connected"                                      # the school's columns: no editing
    pg.goto(base + "/#/tasks"); pg.reload()
    pg.wait_for_selector(".wc-panel table.wc", timeout=20000)
    head = pg.locator(".wc-panel table.wc thead").inner_text()
    if "Paper sheet" not in head or pg.locator(".wc-panel table.wc thead th.wc-g").count() != 2:
        bad.append("a connected teacher should see the administration's two columns: " + head)
    if pg.get_by_role("button", name="Edit the columns").count():
        bad.append("a connected teacher must not be offered column editing")
    if "administration" not in pg.locator(".wc-panel").inner_text():
        bad.append("the teacher should be told who sets the columns")

    S["mode"] = "admin"                                          # the administration: every teacher's ticks, and the columns
    pg.goto(base + "/#/followup"); pg.reload()
    pg.wait_for_selector(".tasks-table", timeout=20000)
    pg.locator("summary").first.click()
    pg.wait_for_selector("details table.wc")
    text = pg.locator("details table.wc").inner_text()
    marks = pg.locator("details .wc-cell").all_inner_texts()
    if "Paper sheet" not in text or marks != ["✓", "✗"]:
        bad.append(f"the teacher's grid should show the ticks per column ({marks}): {text}")
    pg.get_by_role("button", name="Edit the columns").click()
    pg.wait_for_selector(".modal .col-row")
    pg.locator(".modal .col-row").first.locator("input").nth(1).fill("Presence")
    pg.locator(".modal footer button.primary").click()
    pg.wait_for_selector(".modal", state="detached")
    if not S["saved"] or S["saved"][-1][0]["en"] != "Presence" or S["saved"][-1][0]["key"] != "attendance":
        bad.append(f"the administration's edit should reach the server with the same key: {S['saved']}")
    b.close()
print("followup ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
