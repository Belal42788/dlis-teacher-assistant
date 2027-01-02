"""Opens the family portal in a real browser against a fake Supabase and checks both kinds of account:
a parent (sign up with a code, children, grades, files by week, week plan, announcements, messages) and a student (sees the same, talks as the student)."""
import functools, http.server, json, os, re, struct, tempfile, threading, urllib.parse, zlib
from page_watch import T0, watch
from playwright.sync_api import sync_playwright

SHOTS = os.environ.get("SHOTS", "")
PARENT, STUDENT, TEACHER = "u-parent", "u-student", "u-teacher"
ROLE = {"v": "parent"}
# the labels the class was published with: they differ from the school's scale of today (below), and the family must see the published ones
PUBLISHED = [{"min": 80, "ar": "ممتاز", "en": "Excellent"}, {"min": 0, "ar": "مقبول", "en": "Fair"}]
DB = {
    "students": [{"code": "s1", "class_id": "g4-a", "grade_id": "g4", "display_name": "علي حسن محمد إبراهيم السيد", "display_name_en": "Ali Hassan Mohamed Ibrahim El-Sayed"}],
    "grades": [{"trimester": 0, "week": w, "subject": "ICT", "item": it, "score": sc, "max_score": mx} for w, rows in ((8, (("Behavior", 5, 5), ("Homework", 4, 5), ("Quiz", 17, 20), ("participation_score", 3, 5), ("Total", 26, 30))), (7, (("Behavior", 5, 5), ("Homework", 5, 5), ("Total", 10, 10)))) for it, sc, mx in rows]
              + [{"trimester": 0, "week": 8, "subject": "Math", "item": "Total", "score": 9, "max_score": 10}],
    "results": [{"trimester": 0, "subject": "ICT", "avg_score": 70.5, "final_score": 12, "released_scale": PUBLISHED}, {"trimester": 0, "subject": "Math", "avg_score": 60, "final_score": None, "released_scale": PUBLISHED},
                {"trimester": 0, "subject": "Art", "avg_score": 27, "final_score": 20, "avg_max": 30, "final_max": 30, "released_scale": PUBLISHED}],
    "school_settings": [{"key": "grade_scale", "value": [{"min": 90, "ar": "امتياز", "en": "Outstanding"}, {"min": 75, "ar": "جيد جدًا", "en": "Very good"}, {"min": 0, "ar": "مقبول", "en": "Fair"}]}],
    "publications": [
        {"id": "p1", "kind": "link", "title": "Video lesson", "url": "https://youtu.be/x", "file_path": "", "created_at": "2026-11-28T08:00:00Z", "note": "Watch before class", "trimester": 0, "week": 8, "body": ""},
        {"id": "p2", "kind": "presentation", "title": "Fractions slides", "url": "", "file_path": "t1/fractions.pptx", "created_at": "2026-10-29T08:00:00Z", "note": "", "trimester": 0, "week": 8, "body": ""},
        {"id": "p3", "kind": "quiz", "title": "Quiz 3", "url": "", "file_path": "t1/q3.pdf", "created_at": "2026-10-20T08:00:00Z", "note": "", "trimester": 0, "week": 6, "body": ""},
        {"id": "p4", "kind": "other", "title": "Term books list", "url": "https://x.org/books", "file_path": "", "created_at": "2026-09-01T08:00:00Z", "note": "", "trimester": None, "week": None, "body": ""}],
    "week_plans": [{"trimester": 0, "week": 8, "subject": "ICT", "homework": ["Page 12", "Exercise 4"], "material": [{"title": "Site", "url": "https://x.org"}], "quiz_alerts": ["Quiz on Sunday"]}],
    "announcements": [{"title": "School trip", "body": "Bring food", "title_en": "School trip", "body_en": "Bring food", "starts_on": "2026-11-28", "image_path": "", "image_path_en": "", "created_at": "2026-11-28T07:00:00Z"},
                      {"title": "يوم الرياضة", "body": "الخميس", "title_en": "Sports day", "body_en": "On Thursday", "starts_on": "2026-11-20", "image_path": "", "image_path_en": "", "created_at": "2026-11-20T07:00:00Z"}],
    "teacher_classes": [{"teacher_id": TEACHER, "subject": "ICT", "teacher_name": "Mr Ahmed"}, {"teacher_id": "u-t2", "subject": "Math", "teacher_name": "Ms Mona"}],
    "class_timetable": [{"day": d, "period": pe, "subject": sb, "teacher": tc, "start_time": a, "end_time": e} for d, pe, sb, tc, a, e in (
        ("Sunday", "1", "Math", "Mr Ahmed", "08:15", "08:55"), ("Sunday", "2", "English", "", "08:55", "09:35"),
        ("Monday", "1", "Arabic", "", "08:15", "08:55"), ("Monday", "3", "Science", "Ms Mona", "09:35", "10:15"), ("Monday", "5", "ICT", "Mr Ahmed", "11:35", "12:15"))],
    "lesson_changes": [{"day": "2026-11-29", "period": "1", "kind": "cancelled", "from_period": "", "subject": "", "teacher_name": "", "note": ""},
                       {"day": "2026-11-29", "period": "2", "kind": "moved", "from_period": "1", "subject": "Math", "teacher_name": "Mr Ahmed", "note": ""},
                       {"day": "2026-11-29", "period": "3", "kind": "cover", "from_period": "", "subject": "ICT", "teacher_name": "Mr Ahmed", "note": "for Ms Mona"}],
    "substitutions": [{"day": "2026-11-29", "period": "3", "subject": "Physics", "sub_name": "Ms Mona"}],      # a family never reads it (and a teacher's own cover row is filtered out too): a cover lesson looks like any other
    "threads": [{"id": "th1", "kind": "parent_teacher", "teacher_id": TEACHER, "student_code": "s1", "last_at": "2026-11-20T10:00:00Z"}],
    "messages": [{"id": "m1", "thread_id": "th1", "sender_id": TEACHER, "sender_role": "teacher", "sender_name": "Mr Ahmed", "body": "Ali did well today", "created_at": "2026-11-20T10:00:00Z"}],
    "thread_reads": [],
}
ROT = {"on": False, "valid": set(), "n": 0}      # a server that gives a new refresh token each time and refuses a spent one, like Supabase
DB.setdefault("leave_requests", [])
DB.setdefault("applications", [])
BUSY = {"v": False}
LOSE = {"on": True}
WEEK = {"old": False}
PRES = {"shown": False, "other": True}          # «online now»: my own choice, and whether the other side is online
NOSUP = {"v": False}            # a school server that has not had part 38: no «support» column on applications
NOCOLS = {"v": False}          # a school server that has not had the newest schema: it does not know the file columns of a message
TDB = {"pubs": [], "links": [], "refuse": False, "refuse_thread": False, "uploads": [], "removed": [], "chat": {}}        # what a teacher adds from the phone
seen = []
def png_file(w, h_):          # a plain picture of the size asked for (a camera picture is large)
    row = b"\x00" + b"\x40\x80\xc0" * w
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h_, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * h_)) + chunk(b"IEND", b"")
def temp_file(name, data):
    d = tempfile.mkdtemp(); p = os.path.join(d, name); open(p, "wb").write(data); return p
UID = lambda: {"parent": PARENT, "student": STUDENT}.get(ROLE["v"], TEACHER)

