"""Drive the real app in a browser: whole first-run guide in Arabic, then every page, then English."""
import datetime as _dt, os, subprocess, sys, tempfile, re, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_watch import SLOW      # explicit waits are longer on a slow runner; the checks are not

ROOT = Path(__file__).resolve().parents[1]
SHOTS = Path(os.environ.get("SHOTS", str(Path(tempfile.gettempdir()) / "shots"))); SHOTS.mkdir(exist_ok=True, parents=True)
home = tempfile.mkdtemp(); data = Path(tempfile.mkdtemp()) / "My DLIS"
env = dict(os.environ, DLIS_NO_KEYCHAIN="1", DLIS_SCHOOL_DATA=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "fixtures", "school_data"), DLIS_APP_HOME=home, HOME=home, USERPROFILE=home, PYTHONUTF8="1")  # fake home so the folder picker is isolated (HOME on Mac/Linux, USERPROFILE on Windows)
(Path(home) / "Documents").mkdir()
# the server thinks it is a school day (Wed 28 Oct 2026), so the screens do not depend on the weekday the test runs on
_fake = Path(tempfile.mkdtemp()); (_fake / "sitecustomize.py").write_text(
    "import datetime as _d\nclass date(_d.date):\n    @classmethod\n    def today(cls):\n        return cls(2026, 10, 28)\n_d.date = date\n")
