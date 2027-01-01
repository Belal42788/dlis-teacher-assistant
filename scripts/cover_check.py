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
from test_apply import ApplyServer as FakeServer      # the cover server, with the leave requests and the applications tables too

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
        # leave requests: the tab counts the ones that wait, the administration answers, the teacher's row gets the answer, and "arrange cover" opens the cover tab on those days
        fake.t["leave_requests"][:] = [{"id": "11111111-1111-4111-8111-111111111111", "teacher_name": "Mona", "from_day": wednesday, "to_day": wednesday, "reason": "family matter", "status": "pending",
                                        "answer": "", "at": "2026-10-27T08:00:00+00:00", "decided_at": None}]
        pg.reload(); pg.wait_for_selector(".bk-tabs .chip >> nth=2")
        check("(1)" in pg.inner_text(".bk-tabs .chip >> nth=2"), "the tab counts the requests that wait")
        pg.click(".bk-tabs .chip >> nth=2"); pg.wait_for_selector(".card >> text=family matter")
        check("Mona" in pg.inner_text(".card") and "مستني الرد" in pg.inner_text(".card"), "the request shows who asks and that it waits")
        pg.fill(".card input[type=text]", "Enjoy"); pg.click(".card >> text=موافقة"); pg.wait_for_selector("text=الرد اتسجل")
        row = fake.t["leave_requests"][0]
        check((row["status"], row["answer"]) == ("approved", "Enjoy"), f"the answer reaches the server: {row}")
        check("(1)" not in pg.inner_text(".bk-tabs .chip >> nth=2") and "موافقة" in pg.inner_text(".card .tag"), "the count goes down and the card shows the answer")
        pg.screenshot(path=str(Path(tempfile.gettempdir()) / f"leave_{width}.png"))
        pg.click(".card >> text=رتّب بديل"); pg.wait_for_selector("table.cv")
        check(pg.input_value(".ctt-bar input[type=date]") == wednesday, "the cover tab opens on the days asked for")
        check(pg.input_value(".ctt-bar select") == "Mona", "... and on that teacher")
        # applications: new ones first and counted on the menu, done / new again, delete
        pg.goto(base + "/#/applications"); pg.wait_for_selector(".card >> text=Mona")
        check(pg.locator(".card").count() == 2 and "Mona" in pg.locator(".card").nth(0).inner_text(), "the new application comes first")
        check("(1)" in pg.inner_text(".bk-tabs button >> nth=0") and "(1)" in pg.inner_text(".bk-tabs button >> nth=2"), "the tabs count the new ones, in all and in teachers")
        pg.click(".bk-tabs button >> nth=1"); pg.wait_for_selector(".card"); check(pg.locator(".card").count() == 1 and "Omar" in pg.inner_text(".card"), "the students tab shows only students")
        pg.click(".bk-tabs button >> nth=2"); pg.wait_for_selector(".card >> text=Mona"); check("tel:0111" in pg.get_attribute(".card a.btn", "href"), "a call link")
        pg.screenshot(path=str(Path(tempfile.gettempdir()) / f"apply_{width}.png"))
        pg.click(".card >> text=علّمه تم"); pg.wait_for_selector(".card .tag.ok")
        check(fake.t["applications"][1]["status"] == "done" and "(1)" not in pg.inner_text(".bk-tabs button >> nth=2"), "done reaches the server and the count goes down")
        pg.click(".card >> text=رجّعه جديد"); pg.wait_for_selector(".card .tag.warn")
        pg.click(".card >> text=امسح"); pg.click(".modal >> text=امسح"); pg.wait_for_selector("text=مفيش طلبات")
        check([r["name"] for r in fake.t["applications"]] == ["Omar"], "delete reaches the server")
        fake.t["applications"].append({"id": "22222222-2222-4222-8222-222222222222", "kind": "teacher", "name": "Mona", "guardian": "", "phone": "0111", "email": "m@x.y", "want": "Math", "notes": "5 years", "status": "new", "at": "2026-10-26T08:00:00+00:00"})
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
    pg.close()
    # a teacher on the same page: the leave button (with the number of answers he has not read), the window, sending a request, taking one back
    from test_cover import Fixed
    from app.server import leave_service
    leave_service.date = Fixed                                                  # the server also thinks it is the 28th of October
    s.service._cloud_cfg = lambda: {**orig(), "role": "teacher", "url": "https://x.supabase.co", "key": "k", "refresh": "r", "uid": "u-sara", "mode": "online"}
    fake.t["leave_requests"][:] = [
        {"id": "11111111-1111-4111-8111-111111111111", "teacher_name": "Sara", "from_day": "2026-11-01", "to_day": "2026-11-02", "reason": "trip", "status": "approved", "answer": "Have a good trip", "at": "2026-10-27T08:00:00+00:00", "decided_at": "2026-10-27T09:00:00+00:00"}]
    pg = b.new_page(viewport={"width": 1100, "height": 800}, bypass_csp=True); watch(pg, errors, "teacher")
    pg.clock.install(time=datetime.datetime(2026, 10, 28, 7, 0, 0))
    open_app(pg, base, "/#/today")
    pg.wait_for_selector(".today-head .btn:has-text('طلب إجازة'):visible")
    check(pg.inner_text(".today-head .btn:has-text('طلب إجازة') .nav-dot") == "1", "one answer he has not read yet")
    pg.click(".today-head .btn:has-text('طلب إجازة')"); pg.wait_for_selector(".modal >> text=Have a good trip")
    check("موافقة" in pg.inner_text(".modal .card .tag") and "trip" in pg.inner_text(".modal"), "he reads his request and the administration's answer")
    pg.fill(".modal textarea", "  my   child is ill "); pg.click(".modal footer .btn.primary")
    pg.wait_for_selector(".modal .card:has-text('my child is ill')")
    sent = fake.sent[-1]
    check(sent["from_day"] == "2026-10-28" and sent["to_day"] == "2026-10-28" and sent["reason"] == "my child is ill", f"what was sent: {sent}")
    check("مستني رد الإدارة" in pg.inner_text(".modal .card:has-text('my child is ill')"), "the new request waits")
    pg.screenshot(path=str(Path(tempfile.gettempdir()) / "leave_teacher.png"))
    pg.click(".modal .card:has-text('my child is ill') >> text=سحب الطلب"); pg.wait_for_selector(".modal:not(:has-text('my child is ill'))")
    check(len(fake.t["leave_requests"]) == 1, "taking it back removed it from the server")
    pg.click(".modal header .btn.icon"); pg.wait_for_timeout(300)
    check(pg.locator(".today-head .btn:has-text('طلب إجازة') .nav-dot:visible").count() == 0, "the number is gone once the answer was read")
    # the tabs on top: a teacher has day, prepare, classes and communication; the department tab is for a head only and the administration tab for the administration only
    shown = lambda: pg.evaluate("[...document.querySelectorAll('.tabs .tab')].filter(e => !e.hidden).map(e => e.dataset.group)")
    check(shown() == ["day", "prepare", "classes", "comm"], f"a teacher's tabs: {shown()}")
    check(pg.locator(".tab[data-group=comm]").inner_text().strip() == "التواصل" and pg.locator(".sub a[data-group=comm]:visible").count() == 0, "the communication tab holds the messages and the announcements")
    pg.click(".tab[data-group=comm]"); check(sorted(pg.evaluate("[...document.querySelectorAll('.sub a')].filter(a => !a.classList.contains('off')).map(a => a.dataset.page)")) == ["announcements", "messages"], "messages and announcements are under communication")
    pg.click(".tab[data-group=classes]"); check(pg.evaluate("[...document.querySelectorAll('.sub a')].filter(a => !a.classList.contains('off')).map(a => a.dataset.page)") == ["classes"], "classes are under «فصولي»")
    check(pg.locator(".nav a[data-page=map]").count() == 0, "the school map is not in the program")
    s.service._cloud_cfg = lambda: {**orig(), "role": "teacher", "url": "https://x.supabase.co", "key": "k", "refresh": "r", "uid": "u-sara", "mode": "online", "head_of": "Science"}
    pg.reload(); pg.wait_for_selector(".tab[data-group=dept]:visible")
    check(shown() == ["day", "prepare", "classes", "comm", "dept"] and "متابعة القسم" in pg.locator(".tab[data-group=dept]").inner_text(), f"a head of department also has his own tab: {shown()}")
    pg.close(); b.close()
real = [e for e in errors if "Failed to load resource" not in e]
check(not real, f"browser errors: {real[:3]}")
s.shutdown(); print(f"cover ok ({time.perf_counter() - T0:.0f}s)")