class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, out, code=200):
        raw = json.dumps(out).encode(); self.send_response(code)
        for k, v in {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "*", "Content-Type": "application/json", "Content-Length": str(len(raw))}.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(raw)
    def do_OPTIONS(self): self._send({})
    def do_PUT(self):
        n = int(self.headers.get("Content-Length", 0)); body = json.loads(self.rfile.read(n) or b"{}"); seen.append(("PUT", self.path, body)); self._send({"id": UID()})
    def do_GET(self):
        seen.append(("GET", self.path)); url = urllib.parse.urlparse(self.path)
        if "/storage/v1/object/authenticated/chat/" in url.path:          # a file of a conversation: only with the sign-in
            got = TDB["chat"].get(urllib.parse.unquote(url.path.split("/object/authenticated/chat/")[1]))
            if not got or not self.headers.get("Authorization"): return self._send({}, 404)
            self.send_response(200)
            for k, v in {"Access-Control-Allow-Origin": "*", "Content-Type": got[0], "Content-Length": str(len(got[1]))}.items(): self.send_header(k, v)
            self.end_headers(); self.wfile.write(got[1]); return
        if "/rest/v1/" not in url.path: return self._send({}, 404)          # a picture from storage
        name = url.path.split("/rest/v1/")[1]; qs = urllib.parse.parse_qs(url.query)
        if name == "messages" and NOCOLS["v"] and "attachment_path" in url.query: return self._send({"code": "42703", "message": "column messages.attachment_path does not exist"}, 400)
        if name == "public_news":
            return self._send([r for r in DB.get("public_news", [])][:3])
        if name == "profiles": return self._send([{"role": ROLE["v"]}])
        if name == "parent_students": return self._send([{"student_code": "s1"}] if ROLE["v"] == "parent" and not ROLE.get("nokids") else [])
        if name == "student_accounts": return self._send([{"student_code": "s1"}] if ROLE["v"] == "student" else [])
        if name == "publications" and ROLE["v"] == "teacher":          # a teacher reads only his own rows of the class
            return self._send([r for r in TDB["pubs"] if f"eq.{r['class_id']}" == qs.get("class_id", [""])[0] and f"eq.{TEACHER}" == qs.get("teacher_id", [""])[0]])
        rows = list(DB.get(name, []))
        for col in ("thread_id", "student_code", "id", "class_id", "kind", "teacher_id", "code", "trimester", "week", "key", "subject", "created_by"):
            if col in qs and qs[col][0].startswith("eq."): rows = [r for r in rows if col not in r or str(r.get(col)) == qs[col][0][3:]]
            elif col in qs and qs[col][0].startswith("in."): rows = [r for r in rows if col not in r or r.get(col) in qs[col][0][4:-1].split(",")]
        if "created_at" in qs and qs["created_at"][0].startswith("gt."): rows = [r for r in rows if r["created_at"] > qs["created_at"][0][3:]]
        if "offset" in qs: rows = rows[int(qs["offset"][0]):int(qs["offset"][0]) + min(int(qs.get("limit", ["1000"])[0]), 1000)]       # the server answers 1000 rows at most
        if name == "messages": rows.sort(key=lambda r: r["created_at"], reverse="order=created_at.desc" in url.query)
        if name == "messages" and NOCOLS["v"]: rows = [{k: v for k, v in r.items() if not k.startswith("attachment_")} for r in rows]       # an old server has no such columns
        self._send(rows)
    def do_PATCH(self):
        n = int(self.headers.get("Content-Length", 0)); body = json.loads(self.rfile.read(n) or b"{}"); seen.append(("PATCH", self.path, body))
        rid = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0][3:]
        for r in TDB["pubs"]:
            if r["id"] == rid: r.update(body)
        self._send([])
    def do_DELETE(self):
        seen.append(("DELETE", self.path)); url = urllib.parse.urlparse(self.path)
        if url.path == "/rest/v1/announcements":          # a teacher deletes his own announcement
            DB["announcements"][:] = [r for r in DB["announcements"] if r.get("id") != urllib.parse.parse_qs(url.query)["id"][0][3:]]; return self._send([])
        if url.path == "/rest/v1/leave_requests":          # he takes back his request that still waits
            f = {k: v[0][3:] for k, v in urllib.parse.parse_qs(url.query).items()}
            DB["leave_requests"][:] = [r for r in DB["leave_requests"] if not all(str(r.get(k)) == v for k, v in f.items())]; return self._send([])
        if url.path == "/rest/v1/grades":          # a teacher clears a box: the row of that student, week, subject and item goes
            f = {k: v[0][3:] for k, v in urllib.parse.parse_qs(url.query).items()}
            DB["grades"][:] = [r for r in DB["grades"] if not all(str(r.get(k)) == v for k, v in f.items())]; return self._send([])
        if "/storage/v1/object/" in url.path: TDB["removed"].append(urllib.parse.unquote(url.path.split("/object/files/")[1])); return self._send({})
        rid = urllib.parse.parse_qs(url.query).get("id", [""])[0][3:]; TDB["pubs"][:] = [r for r in TDB["pubs"] if r["id"] != rid]; self._send([])
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); raw_body = self.rfile.read(n)
        if "/storage/v1/object/chat/" in self.path:
            seen.append(("UPLOAD", self.path, len(raw_body), self.headers.get("Content-Type")))
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            TDB["chat"][urllib.parse.unquote(self.path.split("/object/chat/")[1])] = (self.headers.get("Content-Type"), raw_body); return self._send({"Key": "chat/x"})
        if "/storage/v1/object/files/" in self.path:
            seen.append(("UPLOAD", self.path, len(raw_body), self.headers.get("Content-Type")))
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            TDB["uploads"].append(urllib.parse.unquote(self.path.split("/object/files/")[1])); return self._send({"Key": "files/x"})
        body = json.loads(raw_body or b"{}"); seen.append(("POST", self.path, body))
        if self.path.startswith("/rest/v1/teacher_classes"): TDB["links"].append(body); return self._send([], 201)
        if self.path.startswith("/rest/v1/applications"):          # the school page: nobody signed in, the server only adds the row
            if BUSY["v"]: return self._send({"code": "54000", "message": "too many applications"}, 429)
            if NOSUP["v"] and "support" in body: return self._send({"code": "PGRST204", "message": "Could not find the 'support' column of 'applications'"}, 400)
            DB["applications"].append(body); return self._send([], 201)
        if self.path.startswith("/rest/v1/leave_requests") and ROLE["v"] == "teacher":          # the server makes the id, the name and the status
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            DB["leave_requests"].append({**body, "id": f"l{len(DB['leave_requests']) + 1}", "status": "pending", "answer": "", "at": "2026-11-30T10:00:00Z"}); return self._send([], 201)
        if self.path.startswith("/rest/v1/announcements") and ROLE["v"] == "teacher":
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            if any(r.get("id") == body["id"] for r in DB["announcements"]): return self._send({"message": "duplicate key"}, 409)
            DB["announcements"].append({**body, "created_by": TEACHER, "created_at": "2026-11-30T10:00:00Z", "starts_on": "2026-11-30"}); return self._send([], 201)
        if self.path.startswith("/rest/v1/week_plans") and ROLE["v"] == "teacher":          # merge-duplicates on (class, term, week, subject)
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            for row in body:
                same = lambda r: all(r.get(k) == row[k] for k in ("class_id", "trimester", "week", "subject"))
                DB["week_plans"][:] = [r for r in DB["week_plans"] if not same(r)] + [row]
            return self._send([], 201)
        if self.path.startswith("/rest/v1/grades") and ROLE["v"] == "teacher":          # merge-duplicates on (student, term, week, subject, item)
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            for row in body:
                same = lambda r: all(r.get(k) == row[k] for k in ("student_code", "trimester", "week", "subject", "item"))
                DB["grades"][:] = [r for r in DB["grades"] if not same(r)] + [row]
            return self._send([], 201)
        if self.path.startswith("/rest/v1/publications") and ROLE["v"] == "teacher":
            if TDB["refuse"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            if all(r["id"] != body["id"] for r in TDB["pubs"]): TDB["pubs"].append({"created_at": "2026-11-30T09:00:00Z", **body})
            return self._send([], 201)
        if ROT["on"] and "grant_type=refresh_token" in self.path:
            if body.get("refresh_token") not in ROT["valid"]: return self._send({"error_code": "refresh_token_already_used", "msg": "spent"}, 400)
            ROT["valid"].discard(body["refresh_token"]); ROT["n"] += 1; ROT["valid"].add(f"RT{ROT['n']}")
            return self._send({"access_token": "e30." + __import__("base64").urlsafe_b64encode(json.dumps({"sub": UID()}).encode()).decode().rstrip("=") + ".x", "refresh_token": f"RT{ROT['n']}", "expires_in": 3600, "user": {"email": "p@x.com"}})
        if "/auth/v1/signup" in self.path or "grant_type" in self.path: return self._send({"access_token": "e30." + __import__("base64").urlsafe_b64encode(json.dumps({"sub": UID()}).encode()).decode().rstrip("=") + ".x", "refresh_token": "RT", "expires_in": 3600, "user": {"email": "p@x.com"}})
        if "/rpc/presence_ping" in self.path:
            if body.get("p_shown") is not None: PRES["shown"] = bool(body["p_shown"])
            return self._send(PRES["shown"])
        if "/rpc/other_side_online" in self.path: return self._send(PRES["shown"] and PRES["other"])
        if "/rpc/my_week" in self.path:
            if WEEK["old"]: return self._send({"message": "Could not find the function"}, 404)
            return self._send({"name": "Mr Ahmed", "lessons": [
                {"day": "Sunday", "period": "1", "class_id": "g4-a", "subject": "Math", "start": "08:15", "end": "08:55"},
                {"day": "Monday", "period": "1", "class_id": "g5-b", "subject": "Science", "start": "08:15", "end": "08:55"},
                {"day": "Monday", "period": "3", "class_id": "kg1-a", "subject": "Art", "start": "09:35", "end": "10:15"},
                {"day": "Tuesday", "period": "5", "class_id": "g4-a", "subject": "Math", "start": "11:20", "end": "12:00"}],
                "cover": [{"day": "2026-11-30", "period": "5", "class_id": "g4-a", "subject": "Geography", "absent": "Ms Mona"}]})
        if "/rpc/my_past_results" in self.path: return self._send([{"year_label": "2025-2026", "trimester": 2, "subject": "ICT", "avg_score": 80, "final_score": 10, "avg_max": 85, "final_max": 15}] if body.get("p_student") == "s1" else [])
        if "/rpc/claim_student" in self.path: return self._send("!expired" if body.get("p_code") == "OLD-00000" else "!locked" if body.get("p_code") == "LOCK-0000" else "!bad" if body.get("p_code") == "WRONG-000" else "s1")
        if "/storage/v1/object/sign/" in self.path: return self._send({"signedURL": "/object/sign/files/x?token=1"})
        if "/rest/v1/threads" in self.path:
            if TDB["refuse_thread"]: return self._send({"message": "new row violates row-level security policy"}, 403)
            row = {"id": "th-new", "kind": body["kind"], "teacher_id": body["teacher_id"], "student_code": body["student_code"], "last_at": "2026-11-24T09:00:00Z"}; DB["threads"].append(row); return self._send([row], 201)
        if "/rest/v1/messages" in self.path:
            if body.get("id") and any(m["id"] == body["id"] for m in DB["messages"]): return self._send({"code": "23505", "message": "duplicate key"}, 409)      # the same message id twice
            row = {"id": body.get("id") or f"m{len(DB['messages']) + 1}", "thread_id": body["thread_id"], "sender_id": UID(), "sender_role": ROLE["v"], "sender_name": "", "body": body["body"], "created_at": "2026-11-24T09:05:00Z"}
            if not body["body"] and not body.get("attachment_path"): return self._send({"message": "violates check constraint"}, 400)
            if body.get("attachment_path"): row.update(attachment_path=body["attachment_path"], attachment_name=body.get("attachment_name", ""))
            DB["messages"].append(row)
            if body["body"] == "Lost answer" and LOSE["on"]: LOSE["on"] = False; return self._send({"message": "gateway"}, 500)       # it arrived, but the answer never did
            return self._send([row], 201)
        if "/rest/v1/thread_reads" in self.path and ROLE["v"] == "teacher":
            DB["thread_reads"].append({"thread_id": body["thread_id"], "read_at": "2026-11-30T10:00:00Z"}); return self._send({}, 201)         # the teacher's read marks are kept, so the unread number goes away
        if "/rest/v1/thread_reads" in self.path or "/rest/v1/message_reports" in self.path: return self._send({}, 201)
        self._send({})

# A browser opens spare connections to a server before it needs them and leaves them idle. A server that serves one connection at a time waits on the first idle one (for the request line that never
# comes) and every real request behind it hangs: on a slow runner (Windows) the sign-in page never drew. So every connection has its own thread, and only the work on a request (it reads and
# changes the shared test data) is done one at a time.
_ONE_AT_A_TIME = threading.Lock()
def _locked(fn):
    def run(self):
        with _ONE_AT_A_TIME:
            return fn(self)
    return run
for _name in [n for n in vars(Fake) if n.startswith("do_")]:
    setattr(Fake, _name, _locked(getattr(Fake, _name)))
class _FakeServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
fake = _FakeServer(("127.0.0.1", 0), Fake); threading.Thread(target=fake.serve_forever, daemon=True).start()
site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory="portal"))
site.RequestHandlerClass.log_message = lambda *a: None
threading.Thread(target=site.serve_forever, daemon=True).start()

def shot(pg, name):
    if SHOTS: os.makedirs(SHOTS, exist_ok=True); pg.screenshot(path=f"{SHOTS}/{name}.png")

def fresh(b, width, landing=False):
    # the first screen of a visitor without a session is the school's public page; every flow below starts from the family sign-in (#login) unless it is testing the public page itself
    ctx = b.new_context(viewport={"width": width, "height": 860}, device_scale_factor=1); ctx.clock.set_fixed_time("2026-11-30T10:00:00"); pg = ctx.new_page(); errs = []
    ctx.add_init_script("new MutationObserver(() => { if (document.querySelector('.lp_root')) window.__lp = 1; }).observe(document, {childList: true, subtree: true});")
    watch(pg, errs, ignore=("Failed to load resource",))
    pg.route("**/config.js", lambda r: r.fulfill(body=f'window.PORTAL={{url:"http://127.0.0.1:{fake.server_port}",key:"K"}};', content_type="text/javascript"))
    pg.goto(f"http://127.0.0.1:{site.server_port}/index.html" + ("" if landing else "#login")); return pg, errs

def nav(pg, tab): pg.click(f".tabs >> text={tab}")
def sub(pg, name): pg.click(f".sub >> text={name}")

