"""Cover page in a real browser, as the administration: choose a day and an absent teacher, see the teachers who are free for each lesson, pick, save, take one away; and look at one teacher's week (desktop and phone)."""
import datetime
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

root = str(Path(__file__).resolve().parents[1])
os.environ["DLIS_APP_HOME"] = tempfile.mkdtemp(); os.environ["DLIS_NO_KEYCHAIN"] = "1"
os.environ["DLIS_SCHOOL_DATA"] = os.path.join(root, "tests", "fixtures", "school_data")
sys.path.insert(0, root); sys.path.insert(0, os.path.join(root, "tests"))
from playwright.sync_api import sync_playwright
from test_cover import FakeServer

from app.server.http import AppServer
from page_watch import T0, open_app, watch   # (what the browser says is printed as it happens; the app is waited for, not a fixed pause)

s = AppServer(); s.start_in_thread(); base = f"http://127.0.0.1:{s.port_number}"
fake = FakeServer()
orig = s.service._cloud_cfg
s.service._cloud_cfg = lambda: {**orig(), "role": "admin"}; s.service._cloud_client = lambda: fake
today = datetime.date.today()
wednesday = (today + datetime.timedelta(days=(2 - today.weekday()) % 7)).isoformat()    # the coming Wednesday (today counts)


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
        fake.t["substitutions"].clear()
        call("POST", "/api/data-folder", {"path": tempfile.mkdtemp() + "/d"}); call("PUT", "/api/prefs", {"language": "ar"})
        call("PUT", "/api/settings", {"teacher_name": "T", "subject": "ICT", "setup_done": True}); call("POST", "/api/whats-new/seen", {})
        pg = b.new_page(viewport={"width": width, "height": 800}, bypass_csp=True)
        watch(pg, errors, f"{width}px")
        open_app(pg, base, "/#/cover"); pg.wait_for_selector(".ctt-bar select")
        check(pg.is_disabled(".ctt-bar .btn.primary"), "Save waits for a change")
        pg.fill(".ctt-bar input[type=date]", wednesday); pg.select_option(".ctt-bar select", "Ali")
        pg.wait_for_selector("table.cv tbody tr >> nth=1")
        check(pg.locator("table.cv tbody tr").count() == 2, "Ali has two lessons that Wednesday")
        first, second = pg.locator("table.cv tbody tr").nth(0).locator("select"), pg.locator("table.cv tbody tr").nth(1).locator("select")
        names = lambda sel: sel.locator("option").all_text_contents()
        check(names(first)[1:] == ["Sara"] and names(second)[1:] == ["Mona"], f"only the free teachers are offered: {names(first)} {names(second)}")
        first.select_option(label="Sara"); second.select_option(label="Mona")
        check(pg.is_enabled(".ctt-bar .btn.primary"), "Save opens after a choice")
        pg.screenshot(path=str(Path(tempfile.gettempdir()) / f"cover_{width}.png"))
        pg.click(".ctt-bar .btn.primary"); pg.wait_for_selector("text=اتحفظ البديل")
        got = sorted((r["class_id"], r["period"], r["sub_name"]) for r in fake.t["substitutions"])
        check(got == [("g4-a", "1", "Sara"), ("g4-a", "2", "Mona")], f"saved rows: {got}")
        pg.reload(); pg.wait_for_selector(".ctt-bar select")
        pg.fill(".ctt-bar input[type=date]", wednesday); pg.select_option(".ctt-bar select", "Ali"); pg.wait_for_selector("table.cv tbody tr >> nth=1")
        check(pg.locator("table.cv tbody tr").nth(0).locator("select").evaluate("e => e.selectedOptions[0].textContent") == "Sara", "the saved choice comes back")
        pg.locator("table.cv tbody tr").nth(1).locator("select").select_option(label="— من غير بديل —"); pg.click(".ctt-bar .btn.primary"); pg.wait_for_selector("text=اتحفظ البديل")
        check([r["period"] for r in fake.t["substitutions"]] == ["1"], "an empty choice takes the cover away")
        pg.click(".bk-tabs .chip >> nth=1"); pg.select_option(".ctt-bar select", "Mona"); pg.wait_for_selector("table.cv .cv-l")
        check("Science" in pg.inner_text("table.cv"), "the teacher's week shows her lessons")
        check(width > 700 or pg.evaluate("document.documentElement.scrollWidth <= innerWidth + 1") or pg.evaluate("!!document.querySelector('.tt-wrap')"), "the table scrolls inside its box on a phone")
        pg.close()
    # the substitute's side: the cover is a lesson on Today, for a class he does not teach, without the buttons that only make sense for his own classes
    s.service._covers_on = lambda iso: [{"day": iso, "class_id": "g4-a", "period": "1", "subject": "Math", "absent_name": "Mr Ali", "label_en": "Grade 4 A", "label_ar": "الصف الرابع A"}] if iso == "2026-10-28" else []
    s.service.put_calendar(s.service.school_calendar()); s.service.build_structure({"g5": ["A"]})
    s.service.put_timetable({"grid": {d: {"2": "g5-a"} for d in ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday")}})
    pg = b.new_page(viewport={"width": 1100, "height": 800}, bypass_csp=True); watch(pg, errors, "today")
    pg.clock.install(time=datetime.datetime(2026, 10, 28, 7, 0, 0))              # a Wednesday of the school year, whatever day it really is
    open_app(pg, base, "/#/today")
    pg.wait_for_selector(".lesson .kind.cover")
    box = pg.locator(".lesson", has=pg.locator(".kind.cover"))
    check("بدل Mr Ali" in box.inner_text() and "الصف الرابع A" in box.inner_text(), "the cover lesson shows its class and who it is instead of")
    check(not box.locator("button, a.btn").count(), "a class he does not teach has no log, docs, move or cancel buttons")
    check(pg.locator(".lesson").count() == 2, "his own lesson is still there")
    pg.close(); b.close()
real = [e for e in errors if "Failed to load resource" not in e]
check(not real, f"browser errors: {real[:3]}")
s.shutdown(); print(f"cover ok ({time.perf_counter() - T0:.0f}s)")
