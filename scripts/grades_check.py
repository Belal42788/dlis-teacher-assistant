"""Grades sheet and class list in a real browser: nothing marked is a dash (not 0), «full mark» says which parts it left alone,
and the «no students yet» banner goes away as soon as a student is added."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from page_watch import T0, open_app, watch
from playwright.sync_api import sync_playwright

call("PUT", "/api/settings", {"teacher_name": "T", "subject": "ICT", "setup_done": True})
call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
errors, bad = [], []


def check(ok, msg):
    if not ok:
        bad.append(msg)
        print("PROBLEM:", msg)


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True)
    watch(pg, errors, "grades", ignore=("Failed to load resource",))
    open_app(pg, base, "/#/grades")
    pg.wait_for_selector("table tbody tr input")
    totals = pg.locator("table tbody tr td b").all_inner_texts()
    check(totals and set(totals) == {"—"}, f"students nobody marked must show a dash, not 0: {totals[:4]}")
    pg.get_by_role("button", name="Full mark for everyone except the absent").click()
    pg.wait_for_selector(".toast", timeout=5000)
    check("Not filled" not in pg.locator(".toast").last.inner_text(), "the full-mark button fills every part now (the quiz too), so it leaves nothing alone")
    check(pg.locator("table tbody tr td b").first.inner_text() != "—", "after the full mark the total is a number")

    rid = call("GET", "/api/structure")["rooms"][0]["id"]
    call("PUT", f"/api/rooms/{rid}/students", {"names": []})
    open_app(pg, base, "/#/classes")
    pg.wait_for_selector(".split")
    banner = pg.locator(".banner.info:has-text('No students')")
    check(banner.count() and banner.first.is_visible(), "an empty class says it has no students")
    pg.locator("input[data-required]").fill("Sara")
    pg.locator("button[data-check]").click()
    pg.wait_for_timeout(400)
    check(not banner.first.is_visible(), "the «no students yet» banner must go once a student is added")
    b.close()
real = [e for e in errors if "Failed to load resource" not in e]
check(not real, f"browser errors: {real[:3]}")
if bad:
    sys.exit(1)
print(f"grades ok ({time.perf_counter() - T0:.0f}s)")