env["PYTHONPATH"] = str(_fake)
proc = subprocess.Popen([sys.executable, "-m", "app", "--no-window"], cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
url = proc.stdout.readline().strip()
print("server", url)
errors = []

inflight = {}   # requests the browser has sent and not heard back from yet: shown when a screen does not appear


def to_chat(pg):
    """The AI chat is a tile on the Create page (no tab of its own)."""
    pg.evaluate("location.hash='#/docs'; 0")
    pg.wait_for_selector(".cr-hub:visible, .cr-work:visible")
    if not pg.is_visible("[data-chat-opt]"): pg.click("[data-back-hub]")         # the page was left in a work view
    pg.click("[data-chat-opt]"); pg.wait_for_selector(".chat-log")


def track(pg):
    pg.on("request", lambda r: inflight.__setitem__(r, time.time()))
    pg.on("requestfinished", lambda r: inflight.pop(r, None))
    pg.on("requestfailed", lambda r: inflight.pop(r, None))


def why_stuck(pg):
    """A screen did not appear (this has timed out a few times on Windows and once on Linux, never in the same place twice):
    say what the browser is still waiting for, whether the server still answers, and what the screen shows."""
    now = time.time()
    try:
        print("STUCK. requests still waiting:", [(r.method, r.url.split("/", 3)[-1][:70], round(now - t, 1)) for r, t in inflight.items()])
    except Exception as e:
        print("STUCK. could not list the requests:", e)
    t0 = time.time()
    try:
        print("server answers:", urllib.request.urlopen(url.split("?")[0] + "js/main.js", timeout=8 * SLOW).status, f"in {time.time() - t0:.2f}s")
    except Exception as e:
        print("server does NOT answer within 8s:", repr(e))
    try:
        print("screen says:", pg.inner_text("body")[:300].replace("\n", " | "))
        print("pending in the page:", pg.evaluate("performance.getEntriesByType('resource').filter(r => r.responseEnd === 0).map(r => r.name)"))
    except Exception as e:
        print("could not read the screen:", e)
    print("console so far:", errors[-8:])


def wait_docs(page):
    """Wait for the Create page. This once timed out on one Linux run and never again; if it happens again, say what the page was
    showing and what the console said, so the cause can be found instead of guessed."""
    try:
        page.wait_for_selector("#main:not(.busy) .cr-hub", state="attached")
    except Exception:
        print("DOCS PAGE DID NOT APPEAR.")
        raise


def pick_kind(page, kind):
    """Create page: the hub shows every file kind and tool as a tile; press the tile (from the work view, go back to the hub first)."""
    if not page.is_visible(".opt[data-kind-opt]"):
        page.click("[data-back-hub]")
    page.click(f".opt[data-kind-opt={kind}]")


def _open_group(page_):
    """The menu shows the pages of one group at a time: open the group of a page before clicking its link."""
    orig = page_.click
    def click(sel, *a, **k):
        m = re.match(r"\.nav a\[data-page=(\w+)\]$", sel)
        if m:
            page_.evaluate("(id) => { const l = document.querySelector(`.nav a[data-page=${id}]`); const g = l && l.dataset.group; const t = g && document.querySelector(`.tab[data-group=${g}]`); if (t) t.click(); }", m.group(1))
        return orig(sel, *a, **k)
    page_.click = click
    return page_


def setdate(loc, iso):
    """Fill one day/month/year field (loc = the .date3 element)."""
    y, m, d = (int(x) for x in iso.split("-"))
    sel = loc.locator("select"); sel.nth(0).select_option(str(d)); sel.nth(1).select_option(str(m)); sel.nth(2).select_option(str(y))
# ---- a tiny fake AI service so the AI screens can be tested without internet
import json as _json, threading as _th
from http.server import BaseHTTPRequestHandler as _H, HTTPServer as _S
class _Fake(_H):
    def log_message(self, *a): pass
    def do_GET(self):
        self._out({"data": [{"id": "fake-model"}]})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = _json.loads(self.rfile.read(n))
        prompt = body["messages"][-1]["content"]
        if isinstance(prompt, list): prompt = prompt[0]["text"]
        if "DETAILS FROM THE TEACHER" in prompt: txt = "**Rubric** for [student]\nCriterion | Good | Weak\nClarity | 4 | 1"
        elif "multiple-choice" in prompt: txt = "1. What is a CPU?\na) Brain\nb) Screen\nAnswer: a\n\n2. Which is input?\na) Mouse\nb) Speaker\nAnswer: a"
        elif '"pages"' in prompt: txt = _json.dumps({"pages": [{"n": 1, "text": "Input devices: keyboard and mouse", "diagram": "a keyboard"}]})
        elif 'short lesson title' in prompt: txt = _json.dumps({"topic": "Input devices", "objectives": ["Name input devices"], "points": ["A mouse points"], "words": [{"term": "Mouse", "meaning": "points and clicks"}], "questions": [{"q": "What is a mouse?", "a": "An input device"}]})
        elif '"words"' in prompt: txt = _json.dumps({"words": [{"term": "CPU", "meaning": "the brain"}], "points": ["Input sends data in"], "questions": [{"q": "What is the CPU?", "a": "The brain"}]})
        elif '"slides"' in prompt: txt = _json.dumps({"slides": [{"title": "What we learn", "bullets": ["Keyboard", "Mouse"], "notes": "Say hi", "image_prompt": "a keyboard"}, {"title": "Recap", "bullets": ["Input devices send data"], "notes": "", "image_prompt": ""}]})
        elif '"lessons"' in prompt: txt = _json.dumps({"lessons": ["Intro", "Hardware"]})
        elif "JSON object" in prompt: txt = _json.dumps({"topic": "Hardware", "objectives": ["Name parts", "Explain use"], "sunday": "Warm up"})
        elif "[student]" in prompt: txt = "Dear parent of [student], thank you for your support."
        else: txt = "ready"
        self._out({"choices": [{"message": {"content": txt}}]})
    def _out(self, d):
        b = _json.dumps(d).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
_fake = _S(("127.0.0.1", 0), _Fake); _th.Thread(target=_fake.serve_forever, daemon=True).start()
FAKE_URL = f"http://127.0.0.1:{_fake.server_address[1]}/v1"

try:
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 860}, bypass_csp=True)   # the checks below run text as code in the page; the strict-policy step opens its own context
        page = _open_group(ctx.new_page()); page.clock.install(time=_dt.datetime(2026, 10, 28, 9, 0, 0))
        track(page)
        page.on("console", lambda m: errors.append(f"console {m.type}: {m.text}") if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        shot = lambda n: page.screenshot(path=str(SHOTS / f"{n}.png"))
        page.goto(url); page.wait_for_selector(".lang-pick"); shot("01_language")
        page.click("button[lang=ar]")
        page.wait_for_selector(".folder-box"); assert page.evaluate("document.documentElement.dir") == "rtl"; shot("02_folder")
        # choose another folder through the picker, create a new folder
        page.click("text=اختيار مجلد آخر"); page.wait_for_selector(".folders"); shot("02b_picker")
        page.fill("#newfolder", "My DLIS"); page.click("text=إنشاء مجلد"); page.wait_for_function("document.querySelector('.crumb').textContent.endsWith('My DLIS')")
        page.click("text=استخدم هذا المجلد >> nth=-1")
        page.wait_for_function("document.querySelector('.folder-box').textContent.endsWith('My DLIS')")
        page.click(".wiz-foot .btn.primary")
        page.wait_for_selector("text=هتشتغل إزاي"); shot("02c_account"); page.click("text=اشتغل من غير سيرفر")
        page.wait_for_selector("text=عرّفنا بنفسك")
        # about: validation first
        page.click(".wiz-foot .btn.primary"); page.wait_for_selector(".toast.error"); shot("03_about_error")
        page.fill("input[autocomplete=name]", "بلال عبدالناصر"); page.select_option(".panel select", "ICT")
        page.click(".wiz-foot .btn.primary"); page.wait_for_selector(".toast.error")     # a title (Mr. / Ms.) is still missing
        page.locator("div.field:has(> span.hint) .chip").first.click(); shot("03_about")
        page.click(".wiz-foot .btn.primary")
        page.wait_for_selector(".grade-row")
        # classes: tick G4 + sections B, G5, whole KG stage
        rows = page.locator(".grade-row")
        for label in ("الصف الرابع", "الصف الخامس"):
            page.locator(".grade-row", has_text=label).locator("input[type=checkbox]").check()
        page.locator(".grade-row", has_text="الصف الرابع").locator("button.chip", has_text="B").click()
        page.locator(".stage-title", has=page.locator("h3", has_text="رياض الأطفال")).locator("button").click()
        shot("04_classes")
        page.click(".wiz-foot .btn.primary")
        page.wait_for_selector("table.grid")
        # timetable: choose two classes
        sels = page.locator("table.grid tbody select")
        sels.nth(0).select_option(index=1); sels.nth(6).select_option(index=2)
        assert page.locator("table.grid tbody th").first.inner_text().strip() == "الأحد", "week must start on Sunday"
        assert "8:00 ص" in page.locator("table.grid thead th.p").first.inner_text(), "fixed times shown in 12-hour form"
        assert "G4" in page.locator("table.grid tbody select").first.inner_text(), "short class names in the table"
        shot("05_timetable"); page.click(".wiz-foot .btn.primary")
        page.wait_for_selector(".tri-row")
        for i, (a, z) in enumerate((("2026-09-01", "2026-11-30"), ("2026-12-01", "2027-02-28"))):
            ds = page.locator(".tri-row").nth(i).locator(".date3"); setdate(ds.nth(0), a); setdate(ds.nth(1), z)
        page.click("text=إضافة إجازة"); setdate(page.locator(".list-row").nth(0).locator(".date3").nth(0), "2026-10-06")
        page.locator(".list-row").nth(0).locator("input[type=text]").fill("عيد القوات المسلحة")
        shot("06_calendar"); page.click(".wiz-foot .btn.primary")
        page.wait_for_selector("text=كل شيء جاهز"); shot("07_done")
        page.click("text=الذهاب إلى اليوم")
        page.wait_for_selector(".shell"); page.wait_for_selector(".week-badge"); shot("08_today_ar")
        print("badge:", page.inner_text(".week-badge"))
        page.wait_for_timeout(700); shot("08_today_ar")
        pill = page.locator(".slot-time").first
        if pill.count():
            assert re.search(r"\d", pill.inner_text()) and " – " in (pill.get_attribute("title") or ""), "the time on the line must show the start, with the whole range as its tooltip"

        # start-up hint on Today: the AI hint leads to the AI help section
        page.wait_for_selector(".banner:has-text('المساعد الذكي لسه مش شغال')"); shot("08b_today_hints")
        page.click(".banner >> text=إزاي أشغّله؟"); page.wait_for_selector("details.help[open]:has-text('الذكاء الاصطناعي')"); assert page.locator("details.help[open]").count() == 1
        page.click(".nav a[data-page=calendar]"); page.click(".nav a[data-page=today]"); page.wait_for_selector(".week-badge"); page.wait_for_timeout(500)
        # pages
        for name, sel in (("classes", ".split"), ("timetable", "table.grid"), ("calendar", ".wk-line"), ("settings", ".seg"), ("help", "details.help")):
            page.click(f".nav a[data-page={name}]"); page.wait_for_selector(sel); page.wait_for_timeout(250); shot(f"09_{name}_ar")
        # the school day: change the number of lessons and the lesson length, the timetable follows, then go back to the school's times
        page.click(".nav a[data-page=timetable]"); page.wait_for_selector("table.grid"); n0 = page.locator("table.grid thead th.p").count()
        page.click("button:has-text('اليوم الدراسي')"); page.wait_for_selector(".bl-row")
        page.fill(".bl input[aria-label='عدد الحصص']", "6"); page.dispatch_event(".bl input[aria-label='عدد الحصص']", "change"); page.fill(".bl input[aria-label='مدة الحصة (بالدقيقة)']", "45")
        page.click("button:has-text('رتّب الأوقات')"); page.wait_for_function("document.querySelectorAll('.bl-row').length >= 6")
        page.click(".modal footer .btn.primary")
        if page.locator(".overlay >> text=هتختفي").count(): page.click(".overlay:has-text('هتختفي') footer .btn.primary")
        page.wait_for_function(f"document.querySelectorAll('table.grid thead th.p').length < {n0}"); shot("09a_school_day")
        page.click("button:has-text('اليوم الدراسي')"); page.wait_for_selector(".bl .banner.info"); page.click("button:has-text('ارجع لأوقات المدرسة')"); page.click(".overlay:has-text('الأصلية') footer .btn.primary")
        page.wait_for_function(f"document.querySelectorAll('table.grid thead th.p').length === {n0}")
        # AI: set up the "other" service pointing at the fake, test it, then use it on the documents page
        page.click(".nav a[data-page=settings]"); page.click(".seg-btn[data-tab=ai]"); page.wait_for_selector(".ai-grid")
        page.click(".ai-card >> nth=-1"); page.fill(".ai-detail input[type=password]", "test-key")
        page.fill(".ai-detail input[placeholder='https://.../v1']", FAKE_URL); pass
        page.click("text=اختبار الاتصال"); page.wait_for_selector(".ai-detail .banner.ok"); shot("09b_ai_ok")
        page.click(".ai-detail .btn.primary"); page.wait_for_selector(".ai-badge")
        assert "test-key" not in page.content()
        # documents + tasks
        os.environ["DLIS_NO_OPEN"] = "1"
        page.click(".nav a[data-page=docs]"); wait_docs(page); page.wait_for_timeout(300)
        tab = lambda n: pick_kind(page, n)
        P = ".panel:not(.sticky-pick):visible"
        tab("wk"); page.wait_for_selector(".wk-grid")
        for el in page.locator(".wk-grid input[type=text]").all(): el.fill("Hardware")
        page.click("text=جهّز كل حاجة"); page.wait_for_selector("text=خلصت:", timeout=60000 * SLOW); shot("15a_week")
        assert page.locator(".wk-line.err").count() == 0, page.inner_text(".wk-out")
        tab("lp"); page.fill(f"{P} input[type=text] >> nth=0", "Hardware")
        page.click(f"{P} >> text=اكتب بالذكاء الاصطناعي"); page.wait_for_function("document.querySelector('textarea').value.includes('Name parts')")
        page.click(f"{P} >> text=إنشاء خطة الدرس"); page.wait_for_selector(".banner.ok:visible"); shot("15_docs_lp")
        tab("quiz"); page.fill(f"{P} .ai-bar input[type=text] >> nth=0", "Computers"); page.click(f"{P} >> text=اكتب بالذكاء الاصطناعي")
        page.wait_for_function("document.querySelector(\"textarea[rows='9']\").value.includes('CPU')"); shot("15b_ai_docs")
        page.fill("textarea[rows='9']", "1. What is a CPU?\na) Brain\nb) Screen\nAnswer: a")
        page.click("text=إنشاء الاختبار"); page.wait_for_selector("text=الملف جاهز"); shot("16_docs_quiz")
        page.click("button:has-text('ملف Moodle')"); page.wait_for_selector(".banner.ok:visible:has-text('Moodle.txt')"); page.click("button:has-text('Google Forms')"); page.wait_for_selector(".banner.ok:visible:has-text('GoogleForms.txt')")
        tab("rv"); page.fill("input[placeholder='موضوع (أو مواضيع) المراجعة']", "Hardware"); page.click(f"{P} .ai-bar .btn")
        page.wait_for_function("[...document.querySelectorAll('textarea')].some(t => t.value === 'CPU: the brain')")
        page.click("text=اعمل ملف المراجعة"); page.wait_for_selector("text=Revision_Sheet"); shot("16b_docs_revision")
        tab("gs"); page.click("text=إنشاء كشف الدرجات"); page.wait_for_selector("text=الملف جاهز")
        page.click(".nav a[data-page=scheme]"); page.wait_for_selector(".sw-card"); page.click("text=اعمل ملف Word للخطة"); page.wait_for_selector("text=الملف جاهز")
        page.fill(".sw-card input[placeholder='الوحدة 2'] >> nth=0", "Unit 2"); page.fill(".sw-card textarea >> nth=0", "Name the parts\nExplain the CPU"); page.click("button:has-text('حفظ')"); page.wait_for_timeout(600)
        page.reload(); page.wait_for_selector(".nav"); page.click(".nav a[data-page=scheme]"); page.wait_for_selector(".sw-card")
        assert page.input_value(".sw-card input[placeholder='الوحدة 2'] >> nth=0") == "Unit 2" and "Explain the CPU" in page.input_value(".sw-card textarea >> nth=0")
        page.evaluate("window.__cp = ''; navigator.clipboard.writeText = async (x) => { window.__cp = x; }")
        page.goto(page.url.split("#")[0] + "#/library"); page.wait_for_selector(".fx-plan")   # the parents' week plan sits in the week on the files page
        page.click(".fx-plan > summary"); page.wait_for_selector(".fx-plan textarea")
        page.fill(".fx-plan textarea >> nth=0", "صفحة 12"); page.click(".fx-plan button:has-text('عربي')"); page.wait_for_timeout(300)
        cp = page.evaluate("window.__cp"); assert "السلام عليكم" in cp and "صفحة 12" in cp, cp
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".plan-line"); page.click("text=ورقة للمدرس البديل"); page.wait_for_selector("text=Cover_Sheet"); shot("08c_today_plan")
        page.click(".nav a[data-page=tasks]"); page.wait_for_selector(".task-add")
        page.fill(".task-add input[type=text]", "طباعة الاختبارات"); page.select_option(".task-add select", "high"); setdate(page.locator(".task-add .date3"), "2026-10-20")
        page.click(".task-add .btn.primary"); page.wait_for_selector(".tasks-table tr:not(.auto) td b >> text=طباعة الاختبارات"); shot("17_tasks")
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".today-tasks .tasks-table"); shot("17b_today_tasks")
        # lesson log: log the first lesson, see "last time" + the reminder on Today, then the log page
        page.click(".lesson .btn >> text=سجّل الحصة >> nth=0"); page.fill(".modal input[type=text] >> nth=0", "Hardware")
        page.fill(".modal input[type=number] >> nth=0", "12"); page.fill(".modal input[type=number] >> nth=1", "30"); page.fill(".modal input[type=text] >> nth=1", "ابدأ بكويز")
        page.click(".modal footer .btn.primary"); page.wait_for_selector(".last-log .remember"); page.wait_for_selector("text=عدّل التسجيل"); shot("17g_log_today")
        page.click(".nav a[data-page=classes]"); page.click("a.seg-btn[href='#/log']"); page.wait_for_selector(".tasks-table td >> text=Hardware"); shot("17h_log_page")
        page.click(".chip >> text=أسبوع أسبوع"); page.wait_for_selector(".tasks-table td >> text=Hardware")                 # this week: today's lesson is in it
        page.click(".chip >> text=الأسبوع اللي بعده"); page.wait_for_selector("text=مفيش حصص مسجلة في الأسبوع ده"); assert not page.is_visible(".tasks-table"), "next week has no lessons yet"
        page.click(".chip >> text=الأسبوع ده"); page.wait_for_selector(".tasks-table td >> text=Hardware"); page.click(".chip >> text=الأسبوع اللي قبله"); page.wait_for_selector("text=مفيش حصص مسجلة في الأسبوع ده")
        page.click(".chip >> text=كل الحصص"); page.wait_for_selector(".tasks-table td >> text=Hardware"); shot("17h_log_weeks")
        page.click("a.seg-btn[href='#/progress']"); page.wait_for_selector(".bar"); shot("17h2_progress")
        page.click("text=ملف التفتيش")
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".today-tasks")
        # one-day changes on Today: cancel + undo, then a cover lesson, then back to normal
        page.click(".lesson summary >> nth=0"); page.wait_for_selector(".lesson .menu-item >> text=إلغاء النهارده"); n0 = page.locator(".lesson:not(.cancelled)").count()
        page.click(".lesson .menu-item >> text=إلغاء النهارده >> nth=0"); page.wait_for_selector(".lesson.cancelled")
        assert page.locator(".lesson:not(.cancelled)").count() == n0 - 1; shot("17e_cancelled")
        page.click(".lesson.cancelled >> text=رجّعها"); page.wait_for_function("!document.querySelector('.lesson.cancelled')")
        page.click("text=حصة تغطية"); page.fill(".modal input[type=text]", "المدرس غايب"); page.click(".modal footer .btn.primary")
        page.wait_for_selector(".kind.cover")
        page.wait_for_selector(".lesson.arrive"); assert page.locator(".lesson.arrive .kind.cover").count() == 1, "the new cover lesson must be the one that animates"
        shot("17f_cover")
        page.click("text=رجّع الجدول العادي"); page.wait_for_function("!document.querySelector('.kind.cover')")
        assert page.locator(".lesson:not(.cancelled)").count() == n0
        # what was typed survives switching tabs
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "lp"); page.wait_for_selector(".main .panel textarea >> visible=true")
        page.fill(".main .panel textarea >> visible=true >> nth=0", "مسودة مهمة"); page.fill(".panel:not(.sticky-pick):visible input[type=text] >> nth=0", "Topic X")
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".today-tasks")
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "lp"); page.wait_for_selector(".main .panel textarea >> visible=true")
        page.wait_for_function("[...document.querySelectorAll('.main .panel textarea')].some((x) => x.offsetParent && x.value === 'مسودة مهمة')")
        assert page.input_value(".main .panel textarea >> visible=true >> nth=0") == "مسودة مهمة" and page.input_value(".panel:not(.sticky-pick):visible input[type=text] >> nth=0") == "Topic X"
        # AI chat: prompt helper fills the box, send, answer shows, history survives a tab change; prompts editable
        to_chat(page); page.wait_for_selector(".chat-log"); 
        chats0 = page.locator(".chat-item").count()
        # a slow computer: saving a chat takes a while, and the chat must still end up as ONE chat with every message, and opening it must wait for the save
        page.evaluate("const f = window.fetch; window.fetch = (u, o) => (o && /^(POST|PUT)$/.test(o.method) && /\\/api\\/chats(\\/|$)/.test(String(u)) && !/delete/.test(String(u)) ? new Promise((r) => setTimeout(r, 700)).then(() => f(u, o)) : f(u, o))")
        page.click(".chat-tool >> text=طلبات جاهزة"); page.click(".chip >> text=اشرح فكرة ببساطة"); page.fill(".chat-tray input[type=text]", "input devices")
        assert "input devices" in page.input_value(".chat-input"), "builder did not fill"
        page.fill(".chat-input", "Explain input devices. Sara is confused"); page.press(".chat-input", "Shift+Enter")
        assert page.input_value(".chat-input").endswith("\n"), "Shift+Enter must add a new line"
        page.press(".chat-input", "Enter")
        page.wait_for_selector(".bubble.assistant:not(.muted)"); shot("17i_chat")
        # parent message: the AI writes [student], the app puts the name in (never sent to the AI)
        page.click(".chat-tool >> text=رسالة لولي أمر"); page.wait_for_function("document.querySelectorAll('.chat-tray select option').length > 3")
        page.select_option(".chat-tray select >> nth=1", index=2); n0 = page.locator(".bubble.user").count()
        page.click("text=اكتب الرسالة"); page.wait_for_function(f"document.querySelectorAll('.bubble.user').length > {n0}")
        page.wait_for_selector("text=حط الاسم وانسخ")
        sent_ok = page.evaluate("[...document.querySelectorAll('.bubble.user')].pop().textContent.includes('[student]')"); assert sent_ok
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".today-tasks"); to_chat(page)
        page.wait_for_selector(".bubble.user"); assert page.locator(".bubble").count() == 4
        # history: the chat was saved; a new chat starts empty, the old one opens again from the list
        page.wait_for_selector(".chat-item.on"); page.click(".chat-new"); assert page.locator(".bubble").count() == 0
        page.click(".chat-item >> nth=0"); page.wait_for_function("document.querySelectorAll('.bubble').length == 4"); shot("17i_chat_hist")
        assert page.locator(".chat-item").count() == chats0 + 1, "two messages sent while the first save was still running must stay ONE chat"
        page.click(".nav a[data-page=settings]"); page.click(".seg-btn[data-tab=ai]"); page.fill(".panel:visible textarea >> nth=0", "You are a pirate."); page.click("text=احفظ نسختي"); page.wait_for_selector("text=بتستخدم نسختك")
        page.click("text=ارجع للافتراضي"); page.wait_for_selector("text=بتستخدم الافتراضي")
        # slides: NotebookLM prompt from a typed topic, then the AI source text
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "sl"); page.wait_for_selector("details.fold summary >> visible=true")
        page.fill("input[placeholder='موضوع الدرس']", "Input devices"); page.click("details.fold summary >> visible=true"); page.click(".btn.primary >> text=اكتب البرومبت")
        page.wait_for_function("[...document.querySelectorAll('details.fold textarea[dir=ltr]')].some((x) => x.value.includes('Input devices'))"); shot("17j_slides")
        assert "10 slides" in page.input_value("details.fold textarea[dir=ltr] >> nth=0")
        page.click("text=اكتب نص المصدر بالـ AI"); page.wait_for_function("[...document.querySelectorAll('textarea')].some(t => t.value === 'ready')")
        # slides built here: AI plan -> editable cards -> PowerPoint file
        page.click(".panel .btn.primary >> text=خطّط السلايدز بالـ AI"); page.wait_for_selector(".slide-card")
        assert page.locator(".slide-card").count() == 2
        page.fill(".slide-card >> nth=0 >> input[type=text]", "What we will learn"); page.click("text=أضف سلايد"); assert page.locator(".slide-card").count() == 3
        shot("17k_slide_editor")
        page.click("text=اعمل ملف PowerPoint"); page.wait_for_selector("text=ملف PowerPoint جاهز")
        # weekly checklist: click a cell to change its state (not yet -> done)
        page.click(".nav a[data-page=tasks]"); page.wait_for_selector("table.wc")
        page.click("table.wc .wc-cell >> nth=0"); page.wait_for_selector("table.wc .wc-cell.done"); shot("17n_weekly")
        # my slides: import an image-only PDF, the app reads it with the (fake) vision AI, then the revision page can use it
        from PIL import Image as _I
        _I.new("RGB", (800, 450), (240, 240, 250)).save(str(Path(tempfile.gettempdir()) / "nlm.pdf"), "PDF")
        page.click(".nav a[data-page=library]"); page.wait_for_selector(".fx-lay")
        page.click(".fx-head .btn.primary"); page.click(".fx-tile >> nth=0")   # add → file → bring a new one: the app imports it and reads its pictures by itself
        page.set_input_files(".modal input[type=file]", str(Path(tempfile.gettempdir()) / "nlm.pdf")); page.wait_for_selector(".fx-box:has-text('nlm')", timeout=20000 * SLOW)
        page.wait_for_function("!document.querySelector('.fx-box .btn.primary')", timeout=20000 * SLOW)
        shot("17m_sources")
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "rv"); page.wait_for_selector(".src-pick select >> visible=true")
        page.select_option(".panel:has(h3:text('ملف المراجعة')) .src-pick select", value=page.eval_on_selector(".panel:has(h3:text('ملف المراجعة')) .src-pick select", "s => [...s.options].find(o => o.textContent.includes('nlm')).value")); page.click("text=املا من سلايداتي")
        page.wait_for_function("[...document.querySelectorAll('textarea')].some(t => t.value === 'Mouse: points and clicks')")
        # certificates: a file for the whole class, in Arabic
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "ct")
        page.click("button:has-text('اعمل الملف')"); page.wait_for_selector(".banner.ok:visible:has-text('في الملف')", timeout=20000 * SLOW); shot("17o_certificates")
        # behaviour note, then a seat
        page.evaluate("location.hash='#/behavior'"); page.wait_for_selector("#main:not(.busy) .panel input[type=text]")
        # "check before you go on": the add button with an empty note warns and sends nothing; typing the note clears the warning
        page.click(".panel .btn.primary"); page.wait_for_selector(".v-banner")
        assert page.locator(".bh-note").count() == 0 and page.locator(".panel input[aria-invalid=true]").count() == 1
        shot("17o_check_warning")
        page.fill(".panel input[type=text]", "x"); page.wait_for_selector(".v-banner", state="detached")
        page.fill(".panel input[type=text]", "مشاركة ممتازة"); page.keyboard.press("Enter"); page.wait_for_selector(".bh-note", timeout=10000 * SLOW); shot("17p_behavior")
        page.evaluate("location.hash='#/seating'"); page.wait_for_selector("#main:not(.busy) .seat")
        page.click(".st-pool .chip >> nth=0"); page.click(".seat >> nth=0"); page.wait_for_selector(".seat.full", timeout=10000 * SLOW); shot("17p_seating")
        # question bank: add by pasting (an empty box warns first), topic cards, tick questions into the exam basket, it survives a reload, build the exam file
        page.evaluate("location.hash='#/bank'"); page.wait_for_selector("#main:not(.busy) .bk-addmenu")
        page.click(".bk-addmenu summary"); page.click(".bk-addmenu .menu-item >> nth=0"); page.wait_for_selector(".modal textarea")
        page.click(".modal footer .btn.primary"); page.wait_for_selector(".modal .v-banner"); assert page.locator(".bk-card").count() == 0
        page.fill(".modal input[type=text]", "Hardware")
        page.fill(".modal textarea", "1. What is the CPU?\na) The brain\nb) A screen\nAnswer: a\n\n2. Name an input device.\nAnswer: mouse\n\n3. The ___ stores files.\nAnswer: disk")
        page.click(".modal footer .btn.primary"); page.wait_for_selector(".bk-card >> nth=2"); assert page.locator(".bk-topic:has-text('Hardware')").count() == 1
        # a slow save (as on a slow computer): the second tick, made before the first is saved, must add to it
        page.evaluate("const f = window.fetch; window.fetch = (u, o) => (o && o.method === 'PUT' && String(u).includes('/api/bank/basket') ? new Promise((r) => setTimeout(r, 800)).then(() => f(u, o)) : f(u, o))")
        page.click(".bk-card >> nth=0 >> .chip"); page.click(".bk-card >> nth=1 >> .chip"); page.wait_for_selector(".bk-basket:not([hidden]):has-text('2')")
        page.reload(); page.wait_for_selector(".bk-basket:not([hidden]):has-text('2')"); shot("17r_bank")
        page.click(".bk-basket .btn.primary"); page.wait_for_selector(".modal .bk-row >> nth=1")
        page.click(".modal .bk-row >> nth=1 >> button >> nth=0"); page.wait_for_timeout(400)   # move the second one up
        page.click(".modal footer .btn.primary"); page.wait_for_selector(".modal .banner.ok", timeout=20000 * SLOW); shot("17r_exam")
        page.keyboard.press("Escape"); page.wait_for_selector(".bk-basket", state="hidden")
        # two saves of the same thing, the first one slow: they must reach the program in the order they were made (the real api.js, not a copy of it)
        order = page.evaluate("""async () => {
            const { api } = await import("/js/api.js"); const real = window.fetch; const sent = []; let n = 0;
            window.fetch = (u, o) => { if (o && o.method === "PUT" && String(u).includes("/api/bank/basket")) { const mine = ++n; return new Promise((r) => setTimeout(r, mine === 1 ? 500 : 0)).then(() => { sent.push(mine); return real(u, o); }); } return real(u, o); };
            try { await Promise.all([api.put("/api/bank/basket", { ids: [] }), api.put("/api/bank/basket", { ids: [] })]); } finally { window.fetch = real; }
            return sent; }""")
        assert order == [1, 2], order
        # teacher tools: pick a tool, fill its form, the (fake) AI writes, save as Word; a student tool offers the name picker
        page.click(".nav a[data-page=docs]"); wait_docs(page); page.click(".opt[data-tool-opt] >> nth=0"); page.wait_for_selector(".tl-form")
        page.select_option("select[aria-label='اختار الأداة']", "rubric")
        for el in page.locator(".tl-form input, .tl-form textarea").all(): el.fill("4" if el.get_attribute("type") == "number" else "Poster project")
        page.click("button:has-text('اكتبها')"); page.wait_for_function("document.querySelector('.tl-out').value.includes('Clarity')", timeout=20000 * SLOW)
        assert "**" not in page.input_value(".tl-out")
        page.click("button:has-text('احفظ كملف Word')"); page.wait_for_selector("text=الملف جاهز"); shot("17q_tools")
        page.select_option("select[aria-label='اختار الأداة']", "report_comment")
        for el in page.locator(".tl-form input, .tl-form textarea").all(): el.fill("4" if el.get_attribute("type") == "number" else "Works hard")
        page.click("button:has-text('اكتبها')"); page.wait_for_function("document.querySelector('.tl-out').value.includes('[student]')", timeout=20000 * SLOW)
        page.wait_for_selector("button:has-text('حط الاسم')"); page.wait_for_selector(".tl-form ~ * .banner.ok, .main .banner.ok", state="detached"); assert page.locator(".main a:has-text('شارك')").count() == 0, page.locator("a:has-text('شارك')").all_inner_texts()
        page.click(".nav a[data-page=docs]"); wait_docs(page); page.click(".opt[data-tool-opt] >> nth=0"); page.wait_for_selector(".tl-form")
        assert "[student]" in page.input_value(".tl-out")      # what was written stays while visiting another page
        # quick search: Ctrl+K lists recent files and pages, finds a tool by its Arabic name and opens it, and finds a saved file
        page.keyboard.press("Control+k"); page.wait_for_selector(".quick-input"); page.wait_for_selector(".quick-item")
        assert page.locator(".quick-head").count() >= 1; shot("17r_quick")
        page.fill(".quick-input", "Rubric_1"); page.wait_for_selector(".quick-item .quick-kind:text-is('ملف')")
        page.fill(".quick-input", "سؤال نهايه"); page.wait_for_selector(".quick-item .quick-kind:text-is('أداة')"); page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector(\"select[aria-label='اختار الأداة']\") && document.querySelector(\"select[aria-label='اختار الأداة']\").value === 'exit_ticket'", timeout=10000 * SLOW)
        assert page.locator(".quick-input").count() == 0
        page.click(".quick-btn"); page.wait_for_selector(".quick-input"); page.keyboard.press("Escape"); assert page.locator(".quick-input").count() == 0
        to_chat(page); page.wait_for_selector(".chat-log"); page.click(".chat-tool[data-tray=source]"); page.wait_for_selector(".chat-tray .src-pick select >> visible=true")
        page.select_option(".chat-tray .src-pick select", index=1); page.wait_for_selector(".chat-tool.has")
        # marks: full mark for everyone except the absent, saved by itself, kept after a reload; no server login -> a hint instead of the upload button
        page.click(".nav a[data-page=classes]"); page.wait_for_selector(".split"); page.click("a.seg-btn[href='#/grades']"); page.wait_for_selector(".gr-table tbody tr")
        page.locator(".gr-table tbody tr >> nth=1").locator("input[type=checkbox]").check()
        page.click("button:has-text('الدرجة الكاملة للكل')"); page.wait_for_selector("text=اتحفظ", timeout=10000 * SLOW)
        assert page.locator(".gr-table tbody tr >> nth=0").locator("input.gr-in >> nth=0").input_value() == "10"
        assert page.locator(".gr-table tbody tr >> nth=1").locator("input.gr-in >> nth=0").input_value() == ""
        assert page.locator(".gr-table tbody tr >> nth=0").locator("input.gr-in >> nth=4").input_value() != ""       # the quiz part is filled too (every part, by the teacher's decision)
        page.locator(".gr-table tbody tr >> nth=0").locator("input.gr-in >> nth=4").fill("18"); page.wait_for_selector("text=اتحفظ", timeout=10000 * SLOW); shot("17s_grades")
        page.reload(); page.wait_for_selector(".nav"); page.click(".nav a[data-page=classes]"); page.click("a.seg-btn[href='#/grades']"); page.wait_for_selector(".gr-table tbody tr")
        assert page.locator(".gr-table tbody tr >> nth=0").locator("input.gr-in >> nth=4").input_value() == "18"
        q = page.locator(".gr-table tbody tr >> nth=0").locator("input.gr-in >> nth=4")
        q.fill("25"); page.wait_for_selector("input.gr-in[aria-invalid=true]", timeout=10000 * SLOW)            # outside its range: marked, nothing sent
        q.fill("١٧"); page.wait_for_selector("text=اتحفظ", timeout=10000 * SLOW)                              # Arabic-Indic digits from an Arabic keyboard: 17
        assert q.input_value() == "17", q.input_value()
        q.fill("18"); page.wait_for_selector("text=اتحفظ", timeout=10000 * SLOW)
        # the paper register of this class and week: names, five small boxes for each part, one wide box for the quiz, the logo; printed from a hidden copy
        page.evaluate("window.print = () => { window.__reg = document.querySelector('.reg-print').outerHTML; }; 0")
        page.click("button:has-text('طباعة سجل ورقي')"); page.wait_for_selector(".reg-print table.reg", state="attached")
        assert page.locator(".reg-print .reg tbody tr").count() == page.locator(".gr-table tbody tr").count(), "one row for every student"
        assert page.locator(".reg-print .reg thead tr >> nth=0 >> th.pt").count() == 5 and page.locator(".reg-print .reg thead th.dy").count() == 20, "five parts, four of them with five day boxes"
        assert page.locator(".reg-print .reg tbody tr >> nth=0 >> td.bx").count() == 21 and page.locator(".reg-print .reg tbody tr >> nth=0 >> td.bx.wide").count() == 1, "20 small boxes and one wide one"
        assert page.locator(".reg-print img").get_attribute("src") == "/resources/logo.png" and page.locator(".reg-print .reg-title").text_content().strip() != ""
        head = page.locator(".reg-print .reg thead").text_content(); assert head.index("الحضور") < head.index("السلوك") < head.index("أعمال الصف") < head.index("الواجب") < head.index("اختبار قصير"), head      # the school's paper order
        page.emulate_media(media="print"); assert not page.is_visible(".nav"), "only the register is printed"; shot("17r_register_print"); page.emulate_media(media="screen")
        page.evaluate("window.dispatchEvent(new Event('afterprint'))"); page.wait_for_selector(".reg-print", state="detached")
        assert page.locator("input.gr-in[aria-invalid=true]").count() == 0
        assert page.locator(".gr-table tbody tr >> nth=1").locator("input[type=checkbox]").is_checked()
        # the final result: the weekly marks averaged (out of 85) + the 15 marks typed by hand
        page.click("a.seg-btn[href='#/results']"); page.wait_for_selector(".gr-table tbody tr")
        page.wait_for_selector(".gr-table tbody tr input[type=text]:not(.gr-in)")          # the results table (the marks table also has text boxes now)
        fin = page.locator(".gr-table tbody tr >> nth=0").locator("input[type=text]:not(.gr-in)")
        fin.fill("20"); page.wait_for_selector("input[aria-invalid=true]", timeout=10000 * SLOW)            # over 15: marked, nothing sent
        fin.fill("١٢"); page.wait_for_selector("text=اتحفظ", timeout=10000 * SLOW)                            # typed with Arabic digits, saved as 12
        page.reload(); page.wait_for_selector(".nav"); page.click(".nav a[data-page=classes]"); page.click("a.seg-btn[href='#/results']"); page.wait_for_selector(".gr-table tbody tr")
        page.wait_for_selector(".gr-table tbody tr input[type=text]:not(.gr-in)")
        assert page.locator(".gr-table tbody tr >> nth=0").locator("input[type=text]:not(.gr-in)").input_value() == "12"
        page.click("a.seg-btn[href='#/grades']"); page.wait_for_selector(".gr-table tbody tr")
        # an extra mark part (a monthly exam) with its own mark
        page.click("button:has-text('خانات الدرجات')"); page.wait_for_selector(".modal")
        page.click(".modal button:has-text('أضف خانة')")
        newrow = page.locator(".modal .row").last.locator("input[type=text]"); newrow.first.fill("امتحان الشهر"); newrow.last.fill("٣٠")          # the mark typed with Arabic digits too
        page.click(".modal button.primary"); page.wait_for_selector(".gr-table th:has-text('امتحان الشهر'):has-text('30')")      # the header is the part's name with «من 30» under it
        # any part can be taken away, even one of the school's five; one that already has marks asks first
        assert page.locator(".gr-table th:has-text('اختبار قصير')").count() == 1
        page.click("button:has-text('خانات الدرجات')"); page.wait_for_selector(".modal")
        page.locator(".modal .row:has-text('اختبار قصير') button:has-text('حذف')").click(); page.click(".modal button.primary")
        page.wait_for_function("""() => [...document.querySelectorAll("button")].some((b) => b.textContent.includes("احذف الخانات")) || ![...document.querySelectorAll(".gr-table th")].some((th) => th.textContent.includes("اختبار قصير"))""")     # the server's answer: it asks first, or the part is already gone
        if page.locator(".modal:has-text('فيها درجات مكتوبة')").count():
            page.click(".modal button:has-text('احذف الخانات')")
        page.wait_for_selector(".gr-table th:has-text('امتحان الشهر'):has-text('30')")
        page.wait_for_function("""() => ![...document.querySelectorAll(".gr-table th")].some((th) => th.textContent.includes("اختبار قصير"))""", timeout=8000 * SLOW)       # the sheet is drawn again after the save
        assert page.locator(".gr-table th:has-text('اختبار قصير')").count() == 0, "a part that was taken away must leave the sheet"
        page.click("a.seg-btn[href='#/results']"); page.wait_for_selector(".gr-table tbody tr")
        page.click("a.seg-btn[href='#/grades']"); page.wait_for_selector(".gr-table tbody tr")
        page.goto(page.url.split("#")[0] + "#/resultsadmin"); page.wait_for_selector(".banner.warn:has-text('للإدارة')")          # no school server here: it says so, nothing breaks
        page.goto(page.url.split("#")[0] + "#/grades"); page.wait_for_selector(".gr-table tbody tr")
        page.wait_for_selector("text=سجّل دخول سيرفر المدرسة")
        page.click("a.seg-btn[href='#/insights']"); page.wait_for_selector(".bar-col"); assert "%" in page.inner_text(".kpi-v >> nth=0"); shot("17t_insights")
        assert page.locator("text=غايب 1 أسابيع").count() == 0 and page.locator(".bar-col").count() >= 1
        # layout: sidebar fills the window height, and every page scrolls inside itself
        page.set_viewport_size({"width": 1280, "height": 500})
        for name in ("today", "classes", "docs", "scheme", "library", "tasks", "settings"):
            page.click(f".nav a[data-page={name}]"); page.wait_for_timeout(500)
            m = page.evaluate("(() => { const m = document.querySelector('.main'), s = document.querySelector('.shell'); m.scrollTop = 0; return {side: s.getBoundingClientRect().height, win: innerHeight, sh: m.scrollHeight, ch: m.clientHeight, doc: document.documentElement.scrollHeight} })()")
            assert abs(m["side"] - m["win"]) < 2, (name, m)
            assert m["doc"] <= m["win"] + 1, (name, m)
            if m["sh"] > m["ch"] + 5:
                page.mouse.move(700, 300); page.mouse.wheel(0, 400); page.wait_for_timeout(250)
                assert page.evaluate("document.querySelector('.main').scrollTop") > 0, name
        page.set_viewport_size({"width": 1280, "height": 860})
        # tour: a picture of every page and tab (Arabic), tall window so nothing is cut
        if os.environ.get("TOUR"):
            TD = Path(os.environ["TOUR"]); TD.mkdir(exist_ok=True, parents=True); page.set_viewport_size({"width": 1280, "height": 1500}); n = [0]
            def snap(name):
                n[0] += 1; page.wait_for_timeout(600); page.screenshot(path=str(TD / f"{n[0]:02d}_{name}.png"))
            go = lambda p_: (page.click(f".nav a[data-page={p_}]"), page.wait_for_timeout(500))
            go("today"); snap("today")
            go("timetable"); snap("timetable")
            go("calendar"); snap("calendar")
            go("tasks"); snap("tasks")
            page.click("a.seg-btn[href='#/reminders']"); snap("tasks_new_reminder")
            go("classes"); page.click("a.seg-btn[href='#/log']"); snap("classes_lesson_log")
            go("docs")
            for tab_ in ("wk", "lp", "quiz", "rv", "sl", "gs", "ct"):
                pick_kind(page, tab_); snap(f"files_{tab_}")
            go("library"); snap("library_files")
            page.wait_for_selector(".fx-lay .fx-g"); page.click(".fx-g >> nth=0"); page.click(".fx-w >> nth=0")
            page.click(".fx-head .btn.primary"); page.wait_for_selector(".fx-tile >> nth=2"); snap("library_add"); page.click(".fx-tile >> nth=1")   # add → link: a link is a file too, with a note and a for-students switch
            page.fill(".modal input[type=url]", "https://www.youtube.com/playlist?list=PL1"); page.fill(".modal input[maxlength='120']", "بلاي ليست"); page.click(".modal footer .btn.primary")
            page.wait_for_selector(".fx-link:has-text('بلاي ليست') .fx-note")
            page.click(".fx-head .btn.primary"); page.click(".fx-tile >> nth=2"); page.fill(".modal textarea", "الكويز الأسبوع الجاي"); page.click(".modal footer .btn.primary")   # add → message
            page.wait_for_selector(".fx-msg:has-text('الكويز الأسبوع الجاي')")
            go("scheme"); page.wait_for_selector(".sw-card"); snap("scheme")
            go("library"); page.wait_for_selector(".banner.info"); snap("library")
            go("docs"); snap("create_hub"); page.click(".opt[data-tool-opt] >> nth=0"); page.wait_for_selector(".tl-form"); snap("tools")
            go("chat"); snap("chat")
            page.click(".chat-tool >> nth=0"); snap("chat_ready_requests")
            go("classes"); snap("classes")
            go("settings")
            for tab_ in ("me", "data", "ai", "rem"):
                page.click(f".seg-btn[data-tab={tab_}]"); snap(f"settings_{tab_}")
            go("help"); snap("help")
            page.set_viewport_size({"width": 1280, "height": 860})
        # help page: the developer's address and the two buttons next to it
        page.click(".nav a[data-page=help]"); page.wait_for_selector(".support")
        assert "belal4278@gmail.com" in page.inner_text(".support") and page.locator(".support .btn").count() == 2
        # the AI ball: a drag moves it and is not a click, the place is remembered, Home puts it back
        page.click(".nav a[data-page=today]"); page.wait_for_selector("#ai-ball"); page.evaluate("localStorage.removeItem('ai-ball-pos')")
        page.reload(); page.wait_for_selector("#ai-ball"); page.wait_for_timeout(400)
        b0 = page.locator("#ai-ball").bounding_box()
        page.mouse.move(b0["x"] + 26, b0["y"] + 26); page.mouse.down(); page.mouse.move(b0["x"] + 226, b0["y"] - 274, steps=8); page.mouse.up(); page.wait_for_timeout(200)
        b1 = page.locator("#ai-ball").bounding_box()
        assert abs(b1["x"] - b0["x"]) > 150 and abs(b1["y"] - b0["y"]) > 150, (b0, b1)
        assert page.evaluate("document.getElementById('ab-panel').hidden"), "a drag must not open the chat"
        page.reload(); page.wait_for_selector("#ai-ball"); page.wait_for_timeout(400)
        b2 = page.locator("#ai-ball").bounding_box(); assert abs(b2["x"] - b1["x"]) < 4 and abs(b2["y"] - b1["y"]) < 4, (b1, b2)
        page.click("#ai-ball"); page.wait_for_timeout(300)
        pb = page.locator("#ab-panel").bounding_box(); bb = page.locator("#ai-ball").bounding_box()
        assert not (pb["x"] < bb["x"] + bb["width"] and bb["x"] < pb["x"] + pb["width"] and pb["y"] < bb["y"] + bb["height"] and bb["y"] < pb["y"] + pb["height"]), "the chat must not cover the ball"
        page.click("#ab-panel >> text=✕") if page.locator("#ab-panel >> text=✕").count() else page.keyboard.press("Escape")
        page.locator("#ai-ball").focus(); page.keyboard.press("Home"); page.wait_for_timeout(200)
        b3 = page.locator("#ai-ball").bounding_box(); assert abs(b3["x"] - b0["x"]) < 4 and abs(b3["y"] - b0["y"]) < 4, (b0, b3)
        # dropdown: the open list is drawn by the program (where the window can) and choosing an item changes the value
        page.click(".nav a[data-page=docs]"); wait_docs(page); pick_kind(page, "wk"); page.wait_for_selector(".pick-row select"); sel = page.locator(".pick-row select").first
        before = sel.evaluate("e => e.value"); sel.click(); page.wait_for_timeout(300)
        if page.evaluate("CSS.supports('appearance','base-select')"):
            assert sel.evaluate("e => e.matches(':open')"), "the list should be open"
            page.keyboard.press("ArrowDown"); page.keyboard.press("Enter"); page.wait_for_timeout(200)
            assert sel.evaluate("e => e.value") != before or sel.evaluate("e => e.options.length") == 1
            sel.select_option(before)   # leave the page as it was
        else:
            page.keyboard.press("Escape")
        # reminders: the test button shows a pop-up
        page.click(".nav a[data-page=settings]"); page.click(".seg-btn[data-tab=rem]"); page.wait_for_selector("text=جرّب تنبيه"); page.click("text=جرّب تنبيه")
        page.wait_for_selector(".reminder"); shot("17c_reminder"); page.click(".reminder >> text=تمام")
        page.click(".nav a[data-page=tasks]"); page.click("a.seg-btn[href='#/reminders']"); page.wait_for_selector(".alarm-add")
        page.fill(".alarm-add input[type=text]", "اطبع الكويز"); assert page.locator(".alarm-add .time12 select").count() == 3  # 12-hour picker, 8:00 AM by default
        page.click(".panel:has(.alarm-add) >> text=إضافة"); page.wait_for_selector("text=اطبع الكويز"); shot("17d_alarms")
        assert "هيرن بعد" in page.locator(".toast").inner_text() or "عدّى" in page.locator(".toast").inner_text()   # says how long until it rings
        page.wait_for_selector(".toast", state="detached", timeout=15000 * SLOW)
        page.click("tr:has-text('اطبع الكويز') button[aria-label='تعديل']"); page.fill(".alarm-add input[type=text]", "اطبع الكويز الثاني"); page.click("text=احفظ التعديل")
        page.wait_for_selector("text=اطبع الكويز الثاني"); page.wait_for_selector(".toast", state="detached", timeout=15000 * SLOW)
        # no name: it says so instead of doing nothing
        page.fill(".alarm-add input[type=text]", ""); page.click(".panel:has(.alarm-add) >> text=إضافة")
        page.wait_for_selector(".toast.warn:has-text('اسم التنبيه')"); assert page.locator(".alarm-add input.bad").count() == 1
        # a one-time reminder in the past is shown as finished (not ticked), apart from the active ones
        page.evaluate("""async () => { const tok = document.querySelector('meta[name=dlis-token]').content;
          const post = (b) => fetch('/api/alarms', { method: 'POST', headers: { 'X-DLIS-Token': tok, 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
          await post({ text: 'تنبيه قديم', time: '08:00', days: [], date: '2020-01-01' });
          await post({ text: 'تنبيه للحذف', time: '08:00', days: [], date: '2099-01-01' }); }""")
        page.reload(); page.wait_for_selector(".alarm-add")
        assert page.locator(".alarm-row.done:has-text('تنبيه قديم')").count() == 1 and page.locator(".alarm-row.done input:checked").count() == 0
        assert page.locator(".alarm-row.on:has-text('تنبيه للحذف')").count() == 1 and page.locator("text=امسح المنتهية").count() == 1
        # deleting the reminder that is open for editing closes the form
        page.click("tr:has-text('تنبيه للحذف') button[aria-label='تعديل']"); page.wait_for_selector(".alarm-form.editing")
        page.click("tr:has-text('تنبيه للحذف') button[aria-label='حذف']"); page.wait_for_selector("tr:has-text('تنبيه للحذف')", state="detached")
        assert page.locator(".alarm-form.editing").count() == 0 and page.input_value(".alarm-add input[type=text]") == ""

        # students: paste a list
        page.click(".nav a[data-page=classes]"); page.wait_for_selector(".students:visible, .banner.info:visible")      # the «no students» banner is always in the page and hidden once names exist
        page.click("text=لصق أو استيراد قائمة"); page.fill(".modal textarea", "الاسم\n1. أحمد علي\n2. سارة محمد\n3. أحمد علي\nOmar Hany")
        page.wait_for_selector(".banner.ok"); shot("10_import"); page.click(".modal footer .btn.primary")
        page.wait_for_selector(".students li"); assert page.locator(".students li").count() == 17, page.locator(".students li").count()  # 14 built-in KG1 A + 3 pasted
        page.wait_for_selector("text=تم الحفظ"); shot("11_students")
        # reload: data persists and the app opens straight to the shell
        page.goto(url); page.wait_for_selector(".shell"); page.click(".nav a[data-page=classes]"); page.wait_for_selector(".students li")
        try:
            page.wait_for_function("document.querySelectorAll('.students li').length === 17", timeout=30000 * SLOW)
        except Exception:
            # a rare slow-machine failure: say what the screen and the server hold, so the next one explains itself
            seen = page.evaluate("""async () => { const tok = document.querySelector('meta[name=dlis-token]').content;
              const get = async (p) => (await fetch(p, { headers: { 'X-DLIS-Token': tok } })).json();
              const st = await get('/api/structure'); const rooms = [];
              for (const r of st.rooms.slice(0, 4)) rooms.push([r.id, r.student_count, (await get('/api/rooms/' + r.id + '/students')).names?.length]);
              return { shown: document.querySelectorAll('.students li').length, hash: location.hash, head: document.querySelector('.detail h2, .detail h3')?.textContent, rooms }; }""")
            why_stuck(page)   # while the browser is still open: what is it waiting for?
            raise AssertionError(f"students after reload: {seen}") from None
        assert page.locator(".students li").count() == 17, page.locator(".students li").count()
        # finding a student: the box on the Classes page (Arabic spelling, then English), and Ctrl+K; each opens the class with that row lit up
        page.fill(".stu-find-input", "سارة"); page.wait_for_selector(".stu-hit")
        page.click(".stu-hit:has-text('سارة محمد')"); page.wait_for_selector(".students li.hit")
        assert page.locator(".students li.hit input >> nth=0").input_value() == "سارة محمد", "the lit row is not the student that was picked"
        assert page.locator(".students li.hit").count() == 1
        page.fill(".stu-find-input", "omar hany"); page.wait_for_selector(".stu-hit"); page.keyboard.press("Enter"); page.wait_for_selector(".students li.hit")
        page.fill(".stu-find-input", "zzzzqq"); page.wait_for_selector(".stu-found .quick-none"); page.fill(".stu-find-input", "")
        page.keyboard.press("Control+k"); page.wait_for_selector(".quick-input"); page.fill(".quick-input", "احمد علي")
        page.wait_for_selector(".quick-item:has-text('أحمد علي')"); page.keyboard.press("Enter")
        page.wait_for_selector(".students li.hit"); assert page.locator(".quick-input").count() == 0
        assert page.evaluate("getComputedStyle(document.querySelector('.students li.hit')).backgroundColor") != "rgba(0, 0, 0, 0)", "the found row is not tinted"
        shot("19_find_student")
        # a slow Today must not paint over the page opened right after the app starts (once the menu said Classes and the screen showed Today)
        late = ctx.new_page(); late.route("**/api/today*", lambda r: (time.sleep(1.5), r.continue_()))
        late.goto(url); late.wait_for_selector(".shell"); late.evaluate("location.hash='#/classes'")
        late.wait_for_selector(".students li"); late.wait_for_timeout(2500)
        assert late.locator(".students li").count() >= 1 and late.evaluate("location.hash") == "#/classes", "the page opened last was painted over"
        late.close()
        # a newer version: a clear notice opens with the program, «Update now» downloads and installs from inside it, «Later» hides it
        up = ctx.new_page(); calls = []
        up.route("**/api/update", lambda r: r.fulfill(json={"available": True, "enabled": True, "version": "9.9.9", "url": "https://x.test/r", "notes": "", "install": True}))
        up.route("**/api/update/install", lambda r: (calls.append("install"), r.fulfill(json={"ok": True}))[1])
        up.route("**/api/update/progress", lambda r: r.fulfill(json={"state": "ready", "done": 1, "total": 1, "error": ""}))
        up.route("**/api/update/launch", lambda r: (calls.append("launch"), r.fulfill(json={"quits": True}))[1])
        up.route("**/api/update/dismiss", lambda r: (calls.append("dismiss"), r.fulfill(json={"ok": True}))[1])
        up.goto(url); up.wait_for_selector(".notice.update-now")
        assert "9.9.9" in up.text_content(".notice.update-now b") and up.locator(".update-now .btn.primary").text_content().strip() == "حدّث دلوقتي", "the notice and its button"
        up.screenshot(path=os.path.join(os.environ.get("SHOTS", "/tmp/shots"), "19a_update_notice.png"))
        up.click(".update-now .btn.primary"); up.wait_for_timeout(1800)
        assert calls == ["install", "launch"], calls
        up.unroute("**/api/update/install"); up.unroute("**/api/update/launch")
        up.route("**/api/update/install", lambda r: r.fulfill(status=502, json={"code": "update_download_failed", "message": "x"}))
        up.reload(); up.wait_for_selector(".notice.update-now"); up.click(".update-now .btn.primary")
        up.wait_for_selector(".update-now button:has-text('صفحة التحميل'):visible")
        up.click(".update-now button:has-text('بعدين')"); up.wait_for_timeout(300)
        assert up.locator(".notice.update-now").count() == 0 and calls[-1] == "dismiss", "Later hides it"
        up.close()
        # animations: the ring around the time left is drawn, and "Animations: Off" in Settings stops all movement (and is remembered)
        mp = ctx.new_page(); mp.goto(url); mp.wait_for_selector(".shell"); mp.wait_for_selector(".slot")
        if mp.locator(".slot[data-state=now] .cd").count():
            assert mp.evaluate("document.querySelector('.slot[data-state=now] .cd').style.getPropertyValue('--left')") != "", "the ring around the time left must be drawn"
        mp.evaluate("location.hash='#/settings'"); mp.wait_for_selector(".panel h3")
        head = mp.locator(".panel h3", has_text=re.compile("Animations|الحركة")).first
        head.wait_for(); head.locator("xpath=..").locator(".chip").nth(1).click()
        assert mp.evaluate("document.documentElement.classList.contains('still')"), "turning animations off must stop all movement"
        mp.reload(); mp.wait_for_selector(".shell")
        assert mp.evaluate("document.documentElement.classList.contains('still')"), "the choice must be remembered"
        assert mp.evaluate("[...document.querySelectorAll('.tab, .chip, .btn')].every((e) => getComputedStyle(e).transitionDuration.split(',').every((d) => parseFloat(d) === 0))"), "no transition may run when animations are off"
        mp.evaluate("location.hash='#/settings'"); mp.wait_for_selector(".panel h3")
        head = mp.locator(".panel h3", has_text=re.compile("Animations|الحركة")).first; head.locator("xpath=..").locator(".chip").nth(0).click()
        assert not mp.evaluate("document.documentElement.classList.contains('still')")
        mp.close()
        # the page's security policy (only our own files may run or load) must not break any page: open them all with the policy in force
        strict = b.new_context(viewport={"width": 1280, "height": 860}); strict.add_cookies(ctx.cookies()); sp = strict.new_page(); csp_errors = []
        sp.on("console", lambda m: csp_errors.append(m.text) if ("Content Security Policy" in m.text or "Refused to" in m.text) else None)
        sp.on("pageerror", lambda e: csp_errors.append(str(e)))
        sp.goto(url); sp.wait_for_selector(".shell")
        for pid in re.findall(r'\{ id: "(\w+)"[^}]*load:', (ROOT / "app/web/js/main.js").read_text(encoding="utf-8")):
            sp.goto(f"{url}#/{pid}"); sp.wait_for_timeout(400)
        assert not csp_errors, f"the security policy blocked something: {csp_errors[:3]}"
        strict.close()
        # english + unsaved-changes guard
        page.click(".nav a[data-page=settings]"); page.click(".seg-btn[data-tab=me]"); page.wait_for_selector("button[lang=en]"); page.click("button[lang=en]")
        page.wait_for_selector(".tab:has-text('My day')"); assert page.evaluate("document.documentElement.dir") == "ltr"
        page.click(".nav a[data-page=timetable]"); page.wait_for_selector("table.grid")
        page.locator("table.grid tbody select").nth(2).select_option(index=1)
        page.click(".nav a[data-page=today]"); page.wait_for_selector(".overlay"); shot("12_unsaved_guard")
        page.click(".modal footer .btn >> nth=0")  # cancel -> stay
        assert page.locator("table.grid").count() == 1
        page.click("text=Save"); page.wait_for_selector(".toast.ok")
        for name, sel in (("today", ".week-badge"), ("classes", ".split"), ("calendar", ".wk-line")):
            page.click(f".nav a[data-page={name}]"); page.wait_for_selector(sel); page.wait_for_timeout(250); shot(f"13_{name}_en")
        if os.environ.get("SWEEP"):  # English layout check: report anything that sticks out of its box
            JS = """() => { const out = []; for (const el of document.querySelectorAll('#main *, .nav *')) {
              const r = el.getBoundingClientRect(); if (!r.width || !r.height) continue; const cs = getComputedStyle(el);
              const p = el.parentElement; if (!p) continue; const pr = p.getBoundingClientRect(); const pcs = getComputedStyle(p);
              const clipped = el.scrollWidth > el.clientWidth + 2 && cs.overflowX === 'visible' && el.children.length === 0 && !(el instanceof SVGElement) && el.textContent.trim().length > 0;
              const outside = (r.right > pr.right + 2 || r.left < pr.left - 2) && pcs.overflowX === 'visible' && cs.position !== 'absolute' && cs.position !== 'fixed' && pr.width > 0;
              if (clipped || outside) out.push((el.tagName + '.' + el.className).slice(0, 50) + ' | ' + el.textContent.trim().slice(0, 40) + ' | ' + Math.round(r.width) + ' vs ' + Math.round(pr.width) + ' in ' + p.tagName + '.' + p.className + ' ws=' + pcs.whiteSpace + ' disp=' + pcs.display + ' kids=' + [...p.children].map(k => Math.round(k.getBoundingClientRect().width) + '@' + Math.round(k.getBoundingClientRect().left)).join(',') + ' td@' + Math.round(pr.left) + ' pad=' + pcs.paddingLeft + '/' + pcs.paddingRight + ' minw=' + pcs.minWidth); }
              return out.slice(0, 12); }"""
            for route in ("today", "timetable", "calendar", "tasks", "docs", "scheme", "tools", "library", "chat", "classes", "log", "progress", "settings", "help"):
                page.evaluate(f"location.hash = '#/{route}'"); page.wait_for_timeout(700)
                for r in page.evaluate(JS): print("SWEEP", route, "->", r)
                shot(f"14_{route}_en")
        # reminder timing (fake clock, Monday): lesson at 13:40 -> reminder at 13:31; lesson at 11:35 right after the break duty -> none
        import datetime as _dt
        mon = _dt.date(2026, 10, 28); mon -= _dt.timedelta(days=(mon.weekday() - 0) % 7)
        def at(h, m, day=None):
            day = day or mon
            pg = _open_group(ctx.new_page()); pg.clock.install(time=_dt.datetime(day.year, day.month, day.day, h, m, 0)); pg.goto(url)
            pg.wait_for_selector(".shell"); pg.clock.run_for(5000); pg.wait_for_timeout(1500); pg.clock.run_for(25000); pg.wait_for_timeout(1500); return pg
        pg = at(13, 31); assert pg.locator(".reminder").count() >= 1, "expected a reminder before the 13:40 lesson"; assert pg.locator(".reminder:has-text('Prayer')").count() == 1, "expected the prayer-break reminder"; pg.close()
        pg = at(13, 45); pg.click(".nav a[data-page=today]"); pg.wait_for_selector(".slot[data-state=now]"); pg.screenshot(path=str(SHOTS / "08b_today_now.png")); pg.close()
        pg = at(8, 1, _dt.date(2026, 10, 28)); assert pg.locator(".reminder:has-text('اطبع الكويز')").count() == 1, "own reminder should pop up"; pg.close()
        pg = at(13, 5, _dt.date(2026, 11, 1)); assert pg.locator(".reminder:has-text('Cultural Diversity')").count() == 1, "the day before an event a reminder should pop up"; pg.close()
        pg = at(11, 0, _dt.date(2026, 11, 1)); assert pg.locator(".reminder:has-text('Cultural Diversity')").count() == 0, "not before the chosen time"; pg.close()
        pg = at(19, 5, _dt.date(2026, 11, 1)); assert pg.locator(".reminder:has-text('Tomorrow you have')").count() == 1, ("the evening before a school day: prepare-tomorrow alert", pg.evaluate("fetch('/api/tomorrow?date=2026-11-01').then(r => r.text())"), pg.locator(".reminder").all_inner_texts()); shot_ = pg.screenshot(path=str(SHOTS / "08c_tomorrow.png")); pg.close()
        pg = at(18, 0, _dt.date(2026, 11, 1)); assert pg.locator(".reminder:has-text('Tomorrow you have')").count() == 0, "not before the evening time"; pg.close()
        pg = at(11, 27); assert pg.locator(".reminder").count() == 0, "no reminder when coming straight from another duty"; pg.close()
        pg = at(9, 0, _dt.date(2026, 10, 6)); pg.click(".nav a[data-page=today]"); pg.wait_for_selector(".banner.holiday")
        assert pg.locator("text=/No school on this day/i").count() == 1, ("a holiday says it once, in the banner", pg.inner_text(".main, main")[:400]); pg.close()
        # phone width
        page.set_viewport_size({"width": 400, "height": 800}); page.click(".nav a[data-page=today]"); page.wait_for_timeout(300); shot("14_phone")
        overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
        print("horizontal overflow on phone width:", overflow)
        b.close()
except Exception:
    try:
        why_stuck(page)
    except Exception as e:
        print('no diagnostics:', e)
    raise
finally:
    proc.terminate()
print("data files:", sorted(x.name for x in data.glob("*")))
print("\n".join(errors) or "no console errors")
