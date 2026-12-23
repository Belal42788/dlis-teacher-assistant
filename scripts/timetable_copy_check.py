"""Timetable grid: «Copy to all days» copies one day's lessons to the other working days after asking."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from page_watch import open_app, watch
from playwright.sync_api import sync_playwright

call("PUT", "/api/settings", {"teacher_name": "T", "subject": "ICT", "setup_done": True})
call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
errors, bad = [], []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True, viewport={"width": 1400, "height": 900})
    watch(pg, errors, "tt-copy", ignore=("Failed to load resource",))
    open_app(pg, base, "/#/timetable")
    pg.wait_for_selector("table.grid .tt-copy")
    first = pg.locator("table.grid tbody tr").first
    sels = first.locator("select")
    room = pg.evaluate("document.querySelector('table.grid tbody tr select option:nth-child(2)').value")
    sels.nth(0).select_option(room); sels.nth(2).select_option(room)
    want = [sels.nth(k).input_value() for k in range(sels.count())]
    first.locator(".tt-copy").click()
    pg.get_by_role("button", name="Copy to all days").last.click()      # the confirmation
    pg.wait_for_timeout(300)
    rows = pg.locator("table.grid tbody tr")
    for i in range(rows.count()):
        got = [rows.nth(i).locator("select").nth(k).input_value() for k in range(len(want))]
        if got != want:
            bad.append(f"row {i}: {got}")
    b.close()
print("PROBLEMS:" if bad or errors else "timetable copy ok", bad or errors or "")
sys.exit(1 if bad or errors else 0)
