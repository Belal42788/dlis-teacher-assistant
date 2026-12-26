"""A tick on the weekly sheet shows at once (the answer of the program may be slow) and goes back only when the program refuses it.
    python scripts/weekly_check.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
HELD, MODE = [], {"fail": False}
bad = []


def handler(route):
    if route.request.method == "PUT" and route.request.url.endswith("/api/weekly"):
        HELD.append(route)                                    # the program's answer is held back until the test lets it go
        return
    route.continue_()


def let_go():
    while HELD:
        r = HELD.pop()
        if MODE["fail"]:
            r.fulfill(status=400, content_type="application/json", body='{"error": {"code": "bad_value", "message": "Unknown task or state."}}')
        else:
            r.continue_()


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True, viewport={"width": 1280, "height": 900})
    pg.route(base + "/api/**", handler)
    pg.goto(base + "/#/tasks")
    pg.wait_for_selector("table.wc .wc-cell", timeout=20000)
    cell = pg.locator("table.wc .wc-cell").first
    before = cell.get_attribute("class")
    cell.click()
    pg.wait_for_timeout(300)
    after = cell.get_attribute("class")
    if after == before or not HELD:
        bad.append("the box should change at once, while the answer of the program is still on its way")
    let_go(); pg.wait_for_timeout(800)
    if cell.get_attribute("class") != after:
        bad.append("the answer of the program must not change a box that was accepted")
    tri, week = pg.locator(".wc-pick select").nth(0).input_value(), pg.locator(".wc-pick select").nth(1).input_value()      # the page opens on the current week
    got = call("GET", f"/api/weekly?tri={tri}&week={week}")
    if all(v == "wait" for v in got["rows"][0]["states"].values()):
        bad.append("the tick must reach the program")
    MODE["fail"] = True
    state = cell.get_attribute("class")
    cell.click(); pg.wait_for_timeout(300)
    if cell.get_attribute("class") == state:
        bad.append("a refused tick shows at once too")
    let_go(); pg.wait_for_timeout(800)
    if cell.get_attribute("class") != state:
        bad.append("a refused tick must go back")
    b.close()
print("weekly ok" if not bad else "\n".join(bad))
sys.exit(1 if bad else 0)
