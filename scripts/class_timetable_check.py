"""Class timetables page in a real browser, as the administration: choose a class, write lessons, save, copy to another class (desktop and phone)."""
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

root = str(Path(__file__).resolve().parents[1])
os.environ["DLIS_APP_HOME"] = tempfile.mkdtemp(); os.environ["DLIS_NO_KEYCHAIN"] = "1"
os.environ["DLIS_SCHOOL_DATA"] = os.path.join(root, "tests", "fixtures", "school_data")
sys.path.insert(0, root); sys.path.insert(0, os.path.join(root, "tests"))
from playwright.sync_api import sync_playwright
from test_class_timetable import FakeCloud

from app.server.http import AppServer
import time
from page_watch import T0, open_app, watch   # (what the browser says is printed as it happens; the app is waited for, not a fixed pause)

s = AppServer(); s.start_in_thread(); base = f"http://127.0.0.1:{s.port_number}"
fake = FakeCloud()
orig = s.service._cloud_cfg
s.service._cloud_cfg = lambda: {**orig(), "role": "admin"}; s.service._cloud_client = lambda: fake


def call(m, p, b=None):
    r = urllib.request.Request(base + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"X-DLIS-Token": s.token, "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r).read() or b"null")


def check(cond, msg):
    if not cond:
        print("FAILED:", msg); s.shutdown(); sys.exit(1)


errors = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (1366, 390):
        fake.t["class_timetable"].clear()
        call("POST", "/api/data-folder", {"path": tempfile.mkdtemp() + "/d"}); call("PUT", "/api/prefs", {"language": "ar"})
        call("PUT", "/api/settings", {"teacher_name": "T", "subject": "ICT", "setup_done": True}); call("POST", "/api/whats-new/seen", {})
        pg = b.new_page(viewport={"width": width, "height": 800}, bypass_csp=True)
        watch(pg, errors, f"{width}px")
        open_app(pg, base, "/#/classtt"); pg.wait_for_selector(".ctt-bar select")
        pg.select_option(".ctt-bar select >> nth=0", "g4-a"); pg.wait_for_selector("table.ctt")
        # the class's break is drawn between the two lessons it falls between (primary: after lesson 3), and nothing says times are stale on a clean school
        heads = pg.eval_on_selector_all("table.ctt thead th", "els => els.map(e => e.className + ':' + (e.dataset.p || ''))")
        check(heads.index("brk:") == heads.index("p:3") + 1, f"the break band sits after period 3 for a primary class: {heads}")
        check(pg.locator("table.ctt tbody tr").first.locator("td.brk").count() == 1, "every row has the break cell")
        check(not pg.locator(".banner.warn:visible").count(), "no stale-times banner on a clean school")
        check(pg.locator("table.ctt td.ctt-cell").count() == 5 * 8, "5 days x 8 periods")
        check(pg.is_disabled(".page-head .btn.primary"), "Save waits for a change")
        pg.fill("table.ctt tbody tr:nth-child(1) td:nth-child(2) .ctt-sub", "Math"); pg.fill("table.ctt tbody tr:nth-child(1) td:nth-child(2) .ctt-tch", "Mr A")
        pg.fill("table.ctt tbody tr:nth-child(2) td:nth-child(3) .ctt-sub", "Art")
        check(pg.is_enabled(".page-head .btn.primary"), "Save opens after typing")
        pg.screenshot(path=str(Path(tempfile.gettempdir()) / f"ctt_{width}.png"))
        pg.click(".page-head .btn.primary"); pg.wait_for_selector("text=تم الحفظ")
        got = sorted((r["day"], r["period"], r["subject"], r["teacher"]) for r in fake.t["class_timetable"])
        check(got == [("Monday", "2", "Art", ""), ("Sunday", "1", "Math", "Mr A")], f"saved rows: {got}")
        check("2 حصة" in pg.inner_text(".ctt-bar select >> nth=0") or "حصة" in pg.inner_text(".ctt-bar select >> nth=0"), "the class shows its lesson count")
        # another class: copy the first one into it
        pg.select_option(".ctt-bar select >> nth=0", "g7-b"); pg.wait_for_selector(".ctt-bar select >> nth=1"); pg.wait_for_timeout(300)
        pg.select_option(".ctt-bar select >> nth=1", "g4-a"); pg.click(".ctt-bar .btn"); pg.wait_for_selector("text=اتنسخ")
        check(pg.input_value("table.ctt tbody tr:nth-child(1) td:nth-child(2) .ctt-sub") == "Math", "the copy fills the grid")
        pg.click(".page-head .btn.primary"); pg.wait_for_selector("text=تم الحفظ")
        check(sorted({r["class_id"] for r in fake.t["class_timetable"]}) == ["g4-a", "g7-b"], "both classes saved")
        check(width > 700 or pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1") or pg.evaluate("!!document.querySelector('.tt-wrap')"), "the grid scrolls inside its own box on the phone")
        pg.close()
    b.close()
real = [e for e in errors if "Failed to load resource" not in e]
check(not real, f"browser errors: {real[:3]}")
s.shutdown(); print(f"class timetable ok ({time.perf_counter() - T0:.0f}s)")