with sync_playwright() as p:
    b = p.chromium.launch()
    # ------------------------------------------------ a parent, on a computer
    ROLE["v"] = "parent"; pg, errs = fresh(b, 1280)
    shot(pg, "01-login")
    pg.click("text=أول مرة"); pg.fill("input[type=email]", "p@x.com"); pg.fill("input[type=password]", "password1"); pg.fill("#cd", "K7M2-9QX4"); pg.click("button[type=submit]")
    pg.wait_for_selector(".hero h1"); assert pg.is_visible(".top img[src='img/logo-mark.png']"), "logo missing"
    assert any(s[0] == "POST" and "claim_student" in s[1] and s[2] == {"p_code": "K7M2-9QX4", "p_as": "parent"} for s in seen), seen
    assert pg.inner_text(".pill.who b").strip() == "ولي الأمر", "the account must say it is a parent"
    shot(pg, "02-home")
    assert pg.inner_text(".pill.who").replace("\n", " ").strip() == "ولي الأمر · علي حسن محمد", "role and short name in one box: " + pg.inner_text(".pill.who")
    assert not pg.is_visible("text=السيد"), "the whole long name must not be shown in the small places"
    pg.wait_for_selector(".tabs [data-n=study]:not([hidden])"); assert pg.inner_text(".tabs [data-n=study]").strip() == "1", "the Study tab must say one new file"
    assert pg.is_visible(".card:has(h2:has-text('قريبًا في المدرسة'))"), "the home page must show what is coming up at school"
    nav(pg, "الدراسة"); pg.wait_for_selector("text=Page 12"); pg.wait_for_selector("text=Quiz on Sunday"); shot(pg, "03-week")
    sub(pg, "الملفات"); pg.wait_for_selector("a[href='https://youtu.be/x']"); assert pg.is_visible(".tree .count"); shot(pg, "04-files")
    assert pg.is_visible(".chip.new"), "a file published after the last visit must say New"
    pg.wait_for_selector(".sub [data-n=files][hidden]", state="attached"); assert not pg.is_visible(".tabs [data-n=study]"), "after opening Files nothing is new any more"
    pg.click(".tree >> text=الأسبوع 6"); pg.wait_for_selector("text=Quiz 3"); assert not pg.is_visible("text=Video lesson")
    pg.click(".tree >> text=ملفات عامة"); pg.wait_for_selector("text=Term books list")
    sub(pg, "الدرجات"); pg.wait_for_selector("text=17"); pg.wait_for_selector("h2:has-text('Math')"); shot(pg, "05-grades")
    sub(pg, "النتيجة"); pg.wait_for_selector("td:has-text('82.5')"); assert pg.is_visible("td:has-text('ممتاز')") and not pg.is_visible("td:has-text('جيد جدًا')"), "the label must come from the scale the class was published with, not the school's scale of today"
    assert pg.locator("tr:has-text('Math') td").nth(3).inner_text() == "—", "a subject without a final mark has no total yet"; shot(pg, "05-results")
    pg.click(".seg button:has-text('2025-2026')"); pg.wait_for_selector("h2:has-text('2025-2026')"); assert pg.is_visible("td:has-text('90')"), "a closed year shows the child's published results of that year (80 + 10)"
    assert not pg.is_visible("td:has-text('Math')"), "the closed year shows only its own rows"
    pg.click(".seg button:has-text('السنة دي')"); pg.wait_for_selector("td:has-text('82.5')")
    art = pg.locator("tr:has-text('Art') td")                           # a subject with its own maximum shows it, and its grade follows the percentage (47 / 60 = 78 %: «Fair» under the published labels, which start «Excellent» at 80)
    assert art.nth(1).inner_text().replace(" ", "") == "27/30" and art.nth(3).inner_text().replace(" ", "") == "47/60", art.all_inner_texts()
    assert art.nth(4).inner_text() == "مقبول", art.all_inner_texts()
    w0 = pg.viewport_size["width"]; pg.set_viewport_size({"width": 360, "height": 860})                  # a small phone
    assert pg.evaluate("(() => { const t = document.querySelector('.tbl'); return t.scrollWidth <= t.clientWidth + 1; })()"), "the result table must fit the screen without sideways scrolling"
    pg.set_viewport_size({"width": w0, "height": 860})
    assert not pg.inner_text(".card h2:has-text('نتيجة')").strip().endswith("·"), "the result heading must not end with a lonely dot"
    sub(pg, "جدول الحصص"); pg.wait_for_selector(".tt-row.now >> text=Science"); assert pg.locator(".tt-row").count() == 4, "the day shows every period of the class, free ones too"
    assert pg.is_visible(".tt-row.free >> text=فاضية") and pg.is_visible(".tt-row >> text=Ms Mona"), "free periods and the teacher must show"; shot(pg, "05a-timetable")
    pg.click(".chips button >> text=الأسبوع كله"); pg.wait_for_selector("table.tt-week td >> text=Science"); assert pg.is_visible("table.tt-week th.today"), "today's column is marked"; shot(pg, "05a-timetable-week")
    assert pg.is_visible("table.tt-week td.off .tt-tag >> text=اتلغت") and pg.is_visible("table.tt-week td .tt-tag >> text=اتنقلت من الحصة 1"), "the week table shows what the teachers changed"
    assert "تغطية" not in pg.inner_text("table.tt-week") and "Physics" not in pg.inner_text("table.tt-week") and "ICT" not in pg.inner_text("table.tt-week").split("الاثنين")[0], "a cover shows nowhere in the week table"
    pg.click(".chips button >> text=الأحد")
    pg.wait_for_selector(".tt-row.off .chip.red >> text=اتنقلت للحصة 2"); assert pg.evaluate("getComputedStyle(document.querySelector('.tt-row.off .tt-body b')).textDecorationLine") == "line-through", "a cancelled lesson is crossed out"
    assert pg.is_visible(".tt-row.changed >> text=اتنقلت من الحصة 1"), "a moved lesson is marked"; shot(pg, "05a-timetable-changes")
    assert pg.locator(".tt-row.changed").count() == 1 and not pg.is_visible(".tt-row.changed >> text=English"), "the moved lesson takes the place of the normal one"
    day = pg.inner_text(".tt-day"); assert "Physics" not in day and "ICT" not in day and "Ms Mona" not in day and "تغطية" not in day and "غايب" not in day, "a cover lesson leaves no sign for the family: " + repr(day)
    assert not any("/rest/v1/substitutions" in x[1] for x in seen), "a family never even asks for the administration's cover"
    sub(pg, "التقويم"); pg.wait_for_selector(".cal-card >> text=الفصل الدراسي 2 · الأسبوع 12"); pg.wait_for_selector(".mo-wk >> text=12"); pg.wait_for_selector(".mo-side >> text=إجازة"); pg.wait_for_selector(".day-panel >> text=KG – G5")
    pg.click(".mo-d:not(.mute):has(.mo-n:text-is('29'))"); pg.wait_for_selector(".day-panel .chip >> text=بداية الدراسة"); assert not pg.is_visible(".day-panel .chip >> text=امتحانات ومراجعة"), "the first day of a term is not an exam day"
    assert not pg.is_visible("text=(G6 – G8)") and not pg.is_visible("text=Staff"), "events of other grades and staff days must not show"; shot(pg, "05b-calendar")
    assert any(x[1].startswith("/rest/v1/school_years") for x in seen), "the calendar asks the school server first"
    # the calendar of the current school year comes from the server; a server with none, or an answer that is not a calendar, leaves the file next to the site in use
    fromfile = json.load(open("portal/calendar.json", encoding="utf-8"))
    DB["school_years"] = [{"calendar": {**fromfile, "events": fromfile["events"] + [{"date": "2026-11-30", "en": "Server Day", "ar": "يوم السيرفر"}]}}]
    pg.reload(); pg.wait_for_selector(".tabs"); nav(pg, "الدراسة"); sub(pg, "التقويم"); pg.wait_for_selector(".mo-grid")
    pg.click(".mo-d:not(.mute):has(.mo-n:text-is('30'))"); pg.wait_for_selector(".day-panel >> text=يوم السيرفر")
    DB["school_years"] = [{"calendar": {"oops": 1}}]
    pg.reload(); pg.wait_for_selector(".tabs"); nav(pg, "الدراسة"); sub(pg, "التقويم"); pg.wait_for_selector(".cal-card >> text=الفصل الدراسي 2 · الأسبوع 1")
    assert not pg.is_visible("text=يوم السيرفر"), "a server answer that is not a calendar must not be shown"
    DB["school_years"] = []
    nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector("text=Ali did well today")
    assert pg.locator(".bubble .who").count() == 0, "no label on messages from the teacher or from me: the top of the chat already says who"; shot(pg, "06-chat")
    # the conversation fills the page (the messages scroll inside it); «online now» is the person's own choice and shows only to somebody who shows his own
    assert pg.evaluate("document.querySelector('.compose').getBoundingClientRect().bottom <= innerHeight + 1"), "the writing box is on the screen on a wide window too"
    assert pg.locator(".online:visible").count() == 0 and not pg.is_checked(".sw input"), "online now is off until the person turns it on"
    pg.check(".sw input"); pg.wait_for_function("document.querySelector('.sw input').checked"); assert PRES["shown"], "the choice reached the server"
    pg.click(".thread"); pg.wait_for_selector(".online:visible >> text=متصل الآن")
    PRES["other"] = False; pg.click(".thread"); pg.wait_for_timeout(500); assert pg.locator(".online:visible").count() == 0, "the other side is not online"
    PRES["other"] = True; pg.uncheck(".sw input"); pg.wait_for_function("!document.querySelector('.sw input').checked"); assert not PRES["shown"]
    pg.click(".thread"); pg.wait_for_timeout(500); assert pg.locator(".online:visible").count() == 0, "who hides his own sees nobody's"
    pg.click(".thread"); pg.wait_for_selector(".compose textarea")
    pg.fill(".compose textarea", "Thank you, teacher"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine >> text=Thank you, teacher")
    assert pg.locator(".bubble.mine .who").count() == 0, "my own message carries no label"
    pg.fill(".compose textarea", "line\n" * 5 + "end"); pg.dispatch_event(".compose textarea", "input"); assert pg.evaluate("document.querySelector('.compose textarea').offsetHeight") > 60, "the message box must grow with the text"
    pg.fill(".compose textarea", "x" * 900); pg.dispatch_event(".compose textarea", "input"); assert "900 / 1000" in pg.inner_text(".compose-hint"), "the counter must show near the limit"
    pg.fill(".compose textarea", ""); pg.dispatch_event(".compose textarea", "input")
    assert pg.locator(".thread .when").count() >= 1, "each conversation shows when its last message was"
    assert any(s[0] == "POST" and "/messages" in s[1] and s[2].get("body") == "Thank you, teacher" and s[2].get("thread_id") == "th1" and len(s[2].get("id", "")) == 36 for s in seen), "message not sent with its own id"
    pg.fill(".compose textarea", "Lost answer"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.failed >> text=Lost answer")        # arrived, answer lost: shows «try again»
    pg.click(".bubble.failed .meta button"); pg.wait_for_selector(".bubble.mine:not(.failed):not(.pending) >> text=Lost answer"); pg.wait_for_timeout(3500)       # the chat refreshes meanwhile
    assert [m["body"] for m in DB["messages"]].count("Lost answer") == 1, "«try again» must not store the message twice"
    assert pg.locator(".bubble >> text=Lost answer").count() == 1, "and it shows once"
    ids = [s[2]["id"] for s in seen if s[0] == "POST" and "/rest/v1/messages" in s[1] and s[2].get("body") == "Lost answer"]; assert len(ids) == 2 and ids[0] == ids[1], "the retry carries the same id"
    DB["messages"].append({"id": "m9", "thread_id": "th1", "sender_id": TEACHER, "sender_role": "teacher", "sender_name": "Mr Ahmed", "body": "See you tomorrow https://example.com/page.", "created_at": "2026-11-24T09:10:00Z"})
    pg.wait_for_selector("text=See you tomorrow", timeout=6000)                                     # the chat refreshes by itself
    assert pg.get_attribute(".bubble a.lnk", "href") == "https://example.com/page" and pg.get_attribute(".bubble a.lnk", "rel") == "noopener noreferrer", "a link in a message is a safe link (and the full stop stays outside it)"
    assert "dlis_c_tm_th1" in pg.evaluate("Object.keys(localStorage).join()"), "the conversation is kept on the phone for the next time"
    pg.click(".bubble:not(.mine) .meta button >> nth=0"); pg.fill(".report-box input >> visible=true", "rude"); pg.click("text=إرسال البلاغ")
    pg.wait_for_selector("text=وصل البلاغ للإدارة"); assert any(s[0] == "POST" and "message_reports" in s[1] for s in seen)
    # a picture and a PDF in a message: chosen, made smaller, sent first, then the message; opened only when tapped, with the sign-in
    big = temp_file("IMG_0001.png", png_file(3200, 2400)); pdf = temp_file("plan.pdf", b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF")
    fi = ".compose input[type=file]"
    pg.set_input_files(fi, big); pg.wait_for_selector(".att-chip .att-name >> text=IMG_0001.jpg"); assert pg.is_enabled(".compose .btn.primary")
    pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine .att-file >> text=IMG_0001.jpg"); pg.wait_for_selector(".bubble.mine:not(.pending) .att-file small")
    assert pg.is_hidden(".att-chip"), "the chip goes after sending"
    up = [x for x in seen if x[0] == "UPLOAD" and "/object/chat/" in x[1]][-1]; row = [m for m in DB["messages"] if m.get("attachment_name") == "IMG_0001.jpg"][0]
    assert re.fullmatch(r"th1/[0-9a-f-]{36}\.jpg", row["attachment_path"]) and row["body"] == "" and up[3] == "image/jpeg", (row, up)
    assert TDB["chat"][row["attachment_path"]][1][:2] == b"\xff\xd8" and up[2] < 200000, "a picture is sent as a small jpeg, not the camera file"
    pg.click(".bubble.mine .att-file"); pg.wait_for_selector(".att-pic img"); pg.wait_for_function("document.querySelector('.att-pic img').naturalWidth > 0")
    assert pg.evaluate("document.querySelector('.att-pic img').naturalWidth") == 1600, "the picture was made 1600 wide"
    pg.set_input_files(fi, pdf); pg.fill(".compose textarea", "The plan"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine:not(.pending) .att-file >> text=plan.pdf")
    assert [m["body"] for m in DB["messages"] if m.get("attachment_name") == "plan.pdf"] == ["The plan"] and TDB["chat"][[m for m in DB["messages"] if m.get("attachment_name") == "plan.pdf"][0]["attachment_path"]][0] == "application/pdf"
    with pg.expect_popup() as pop: pg.click(".bubble.mine .att-file >> text=plan.pdf")
    pop.value.wait_for_timeout(300); assert pop.value.url.startswith("blob:") or pop.value.url in ("about:blank", ""), "a PDF opens in its own tab"; pop.value.close()
    pg.set_input_files(fi, temp_file("huge.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024 + 10))); pg.wait_for_selector("text=الملف أكبر من 5 ميجا"); assert pg.is_hidden(".att-chip"), "too big: nothing is chosen"
    pg.set_input_files(fi, temp_file("notes.txt", b"hello")); pg.wait_for_selector("text=اختار صورة أو ملف PDF بس"); assert pg.is_hidden(".att-chip"), "a text file is not taken"
    pg.set_input_files(fi, temp_file("fake.png", b"this is not a picture")); pg.wait_for_selector("text=اختار صورة أو ملف PDF بس"); assert pg.is_hidden(".att-chip"), "a file that is not really a picture is not taken"
    pg.set_input_files(fi, pdf); pg.click(".att-chip .btn"); assert pg.is_hidden(".att-chip"), "the chosen file can be removed"
    pg.click(".compose .btn.primary"); assert len([m for m in DB["messages"] if m.get("attachment_name")]) == 2, "nothing chosen and nothing written: nothing is sent"
    TDB["refuse"] = True; pg.set_input_files(fi, pdf); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.failed"); TDB["refuse"] = False
    pg.click(".bubble.failed .meta button"); pg.wait_for_selector(".bubble.mine:not(.failed):not(.pending) .att-file >> text=plan.pdf >> nth=1")
    assert len([m for m in DB["messages"] if m.get("attachment_name") == "plan.pdf"]) == 2 and len([x for x in seen if x[0] == "UPLOAD" and "/object/chat/" in x[1]]) == 4, "a refused file is tried again with its message"
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"); shot(pg, "06a-chat-files")
    pg.click(".thread-back, .chat-head button >> nth=0") if pg.is_visible(".thread-back") else None
    NOCOLS["v"] = True; pg.reload(); nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector(".bubble >> text=Thank you, teacher")
    assert any(x[0] == "GET" and "/rest/v1/messages" in x[1] and "attachment_path" not in x[1] for x in seen), "a server that does not know the file columns still shows the conversation"
    NOCOLS["v"] = False; pg.reload(); nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector(".att-file >> nth=0")
    pg.click("text=رسالة جديدة"); pg.wait_for_selector("text=Ms Mona"); shot(pg, "07-new-message")
    assert pg.eval_on_selector(".pick .row", "e => e.tagName") == "BUTTON", "the teacher rows must be real buttons (keyboard and screen reader)"; pg.focus(".pick .row"); assert pg.evaluate("document.activeElement.classList.contains('row')"), "a teacher row must take focus"; pg.click(".pick .row >> text=Ms Mona"); pg.wait_for_selector(".compose")
    assert any(s[0] == "POST" and s[1].startswith("/rest/v1/threads") and s[2]["kind"] == "parent_teacher" and s[2]["teacher_id"] == "u-t2" for s in seen), "a parent talk must be the parents' kind"
    nav(pg, "التواصل"); sub(pg, "الإعلانات"); pg.wait_for_selector("text=Bring food")
    pg.click("#settings"); pg.wait_for_selector("text=حساب ولي الأمر"); shot(pg, "08-account")
    pg.click(".seg button >> text=كبير جدًا"); assert pg.evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)") > 19, "the text size button must make the text bigger"
    pg.click(".seg button >> text=عادي")
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "horizontal overflow"
    pg.click("#lang"); pg.wait_for_selector("text=Family portal"); shot(pg, "09-english")
    assert pg.inner_text(".pill.who").replace("\n", " ").strip() == "Parent · Ali Hassan Mohamed", "the child's name must turn English with the page: " + pg.inner_text(".pill.who")
    pg.click("text=Sign out"); pg.wait_for_selector(".lp_root"); assert pg.is_visible(".lp_hdsign"), "signing out shows the school's public page"
    assert pg.evaluate("document.documentElement.lang") == "en", "the public page follows the language that was chosen"; assert not pg.url.endswith("#login"), "the address of the public page has no #login"
    pg.click(".lp_hdsign"); pg.wait_for_selector("#em"); assert pg.input_value("#em") == "p@x.com", "the email of the last sign in must be remembered"
    assert pg.input_value("#pw") == "" and pg.get_attribute("#pw", "type") == "password"
    pg.fill("#pw", "secret12"); pg.click(".eye"); assert pg.get_attribute("#pw", "type") == "text" and pg.get_attribute(".eye", "aria-pressed") == "true", "the eye button must show the password"
    pg.click(".eye"); assert pg.get_attribute("#pw", "type") == "password", "and hide it again"
    pg.fill("#em", ""); pg.click("text=Forgot password"); pg.wait_for_selector("[role=alert] .note.bad"); assert "email" in pg.inner_text("[role=alert]").lower(), "forgot password with no email must say what is missing"
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ the same family on a phone
    ROLE["v"] = "parent"; DB["threads"] = DB["threads"][:1]
    pg, errs = fresh(b, 390); assert pg.evaluate("parseFloat(getComputedStyle(document.querySelector('#em')).fontSize)") >= 16, "an input under 16px makes the iPhone zoom"; pg.fill("#em", "p@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1"); assert pg.inner_text(".hero h1").strip() == "أهلًا", "a parent is not greeted by the child's name"
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (home)"; shot(pg, "10-phone-home")
    small = pg.evaluate("[...document.querySelectorAll('.tab, .sub button, .pill')].filter((e) => e.offsetParent && e.getBoundingClientRect().height < 43.5).map((e) => e.className + ':' + Math.round(e.getBoundingClientRect().height))"); assert not small, f"touch targets under 44px on the phone: {small}"
    pg.evaluate("window.scrollTo(0, 400)"); assert pg.evaluate("document.querySelector('.sticky').getBoundingClientRect().top") == 0, "the top bar must stay put when the page scrolls"; pg.evaluate("window.scrollTo(0, 0)")
    # a long chat on the phone: it opens on the newest message and the writing box is on the screen, not far below
    for i in range(40): DB["messages"].append({"id": f"long{i}", "thread_id": "th1", "sender_id": TEACHER, "sender_role": "teacher", "sender_name": "Mr Ahmed", "body": f"Long chat line {i} " + "word " * 12, "created_at": f"2026-11-25T{9 + i // 6:02d}:{i % 6 * 10:02d}:00Z"})
    nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector(".compose textarea"); pg.wait_for_timeout(600); shot(pg, "10a-phone-long-chat")
    box = pg.evaluate("""() => { const c = document.querySelector('.compose').getBoundingClientRect(), l = document.querySelector('.log');
        return { compose: Math.round(c.bottom), win: innerHeight, page: Math.round(scrollY), atEnd: l.scrollHeight - l.scrollTop - l.clientHeight < 30, last: [...document.querySelectorAll('.bubble')].pop().textContent.includes('See you tomorrow') || [...document.querySelectorAll('.bubble')].pop().textContent.includes('Long chat line 39') }; }""")
    assert box["compose"] <= box["win"] and box["atEnd"], f"the writing box must be on the screen and the chat open on the newest message: {box}"
    DB["messages"][:] = [m for m in DB["messages"] if not m["id"].startswith("long")]
    nav(pg, "الدراسة"); sub(pg, "الملفات"); pg.wait_for_selector("text=Video lesson"); assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (files)"; shot(pg, "11-phone-files")
    def files_fit(lang):   # the week chips: badges side by side inside their chip; the files card as wide as the weeks box; no green arc
        r = pg.evaluate("""() => { const box = (e) => e.getBoundingClientRect(), tree = box(document.querySelector('.tree')), main = box(document.querySelector('.lay > .main'));
            const bad = [...document.querySelectorAll('.tree .wks button')].filter((b) => { const k = [...b.querySelectorAll('.chip,.count')].map(box), c = box(b);
              return k.some((x, i) => x.left < c.left - 1 || x.right > c.right + 1 || k.slice(i + 1).some((y) => x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom && y.top < x.bottom)); }).length;
            return { dw: Math.abs(tree.width - main.width), bad, arc: getComputedStyle(document.querySelector('.tree .wks button')).boxShadow }; }""")
        assert r["dw"] < 2, f"the files card must fill the width like the weeks box ({lang}): {r}"
        assert r["bad"] == 0, f"badges on a week chip overlap or leave the chip ({lang}): {r}"
        assert r["arc"] == "none", f"no green arc on the newest week ({lang}): {r}"
    files_fit("ar"); pg.click("#lang"); pg.wait_for_function("document.documentElement.lang === 'en'"); pg.wait_for_selector("text=Video lesson"); shot(pg, "11-phone-files-en"); files_fit("en"); pg.click("#lang"); pg.wait_for_function("document.documentElement.lang === 'ar'"); pg.wait_for_selector("text=Video lesson")
    sub(pg, "الدرجات"); pg.wait_for_selector("text=17"); assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (grades)"
    assert pg.evaluate("(() => { const t = document.querySelector('table.wkt').parentElement; return t.scrollWidth <= t.clientWidth + 1; })()"), "the weekly marks table must fit the phone without sideways scrolling"
    assert "Participation score" in pg.inner_text("table.wkt thead"), "an unknown mark column is shown as a capitalised word"
    sub(pg, "جدول الحصص"); pg.wait_for_selector(".tt-row"); assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (timetable day)"; shot(pg, "11a-phone-timetable")
    pg.click(".chips button >> text=الأسبوع كله"); pg.wait_for_selector("table.tt-week"); assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (timetable week)"; shot(pg, "11a-phone-timetable-week")
    sub(pg, "التقويم"); pg.wait_for_selector(".mo-grid"); assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (calendar)"; shot(pg, "11b-phone-calendar")
    pg.click(".mo-d:not(.mute):has(.mo-n:text-is('30'))"); pg.wait_for_selector(".day-panel >> text=KG – G5")
    nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector(".compose"); assert not pg.is_visible(".threads"); shot(pg, "12-phone-chat")
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (chat)"
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ the student: the same things, but talks as the student
    ROLE["v"] = "student"; seen.clear(); DB["threads"] = DB["threads"][:1]
    pg, errs = fresh(b, 1280); pg.fill("#em", "s@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector("text=أهلًا، علي حسن")
    assert pg.inner_text(".pill.who b").strip() == "الطالب", "the account must say it is a student"
    nav(pg, "الدراسة"); sub(pg, "الدرجات"); pg.wait_for_selector("text=17"); sub(pg, "الملفات"); pg.wait_for_selector("text=Video lesson")
    nav(pg, "التواصل"); pg.click(".thread"); pg.wait_for_selector("text=Ali did well today")
    assert pg.is_visible("text=تقدر تقراها بس") and not pg.is_visible(".compose"), "a parents' talk is read-only for the student"; shot(pg, "13-student-readonly")
    pg.click("text=رسالة جديدة"); pg.click(".pick .row >> text=Mr Ahmed"); pg.wait_for_selector(".compose")
    assert any(s[0] == "POST" and s[1].startswith("/rest/v1/threads") and s[2]["kind"] == "student_teacher" for s in seen), "a student talk must be the student's kind"
    pg.fill(".compose textarea", "May I ask something?"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine >> text=May I ask something?"); assert pg.locator(".bubble.mine .who").count() == 0
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ a teacher signs in to the site (or the Android app): his own week and his cover, read only, no family tabs
    ROLE["v"] = "teacher"; seen.clear(); WEEK["old"] = False
    pg, errs = fresh(b, 390); pg.fill("#em", "t@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector("text=Mr Ahmed")
    assert pg.locator(".tabs button").all_inner_texts() == ["أسبوعي", "فصولي", "الرسايل", "إعلانات"], "a teacher has his own four tabs, not the family ones"
    pg.wait_for_selector(".lad-card >> text=Science"); assert "الصف 5 B" in pg.inner_text(".lad"), "the class is written as a person reads it: " + repr(pg.inner_text(".lad"))
    assert pg.is_visible("text=حصص بديل ليك") and pg.is_visible("text=Geography") and pg.is_visible("text=Ms Mona"), "the cover the administration gave is shown"
    assert pg.locator(".days button[aria-pressed=true]").inner_text().startswith("الاثنين") and pg.is_visible(".days button.today"), "the screen opens on today (Monday in this test)"
    assert pg.locator(".days button").count() == 3, "a button for each day he teaches or covers (Sunday, Monday, Tuesday)"
    assert "Math" not in pg.inner_text(".lad"), "only the chosen day"
    assert pg.locator(".lad-slot").count() == 3 and pg.locator(".lad-slot.over").count() == 1 and pg.locator(".lad-slot.now").count() == 1 and pg.locator(".lad-slot.next").count() == 1, "at 10:00 one lesson is over, one is running, one is next"
    assert "Art" in pg.inner_text(".lad-slot.now") and "باقي 15 دقيقة" in pg.inner_text(".lad-slot.now"), "the running lesson says how many minutes are left"
    assert "Geography" in pg.inner_text(".lad-slot.next") and "Ms Mona" in pg.inner_text(".lad-slot.next") and "11:20" in pg.inner_text(".lad-slot.next"), "the cover is in the ladder, with the time of its period"
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (teacher day)"
    assert pg.evaluate("[...document.querySelectorAll('.lad-card')].every(c => c.getBoundingClientRect().width > 220)"), "each lesson has a wide card of its own"
    assert pg.evaluate("[...document.querySelectorAll('.days button')].every(b => b.getBoundingClientRect().height >= 44)"), "the day buttons are big enough for a finger"; shot(pg, "14-teacher-week")
    pg.click(".days >> text=الأحد"); pg.wait_for_selector(".lad-card >> text=Math"); assert pg.locator(".lad-slot.now, .lad-slot.over").count() == 0, "a day that is not today has no running or finished lessons"
    pg.click(".days >> text=الاثنين")
    # leave: the button and the answers he has not read, the form, a request that waits, taking it back
    DB["leave_requests"][:] = [{"id": "l0", "from_day": "2026-12-01", "to_day": "2026-12-02", "reason": "trip", "status": "approved", "answer": "Have a good trip", "at": "2026-11-29T10:00:00Z"}]; seen.clear()
    pg.reload(); pg.wait_for_selector(".btn >> text=طلب إجازة"); pg.wait_for_selector(".btn >> text=طلب إجازة >> .dot")
    assert pg.inner_text(".btn:has-text('طلب إجازة') .dot") == "1", "one answer he has not read"; assert not pg.is_visible("text=Have a good trip"), "the form is closed until he opens it"
    pg.click(".btn >> text=طلب إجازة"); pg.wait_for_selector("text=Have a good trip")
    assert pg.is_hidden(".btn:has-text('طلب إجازة') .dot") and "موافقة" in pg.inner_text(".card:has-text('Have a good trip')"), "he reads the answer and the number goes"
    pg.fill("textarea[aria-label='السبب (اختياري)']", "  my   child is ill "); pg.click(".btn.primary >> text=ابعت الطلب"); pg.wait_for_selector("text=مستني رد الإدارة")
    post = [x for x in seen if x[0] == "POST" and "leave_requests" in x[1]][-1][2]
    assert post == {"from_day": "2026-11-30", "to_day": "2026-11-30", "reason": "my child is ill"}, post
    assert pg.is_visible("text=my child is ill"), "the new request is in his list"; assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (leave)"; shot(pg, "14a-teacher-leave")
    pg.click(".btn >> text=سحب الطلب"); pg.wait_for_selector("text=الطلب اتسحب"); assert [r["id"] for r in DB["leave_requests"]] == ["l0"], "taking it back removed only the waiting one"
    assert any(x[0] == "DELETE" and "status=eq.pending" in x[1] for x in seen), "the server is told to remove only a waiting request"
    pg.fill("input[type=date] >> nth=1", "2026-12-05"); pg.click(".btn.primary >> text=ابعت الطلب"); pg.wait_for_selector("text=مستني رد الإدارة")
    last = [x for x in seen if x[0] == "POST" and "leave_requests" in x[1]][-1][2]; assert (last["from_day"], last["to_day"]) == ("2026-11-30", "2026-12-05"), last
    DB["leave_requests"][:] = []
    assert not any(s[0] == "GET" and ("/rest/v1/students" in s[1] or "/rest/v1/class_timetable" in s[1]) for s in seen), "no student list and no whole timetable is asked for"
    # his classes: what he shares with the families (files, links, notes) - added, shown or hidden, deleted - straight from the phone
    TDB.update(pubs=[], links=[], refuse=False, uploads=[], removed=[]); seen.clear()
    pg.click(".tabs >> text=فصولي"); pg.wait_for_selector(".pick .row >> text=الصف 5 B"); assert pg.locator(".pick .row").count() == 3, "one card for each class and subject of his week"; shot(pg, "15a-teacher-classes")
    pg.click(".pick .row >> text=Science"); pg.wait_for_selector("text=لسه ماشاركتش حاجة في الفصل ده")
    pg.click("summary >> text=أضف حاجة للأسر"); pg.click(".seg >> text=رسالة قصيرة")
    pg.click("text=حفظ"); pg.wait_for_selector("text=اكتب عنوان")
    pg.fill("input[placeholder=العنوان]", "Bring your books"); pg.click("text=حفظ"); pg.wait_for_selector("text=اكتب الرسالة")
    pg.fill("textarea", "Tomorrow  we start\n\n  the new unit"); pg.click("text=حفظ"); pg.wait_for_selector(".card >> text=Bring your books")
    note = TDB["pubs"][0]
    assert (note["kind"], note["class_id"], note["approved"], note["body"], len(note["id"])) == ("message", "g5-b", True, "Tomorrow we start\n\nthe new unit", 36), note
    assert TDB["links"] == [{"class_id": "g5-b", "subject": "Science", "teacher_name": "Mr Ahmed"}], "the class is linked to him once before he writes"
    pg.click(".seg >> text=رابط"); pg.fill("input[placeholder=العنوان]", "Video"); pg.fill("input[type=url]", "javascript:alert(1)"); pg.click("text=حفظ"); pg.wait_for_selector("text=https://")
    assert len(TDB["pubs"]) == 1, "an address that is not https:// is not saved"
    pg.fill("input[type=url]", "https://youtu.be/abc"); pg.click("text=حفظ"); pg.wait_for_selector(".card >> text=Video"); assert TDB["pubs"][1]["url"] == "https://youtu.be/abc" and TDB["pubs"][1]["kind"] == "presentation"
    assert len(TDB["links"]) == 1, "the link to the class is made once"
    pg.click(".seg >> text=/^ملف$/"); pg.fill("input[placeholder=العنوان]", "Fractions"); pg.set_input_files("input[type=file]", files=[{"name": "my notes.html", "mimeType": "text/html", "buffer": b"<b>x</b>"}]); pg.click("text=حفظ"); pg.wait_for_selector("text=شارك ملف Word")
    pg.set_input_files("input[type=file]", files=[{"name": "big.pdf", "mimeType": "application/pdf", "buffer": b"x" * (15 * 1024 * 1024 + 1)}]); pg.click("text=حفظ"); pg.wait_for_selector("text=أكبر من 15 ميجا")
    assert not TDB["uploads"], "a page and a file over 15 MB never leave the phone"
    pg.set_input_files("input[type=file]", files=[{"name": "الدرس 1.PDF", "mimeType": "application/pdf", "buffer": b"%PDF-1.4 x"}]); pg.click("text=حفظ"); pg.wait_for_selector(".card >> text=Fractions")
    up = [x for x in seen if x[0] == "UPLOAD"]; assert len(up) == 1 and up[0][3] == "application/pdf" and up[0][2] == 10, up
    assert len(TDB["uploads"]) == 1 and TDB["uploads"][0].startswith("g5-b/") and TDB["uploads"][0].endswith("_1.PDF") and "الدرس" not in TDB["uploads"][0], TDB["uploads"]
    assert TDB["pubs"][2]["file_path"] == TDB["uploads"][0], "the row points at the uploaded file"
    shot(pg, "15-teacher-files")
    pg.click(".card:has-text('Video') .chip"); pg.wait_for_selector(".card:has-text('Video') .chip >> text=مخفي"); assert TDB["pubs"][1]["approved"] is False, "hidden from the families"
    pg.once("dialog", lambda d: d.accept()); pg.click(".card:has-text('Fractions') >> text=مسح"); pg.wait_for_selector(".card:has-text('Fractions')", state="detached")
    assert TDB["removed"] == TDB["uploads"] and len(TDB["pubs"]) == 2, "deleting a file removes the row and the file"
    TDB["refuse"] = True; seen.clear()                                                    # the server turns the upload down (a class that is not his, a name that is not allowed)
    pg.fill("input[placeholder=العنوان]", "Refused one"); pg.set_input_files("input[type=file]", files=[{"name": "a.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}]); pg.click("text=حفظ"); pg.wait_for_selector("text=السيرفر رفض")
    assert len(TDB["pubs"]) == 2 and not TDB["uploads"][1:], "nothing is half saved"
    TDB["refuse"] = False
    pg.click("text=رجوع"); pg.wait_for_selector(".pick .row")
    assert not [x for x in seen if x[0] == "GET" and "/rest/v1/students" in x[1]], "no student list"
    # his messages: the talks he has with parents and students of his classes, a new one (class -> student -> parent or student), the chat itself
    snap = (list(DB["threads"]), list(DB["messages"]), list(DB["students"]), list(DB["thread_reads"]))
    DB["threads"][:] = [{"id": "th1", "kind": "parent_teacher", "teacher_id": TEACHER, "student_code": "s1", "last_at": "2026-11-20T10:00:00Z"}]      # the earlier family scenarios leave their own talks: this one starts clean
    DB["thread_reads"][:] = []
    DB["messages"][:] = [{"id": "m1", "thread_id": "th1", "sender_id": TEACHER, "sender_role": "teacher", "sender_name": "Mr Ahmed", "body": "Ali did well today", "created_at": "2026-11-20T10:00:00Z"}]
    DB["students"].append({"code": "s2", "class_id": "g4-a", "grade_id": "g4", "display_name": "سارة أحمد", "display_name_en": ""})
    DB["messages"].append({"id": "m2", "thread_id": "th1", "sender_id": PARENT, "sender_role": "parent", "sender_name": "", "body": "When is the quiz?", "created_at": "2026-11-21T10:00:00Z"})
    TDB.update(links=[], refuse_thread=False); seen.clear()
    pg.click(".tabs >> text=الرسايل"); pg.wait_for_selector(".thread >> text=When is the quiz?")
    assert pg.locator(".thread").count() == 1 and pg.is_visible(".thread >> text=محادثة ولي الأمر") and pg.inner_text(".thread .dot") == "1", "his conversation, with what the parent wrote last and one unread"
    shot(pg, "16-teacher-talks")
    pg.click(".thread"); pg.wait_for_selector(".bubble.mine >> text=Ali did well today"); assert pg.locator(".bubble").count() == 2 and pg.locator(".bubble.mine").count() == 1
    assert any(s[0] == "POST" and "/rest/v1/thread_reads" in s[1] for s in seen), "opening the talk marks it read"
    pg.fill(".compose textarea", "The quiz is on Sunday"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine >> text=The quiz is on Sunday")
    sent = [s[2] for s in seen if s[0] == "POST" and s[1].startswith("/rest/v1/messages")]; assert len(sent) == 1 and sent[0]["thread_id"] == "th1" and len(sent[0]["id"]) == 36, sent
    shot(pg, "17-teacher-chat")
    assert pg.evaluate("document.querySelector('.compose').getBoundingClientRect().bottom <= innerHeight"), "the teacher's writing box is on the phone screen when a chat opens"
    tpdf = temp_file("homework.pdf", b"%PDF-1.4 homework"); pg.set_input_files(".compose input[type=file]", tpdf); pg.wait_for_selector(".att-chip >> text=homework.pdf"); pg.click(".compose .btn.primary")
    pg.wait_for_selector(".bubble.mine:not(.pending) .att-file >> text=homework.pdf")
    mine = [m for m in DB["messages"] if m.get("attachment_name") == "homework.pdf"]; assert len(mine) == 1 and mine[0]["body"] == "" and re.fullmatch(r"th1/[0-9a-f-]{36}\.pdf", mine[0]["attachment_path"]), "a teacher sends a file from the phone: a file alone is a message"
    DB["messages"][:] = [m for m in DB["messages"] if not m.get("attachment_name")]
    pg.click(".chat-head button"); pg.wait_for_selector(".thread"); assert pg.locator(".thread .dot").count() == 0, "what he opened is read"
    pg.check(".sw input"); pg.wait_for_function("document.querySelector('.sw input').checked"); pg.click(".thread"); pg.wait_for_selector(".chat-head .online:visible"); assert pg.evaluate("document.querySelector('.compose').getBoundingClientRect().bottom <= innerHeight"), "the teacher's chat fills the screen"
    pg.click(".chat-head button"); pg.wait_for_selector(".thread"); pg.uncheck(".sw input"); pg.wait_for_function("!document.querySelector('.sw input').checked")
    pg.click("text=رسالة جديدة"); pg.wait_for_selector("text=اختار الفصل"); assert pg.locator(".pick .row").count() == 3, "the classes of his week"
    pg.click(".pick .row >> text=الصف 4 A"); pg.wait_for_selector(".pick .row >> text=سارة أحمد")
    assert TDB["links"] == [{"class_id": "g4-a", "subject": "Math", "teacher_name": "Mr Ahmed"}], "the class is linked to him before he writes to its children"
    assert pg.locator(".pick .row").count() == 2, "the children of this class only"
    TDB["refuse_thread"] = True; pg.click(".pick .row >> text=سارة أحمد"); pg.click("text=رسالة للطالب"); pg.wait_for_selector("text=السيرفر مارضيش")
    assert len(DB["threads"]) == 1, "a refused talk is not half made"; TDB["refuse_thread"] = False
    pg.click("text=رسالة للطالب"); pg.wait_for_selector(".chat-head >> text=سارة أحمد"); assert pg.is_visible(".chat-head >> text=محادثة الطالب")
    made = DB["threads"][-1]; assert (made["kind"], made["teacher_id"], made["student_code"]) == ("student_teacher", TEACHER, "s2"), made
    pg.fill(".compose textarea", "Hi Sara"); pg.click(".compose .btn.primary"); pg.wait_for_selector(".bubble.mine >> text=Hi Sara")
    pg.click(".chat-head button"); pg.wait_for_selector(".thread >> text=سارة أحمد"); assert pg.locator(".thread").count() == 2
    pg.click("text=رسالة جديدة"); pg.click(".pick .row >> text=الصف 4 A"); pg.click(".pick .row >> text=سارة أحمد"); pg.click("text=رسالة للطالب"); pg.wait_for_selector(".bubble.mine >> text=Hi Sara")
    assert len(DB["threads"]) == 1 + 1, "a second tap on the same child finds the first talk, not a second one"
    pg.click(".chat-head button"); pg.click(".tabs >> text=أسبوعي"); pg.click(".tabs >> text=الرسايل"); pg.wait_for_selector(".thread")
    pg.click("text=رسالة جديدة"); pg.click("text=رجوع"); pg.wait_for_selector(".thread"); assert pg.locator(".thread").count() == 2, "back from the steps returns to the list"
    DB["threads"][:], DB["messages"][:], DB["students"][:], DB["thread_reads"][:] = snap
    # his marks of the week: the school's parts, the boxes he changed (only those are sent), the maximums, half marks, clearing a box, another week, the school's own setup
    pg.clock.set_fixed_time("2026-11-30T09:00:00")
    snap_g, snap_k, snap_s, snap_set = list(DB["grades"]), list(DB["students"]), list(DB["school_settings"]), None
    DB["students"].append({"code": "s2", "class_id": "g4-a", "grade_id": "g4", "display_name": "سارة أحمد", "display_name_en": ""})
    DB["grades"][:] = [{"student_code": "s1", "trimester": 1, "week": 1, "subject": "Math", "item": "Behavior", "score": 7, "max_score": 10}, {"student_code": "s1", "trimester": 1, "week": 1, "subject": "Math", "item": "Total", "score": 20, "max_score": 30}]
    TDB.update(links=[], refuse=False); seen.clear()
    pg.click(".tabs >> text=فصولي"); pg.click(".pick .row >> text=الصف 4 A"); pg.click(".seg >> text=الدرجات"); pg.wait_for_selector(".mk-grid")
    assert "الأسبوع 12" in pg.inner_text(".wkbar") and pg.locator(".mk input").count() == 10, "this week, five school parts for each of the two children"
    assert pg.input_value('input[aria-label$="السلوك"] >> nth=0') == "7" and pg.is_visible('.mk-cell small:has-text("/ 20")'), "the mark he already has, and the maximum of each part"
    shot(pg, "18-teacher-marks")
    pg.click(".btn.primary >> text=حفظ الدرجات"); pg.wait_for_selector("text=مفيش تغيير للحفظ")
    assert not any(x[0] == "POST" and x[1].startswith("/rest/v1/grades") for x in seen), "nothing changed, nothing sent"
    pg.fill('input[aria-label$="الواجب"] >> nth=1', "16"); pg.click(".btn.primary >> text=حفظ الدرجات"); pg.wait_for_selector("text=لازم رقم من 0 لـ 15")
    assert not any(x[0] == "POST" and x[1].startswith("/rest/v1/grades") for x in seen), "a mark above the maximum is not sent"
    pg.fill('input[aria-label$="الواجب"] >> nth=1', "14,5"); pg.fill('input[aria-label$="اختبار قصير"] >> nth=0', "17.5"); pg.fill('input[aria-label$="السلوك"] >> nth=0', "")
    pg.click(".btn.primary >> text=حفظ الدرجات"); pg.wait_for_selector("text=اتحفظ التغيير في 3 خانة")
    post = [x[2] for x in seen if x[0] == "POST" and x[1].startswith("/rest/v1/grades")]
    base = {"trimester": 1, "week": 1, "subject": "Math"}      # 30 Nov 2026 is the first week of term 2, which the people read as week 12
    assert post == [[{"student_code": "s1", **base, "item": "Quiz", "score": 17.5, "max_score": 20}, {"student_code": "s2", **base, "item": "Homework", "score": 14.5, "max_score": 15}]], post
    assert any(x[0] == "DELETE" and "item=eq.Behavior" in x[1] and "student_code=eq.s1" in x[1] and "subject=eq.Math" in x[1] for x in seen), "a cleared box deletes that one row"
    got = {(r["student_code"], r["item"]): r["score"] for r in DB["grades"]}
    assert got == {("s1", "Total"): 20, ("s1", "Quiz"): 17.5, ("s2", "Homework"): 14.5}, "his Total (typed on the computer) is untouched, the cleared Behavior is gone"
    pg.wait_for_selector('input[aria-label$="اختبار قصير"] >> nth=0'); assert pg.input_value('input[aria-label$="اختبار قصير"] >> nth=0') == "17.5" and pg.input_value('input[aria-label$="السلوك"] >> nth=0') == ""
    pg.click(".wkbar >> text=الأسبوع اللي قبله"); pg.wait_for_selector(".wkbar >> text=الأسبوع 11")
    assert all(pg.input_value(f'.mk input >> nth={i}') == "" for i in range(10)), "another week starts empty"
    TDB["refuse"] = True; pg.fill('input[aria-label$="السلوك"] >> nth=0', "9"); pg.click(".btn.primary >> text=حفظ الدرجات"); pg.wait_for_selector("text=السيرفر مارضيش"); TDB["refuse"] = False
    DB["school_settings"].append({"key": "grade_setup", "value": {"parts": [{"key": "oral", "en": "Oral", "ar": "شفهي", "max": 8}], "term_max": 85, "final_max": 15}})
    pg.click(".tabs >> text=أسبوعي"); pg.click(".tabs >> text=فصولي"); pg.click(".pick .row >> text=الصف 4 A"); pg.click(".seg >> text=الدرجات"); pg.wait_for_selector('.mk-cell small:has-text("/ 8")')
    assert pg.locator(".mk input").count() == 2 and pg.is_visible(".mk-cell >> text=شفهي"), "the administration's own parts replace the program's"
    DB["grades"][:], DB["students"][:], DB["school_settings"][:] = snap_g, snap_k, snap_s; pg.clock.resume()
    # his plan of the week: homework lines, alerts with dates, links; a draft stays his, publishing shows it to the families
    pg.clock.set_fixed_time("2026-11-30T09:00:00"); snap_w = list(DB["week_plans"]); TDB["refuse"] = False; seen.clear()
    DB["week_plans"][:] = [{"class_id": "g4-a", "trimester": 1, "week": 1, "subject": "Math", "homework": ["Page 3"], "material": [{"title": "Old site", "url": "https://old.org"}], "quiz_alerts": [{"title": "Quiz", "text": "Quiz · 2026-12-06", "date": "2026-12-06"}], "approved": False}]
    pg.click(".tabs >> text=أسبوعي"); pg.click(".tabs >> text=فصولي"); pg.click(".pick .row >> text=الصف 4 A"); pg.click(".seg >> text=الخطة"); pg.wait_for_selector("textarea"); assert "الأسبوع 11" in pg.inner_text(".wkbar"), "the week he was on in the marks stays"; pg.click(".wkbar >> text=الأسبوع اللي بعده"); pg.wait_for_selector("text=مسودة: الأسر مش شايفاها")
    assert "الأسبوع 12" in pg.inner_text(".wkbar") and pg.input_value("textarea") == "Page 3" and pg.is_visible("text=مسودة: الأسر مش شايفاها"), "the draft he wrote, shown as a draft"
    assert pg.locator(".pl-row").count() == 2, "one alert and one link"
    shot(pg, "19-teacher-plan")
    pg.fill("textarea", "Page 3\n  Exercise   5  \n"); pg.click("text=أضف تنبيه"); pg.locator(".pl-row").nth(1).locator("input").nth(1).fill("2026-12-10"); pg.click(".btn >> text=نشر للأسر"); pg.wait_for_selector("text=اكتب عنوان")
    pg.locator(".pl-row").nth(1).locator("input").first.fill("Unit test")
    pg.locator(".pl-row").nth(2).locator("button").click(); assert pg.locator(".pl-row").count() == 2, "a row can be removed"
    pg.click("text=أضف رابط"); pg.locator(".pl-row").nth(2).locator("input").first.fill("Khan"); pg.locator(".pl-row").nth(2).locator("input").nth(1).fill("khan.org"); pg.click(".btn >> text=نشر للأسر"); pg.wait_for_selector("text=لازم يبدأ بـ https")
    assert not any(x[0] == "POST" and x[1].startswith("/rest/v1/week_plans") for x in seen), "nothing is sent while a box is wrong"
    pg.locator(".pl-row").nth(2).locator("input").nth(1).fill("https://khan.org/x"); pg.click(".btn >> text=نشر للأسر"); pg.wait_for_selector("text=منشورة للأسر")
    got = DB["week_plans"]; assert len(got) == 1 and got[0]["approved"] is True and got[0]["homework"] == ["Page 3", "Exercise 5"], got
    assert got[0]["quiz_alerts"] == [{"title": "Quiz", "text": "Quiz · 2026-12-06", "date": "2026-12-06"}, {"title": "Unit test", "text": "Unit test · 2026-12-10", "date": "2026-12-10"}], got[0]["quiz_alerts"]
    assert got[0]["material"] == [{"title": "Khan", "url": "https://khan.org/x"}] and got[0]["subject"] == "Math" and (got[0]["trimester"], got[0]["week"]) == (1, 1), got[0]
    pg.click(".btn >> text=حفظ كمسودة"); pg.wait_for_selector("text=مسودة: الأسر مش شايفاها"); assert DB["week_plans"][0]["approved"] is False, "saving as a draft takes it back from the families"
    pg.click(".wkbar >> text=الأسبوع اللي قبله"); pg.wait_for_selector("text=لسه ما اتكتبتش خطة"); assert pg.input_value("textarea") == "" and pg.locator(".pl-row").count() == 0, "another week is empty"
    TDB["refuse"] = True; pg.fill("textarea", "x"); pg.click(".btn >> text=نشر للأسر"); pg.wait_for_selector("text=السيرفر مارضيش"); TDB["refuse"] = False
    DB["week_plans"][:] = snap_w; pg.clock.resume()
    # his announcements: for the families or the whole school, his name at the end, nothing for the website, his own to delete
    snap_a = list(DB["announcements"]); DB["announcements"][:] = []; TDB["refuse"] = False; seen.clear()
    pg.click(".tabs >> text=إعلانات"); pg.wait_for_selector("text=لسه ما نشرتش إعلانات"); shot(pg, "20-teacher-news")
    pg.click(".btn.primary >> text=نشر الإعلان"); pg.wait_for_selector("text=اكتب عنوان ونص"); assert not DB["announcements"], "nothing is sent without a title and a text"
    pg.fill("input[aria-label=العنوان]", "Sports day"); pg.fill("textarea", "Bring a bottle"); pg.select_option("select", "all"); pg.fill("input[type=date]", "2027-01-20")
    pg.click(".btn.primary >> text=نشر الإعلان"); pg.wait_for_selector(".card:has-text('Sports day')")
    a = DB["announcements"]; assert len(a) == 1 and len(a[0]["id"]) == 36 and a[0]["audience"] == "all" and a[0]["ends_on"] == "2027-01-20" and a[0]["body"] == "Bring a bottle\n\n— Mr Ahmed", a
    assert not {"on_website", "image_path", "image_path_en"} & set(a[0]), "nothing for the website or a picture is ever sent"
    assert pg.is_visible(".card:has-text('Sports day') >> text=المدرسة كلها") and pg.is_visible(".card:has-text('Sports day') >> text=لحد"), "its audience and its end"
    assert pg.input_value("input[aria-label=العنوان]") == "", "the form is empty again for the next one"
    TDB["refuse"] = True; pg.fill("input[aria-label=العنوان]", "Late"); pg.fill("textarea", "x"); pg.click(".btn.primary >> text=نشر الإعلان"); pg.wait_for_selector("text=السيرفر مارضيش النشر"); TDB["refuse"] = False; assert len(DB["announcements"]) == 1
    pg.once("dialog", lambda d: d.accept()); pg.click(".card:has-text('Sports day') >> text=مسح"); pg.wait_for_selector(".card:has-text('Sports day')", state="detached"); assert not DB["announcements"]
    DB["announcements"][:] = snap_a
    pg.click(".tabs >> text=أسبوعي"); pg.wait_for_selector(".days")
    pg.click("#lang"); pg.wait_for_selector("text=Cover lessons for you"); pg.click("#signout"); pg.wait_for_selector(".lp_root")        # on the site: back to the school page (the Android app goes to the sign-in)
    assert not errs, errs; pg.context.close()
    WEEK["old"] = True                                                                      # a school server that has not been updated: a clear message, not a broken page
    pg, errs = fresh(b, 390); pg.fill("#em", "t@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector("text=سيرفر المدرسة محتاج تحديث")
    assert not errs, errs; pg.context.close(); WEEK["old"] = False
    # ------------------------------------------------ the link in the "forgot password" email: a new password screen, then straight in
    ROLE["v"] = "parent"; seen.clear(); pg, errs = fresh(b, 1280)
    pg.goto(f"http://127.0.0.1:{site.server_port}/index.html#access_token=e30.e30.x&refresh_token=RT&expires_in=3600&type=recovery")
    pg.reload(); pg.wait_for_selector("text=اكتب كلمة سر جديدة"); assert "access_token" not in pg.url, "the token must not stay in the address"; shot(pg, "14-new-password")
    pg.fill("#np1", "short"); pg.fill("#np2", "short"); pg.click("button[type=submit]"); pg.wait_for_selector("text=8 حروف")
    pg.fill("#np1", "longenough1"); pg.fill("#np2", "different11"); pg.click("button[type=submit]"); pg.wait_for_selector("text=مش زي بعض")
    pg.fill("#np2", "longenough1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1")
    assert any(x[0] == "PUT" and x[2] == {"password": "longenough1"} for x in seen), "the new password was not sent"
    pg.goto(f"http://127.0.0.1:{site.server_port}/index.html#error=access_denied&error_code=otp_expired"); pg.reload(); pg.wait_for_selector("text=رابط الاستعادة انتهى")
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ opening the site with an old access token: ONE refresh, and the family stays signed in
    ROLE["v"] = "parent"; ROT.update(on=True, valid={"RT-old"}, n=0); seen.clear(); pg, errs = fresh(b, 390)
    pg.evaluate("""localStorage.setItem('sess', JSON.stringify({access: 'x', refresh: 'RT-old', exp: 1, uid: 'u-parent', email: 'p@x.com'}))""")
    pg.reload(); pg.wait_for_selector(".hero h1", timeout=8000); assert not pg.evaluate("window.__lp"), "a family with a saved session must never see the public page, not even for a moment"
    refreshes = [x for x in seen if x[0] == "POST" and "grant_type=refresh_token" in x[1]]
    assert len(refreshes) == 1, f"the many requests of one opening must share one refresh, not {len(refreshes)}"
    assert "RT1" in pg.evaluate("localStorage.getItem('sess')"), "the new refresh token must be kept"
    pg.reload(); pg.wait_for_selector(".hero h1")                                            # and still signed in the next time
    # a phone that wakes up: the timers of the open site fire together, the access token has run out, and each of them wants a refresh at the same moment
    seen.clear()
    r = pg.evaluate("""async () => { const m = await import('/js/core.js'); const s = m.store.get(); m.store.set({...s, exp: 1});
        try { await Promise.all([1, 2, 3, 4].map(() => m.api('GET', '/rest/v1/profiles?select=role&limit=1'))); return 'ok'; } catch (e) { return 'failed: ' + e.message; } }""")
    assert r == "ok", r
    assert len([x for x in seen if x[0] == "POST" and "grant_type=refresh_token" in x[1]]) == 1, "four requests at once must share ONE refresh"
    assert pg.evaluate("!!localStorage.getItem('sess')"), "the family must still be signed in"
    ROT["on"] = False; assert not errs, errs; pg.context.close()
    # ------------------------------------------------ an IT account has nothing here (a teacher and an administrator who teaches get their week, above): told plainly where to go
    ROLE["v"] = "it"; pg, errs = fresh(b, 1280); pg.fill("#em", "t@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector("text=حساب إدارة أو IT")
    # ------------------------------------------------ wrong codes: told plainly, and a locked account is told to ask the school
    ROLE.update(v="parent", nokids=True); pg, errs = fresh(b, 390)
    pg.click("text=أول مرة"); pg.fill("input[type=email]", "n@x.com"); pg.fill("input[type=password]", "password1"); pg.fill("#cd", "WRONG-000"); pg.click("button[type=submit]")
    pg.wait_for_selector("text=الكود مش صح")
    pg.fill(".card input[dir=ltr]", "OLD-00000"); pg.click("text=إضافة"); pg.wait_for_selector("text=انتهت صلاحيته")      # an old printed code is not "wrong": it says to ask for a new one
    pg.fill(".card input[dir=ltr]", "LOCK-0000"); pg.click("text=إضافة"); pg.wait_for_selector("text=اتقفل")
    # ------------------------------------------------ a new family with nothing published yet: the cards say what will appear, the loading screen is the app's
    ROLE.update(v="parent", nokids=False)
    for name in ("publications", "week_plans", "announcements", "threads", "messages", "class_timetable"): DB[name] = []
    pg, errs = fresh(b, 1920)
    assert pg.is_visible(".boot img[src='img/logo-mark.png']") or pg.query_selector(".boot") is None, "the first screen must be the same logo loading screen as the app"
    pg.fill("#em", "p@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1")
    pg.wait_for_selector(".hollow"); assert pg.locator(".hollow").count() == 4, "each empty card must say what will appear there"; shot(pg, "15-empty-home")
    assert pg.is_visible(".hero-chips .chip.green"), "the home page says which term and week it is"
    nav(pg, "الدراسة"); sub(pg, "جدول الحصص"); pg.wait_for_selector("text=جدول الفصل لسه مش موجود"); nav(pg, "الرئيسية")
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on a wide screen"
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ a child whose year holds more than 1000 mark rows: every row is read, page by page, none twice
    DB["grades"] = [{"student_code": "s1", "trimester": 1 + i // 400, "week": 1 + (i % 400) // 10, "subject": f"S{i % 10}", "item": f"i{i}", "score": 5, "max_score": 10} for i in range(1008)]
    ROLE["v"] = "parent"; pg, errs = fresh(b, 1280); pg.fill("#em", "p@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1")
    got = pg.evaluate("""async () => { const d = await import('/js/data.js'); const r = await d.grades({code: 's1', class_id: 'c1'}); return [r.length, new Set(r.map(x => x.item)).size]; }""")
    assert got == [1008, 1008], f"a child's 1008 mark rows must all be read once, got {got}"
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ the school page has no news block any more and asks the server for nothing (the announcements stay in the portal and the programs)
    seen.clear(); DB["public_news"] = [{"id": "n1", "title": "افتتاح المعمل", "body": "x", "title_en": "Lab opening", "body_en": "", "image_path": "pics/a.jpg", "image_path_en": "", "starts_on": "2026-11-29", "created_at": "2026-11-29T07:00:00Z"}]
    pg, errs = fresh(b, 390, landing=True); pg.wait_for_selector(".lp_root"); pg.wait_for_timeout(700)
    assert pg.locator("#news, .lp_news, .lp_nw").count() == 0 and not pg.is_visible("text=افتتاح المعمل") and not pg.is_visible("text=إعلانات المدرسة"), "the school page shows no announcements"
    assert not pg.locator("a[href='#news']").count(), "and has no link to them"
    assert not [x for x in seen if "public_news" in x[1] or "announcements" in x[1] or "/storage/" in x[1]], "the school page reads no announcement and no picture of one"
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "sideways scroll at 390px"
    pg.click(".lp_lang"); pg.wait_for_selector("a[href='#contact'] >> text=Contact", state="attached"); assert not pg.locator("text=News").count() and not pg.locator("text=Lab opening").count(), "no news in English either"
    assert not errs, errs; pg.context.close(); DB["public_news"] = []
    # ------------------------------------------------ the school page: a family and a teacher apply; nobody is signed in and only a row is added
    seen.clear(); pg, errs = fresh(b, 390, landing=True); pg.wait_for_selector(".lp_root"); pg.wait_for_timeout(500)
    assert not [x for x in seen if "applications" in x[1]], "the form sends nothing until it is submitted"
    pg.click(".lp_apcard [data-apply=student]"); pg.wait_for_selector("#ap_name")
    pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=اكتب الاسم ورقم تليفون صحيح"); assert not [x for x in seen if x[0] == "POST"], "an empty form is not sent"
    pg.fill("#ap_name", "  عمر   أحمد "); pg.fill("#ap_guardian", "أحمد علي"); pg.select_option("#ap_want", "KG2"); pg.fill("#ap_phone", "01012345678"); pg.fill("#ap_notes", "نبدأ في سبتمبر")
    pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=جاوب على سؤال الاحتياجات الخاصة"); assert not DB["applications"], "the special-needs question must be answered"
    pg.select_option("#ap_support", "inclusion")
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow on the phone (application form)"; shot(pg, "15a-apply-form")
    pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=وصلنا طلبك")
    assert DB["applications"] == [{"kind": "student", "name": "عمر أحمد", "guardian": "أحمد علي", "phone": "01012345678", "email": "", "want": "KG2", "notes": "نبدأ في سبتمبر", "support": "inclusion"}], DB["applications"]
    pg.click(".lp_apform button >> text=إغلاق"); assert pg.is_hidden("#lp_apbox"), "the form closes"
    NOSUP["v"] = True; pg.click(".lp_apcard [data-apply=student]"); pg.wait_for_selector("#ap_name")          # a server without part 38: the answer is kept in the notes
    pg.fill("#ap_name", "سلمى خالد"); pg.select_option("#ap_want", "KG1"); pg.select_option("#ap_support", "special_class"); pg.fill("#ap_phone", "01055555555"); pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=وصلنا طلبك")
    assert "support" not in DB["applications"][-1] and "فصل خاص" in DB["applications"][-1]["notes"], DB["applications"][-1]; NOSUP["v"] = False; DB["applications"].pop()
    pg.click(".lp_apform button >> text=إغلاق")
    pg.click(".lp_apcard [data-apply=teacher]"); pg.wait_for_selector("#ap_want"); assert not pg.locator("#ap_guardian").count(), "a teacher is not asked for a parent"
    pg.fill("#ap_name", "منى سعيد"); pg.fill("#ap_want", "رياضيات"); pg.fill("#ap_phone", "+20 111 222 3333"); pg.fill("#ap_email", "m@x.com")
    pg.evaluate("document.querySelector('.lp_trap').value = 'http://spam'"); pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=وصلنا طلبك")
    assert len(DB["applications"]) == 1, "a robot (the hidden box is filled) is thanked and nothing is sent"
    pg.click(".lp_apform button >> text=إغلاق"); pg.click(".lp_apcard [data-apply=teacher]"); pg.wait_for_selector("#ap_want")
    pg.fill("#ap_name", "منى سعيد"); pg.fill("#ap_want", "رياضيات"); pg.fill("#ap_phone", "+20 111 222 3333"); pg.fill("#ap_email", "m@x.com")
    BUSY["v"] = True; pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=الطلبات كتير دلوقتي"); assert pg.is_enabled(".lp_apform button[type=submit]"), "he can try again"
    BUSY["v"] = False; pg.click(".lp_apform button[type=submit]"); pg.wait_for_selector("text=وصلنا طلبك")
    assert DB["applications"][-1] == {"kind": "teacher", "name": "منى سعيد", "guardian": "", "phone": "+20 111 222 3333", "email": "m@x.com", "want": "رياضيات", "notes": ""}, DB["applications"][-1]
    pg.click(".lp_lang"); pg.wait_for_selector(".lp_apcard >> text=Student Admission"); pg.click(".lp_apcard [data-apply=student]"); pg.wait_for_selector("text=Student's full name")
    assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), "overflow in English (application form)"
    assert not [x for x in seen if x[0] in ("GET", "PATCH", "DELETE") and "applications" in x[1]], "the school page never reads or changes an application"
    assert not errs or all("429" in x for x in errs), errs; pg.context.close(); DB["applications"].clear()
    # ------------------------------------------------ the Android back button steps back through the screens and closes the app only from the first one
    DB["threads"] = [{"id": "th1", "kind": "parent_teacher", "teacher_id": TEACHER, "student_code": "s1", "last_at": "2026-11-20T10:00:00Z"}]
    ROLE.update(v="parent", nokids=False); pg, errs = fresh(b, 390, landing=True)
    pg.add_init_script("window.Capacitor = {Plugins: {App: {addListener: (e, f) => { if (e === 'backButton') window.__back = f; }, exitApp: () => { window.__exited = (window.__exited || 0) + 1; }}}};")
    pg.reload(); pg.wait_for_selector(".lp_root")
    back = lambda: pg.evaluate("window.__back()") or pg.wait_for_timeout(250)
    exited = lambda: pg.evaluate("window.__exited || 0")
    pg.evaluate("location.hash = 'login'"); pg.wait_for_selector("#em")
    pg.click("text=أول مرة"); pg.wait_for_selector("#cd")
    back(); pg.wait_for_selector("#em"); assert not pg.is_visible("#cd") and exited() == 0, "back from the sign-up goes to the sign-in"
    back(); pg.wait_for_selector(".lp_root"); assert exited() == 0, "back from the sign-in goes to the school's page"
    back(); assert exited() == 1, "back from the first screen closes the app"
    pg.evaluate("location.hash = 'login'"); pg.wait_for_selector("#em"); pg.fill("#em", "p@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1")
    nav(pg, "التواصل"); pg.wait_for_selector(".thread"); pg.click(".thread"); pg.wait_for_selector(".chat-head")
    back(); pg.wait_for_selector(".thread"); assert not pg.is_visible(".chat-head"), "back closes the open conversation first"
    back(); pg.wait_for_selector(".hero h1"); assert exited() == 1, "then back goes to the page the person came from (Home)"
    nav(pg, "الدراسة"); pg.wait_for_selector(".sub"); week = pg.inner_text(".sub [aria-current=page]"); sub(pg, "جدول الحصص"); pg.wait_for_selector("text=جدول الفصل لسه مش موجود")
    back(); pg.wait_for_function("(w) => document.querySelector('.sub [aria-current=page]').innerText === w", arg=week); back(); pg.wait_for_selector(".hero h1"); assert exited() == 1
    back(); assert exited() == 2, "from Home the app closes"
    assert not errs, errs; pg.context.close()
    # ------------------------------------------------ a session the server really ended says so; signing out on purpose does not
    ROLE.update(v="parent", nokids=False); pg, errs = fresh(b, 390)
    pg.wait_for_selector("#em"); pg.fill("#em", "p@x.com"); pg.fill("#pw", "password1"); pg.click("button[type=submit]"); pg.wait_for_selector(".hero h1")
    ROT.update(on=True, valid=set(), n=0)                                                    # from now on every refresh token is refused
    pg.context.clock.set_fixed_time("2026-11-30T14:00:00"); pg.reload()
    pg.wait_for_selector("#em"); pg.wait_for_selector("text=الجلسة خلصت"), "the sign-in screen says the session ended"
    ROT.update(on=False)
    assert not errs, errs; pg.context.close()
    # the Android app opens on the sign-in, not on the school page
    ctx2 = b.new_context(viewport={"width": 390, "height": 800}); pg2 = ctx2.new_page(); errs2 = []; watch(pg2, errs2, ignore=("Failed to load resource",))
    ctx2.add_init_script("window.Capacitor = { isNativePlatform: () => true, Plugins: {} };")
    pg2.route("**/config.js", lambda r: r.fulfill(body=f'window.PORTAL={{url:"http://127.0.0.1:{fake.server_port}",key:"K"}};', content_type="text/javascript"))
    pg2.goto(f"http://127.0.0.1:{site.server_port}/index.html"); pg2.wait_for_selector("#em"); assert pg2.locator(".lp_root").count() == 0, "the Android app must not open on the school page"; ctx2.close()
    b.close()
import time
print(f"portal ok ({time.perf_counter() - T0:.0f}s)")
