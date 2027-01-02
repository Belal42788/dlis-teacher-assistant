import { h, icon, confirmBox, modal, toast } from "./dom.js";
import { api, guarded, inPage, readsFor, warm } from "./api.js";
import { t, setLang, hasKey, loadLang } from "./i18n.js";
import { applyFontSize, applyDensity } from "./fontsize.js";
import { applyMotion, play } from "./motion.js";
import { state } from "./state.js";
import { installValidation } from "./components/validate.js";
import { startWizard } from "./wizard.js";
import { renderToday } from "./pages/today.js";
import { openQuick } from "./components/quick.js";
import { showWhatsNew } from "./components/whatsnew.js";
import { drawAiBall, showAiBall } from "./components/ai_ball.js";
import { mailDeveloper } from "./components/dev_mail.js";
import { hostEl as noticeHost, watchSchoolChanges, checkNow as checkSchoolChanges } from "./components/school_notice.js";
import { startReminders } from "./reminders.js";

installValidation();   // every action button first checks the fields around it

const root = document.getElementById("app");

// Windows app window without the system title bar: draw a slim one in the school colours.
function tbIcon(inner) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 10 10");
  s.innerHTML = inner;
  return s;
}

function drawTitlebar() {
  if (!state.boot?.frameless || document.getElementById("titlebar")) return;
  const call = (m) => window.pywebview?.api?.[m]?.();
  document.body.classList.add("has-titlebar");
  document.body.prepend(h("div", { id: "titlebar", class: "titlebar", dir: "ltr", onDblclick: (e) => { if (!e.target.closest(".tb-btns")) call("toggle_maximize"); },
    onMousedown: (e) => { if (e.button === 0 && !e.target.closest(".tb-btns")) call("start_drag"); } },
    h("span", { class: "tb-mark" }, h("img", { src: "/resources/logo-mark.png", alt: "" })),
    h("span", { class: "tb-title" }, "DLIS Teacher Assistant"),
    h("span", { class: "tb-btns" },
      h("button", { class: "tb-btn", "aria-label": "Minimize", onClick: () => call("minimize") }, tbIcon('<path d="M1 5h8"/>')),
      h("button", { class: "tb-btn", "aria-label": "Maximize", onClick: () => call("toggle_maximize") }, tbIcon('<rect x="1.5" y="1.5" width="7" height="7"/>')),
      h("button", { class: "tb-btn close", "aria-label": "Close", onClick: () => call("close") }, tbIcon('<path d="M1.5 1.5l7 7M8.5 1.5l-7 7"/>')))));
}
const PAGES = [
  { id: "today", icon: "today", group: "day", render: renderToday },
  { id: "timetable", icon: "timetable", group: "day", load: () => import("./pages/timetable.js").then((m) => m.renderTimetable) },
  { id: "calendar", icon: "calendar", group: "day", load: () => import("./pages/calendar.js").then((m) => m.renderCalendar) },
  { id: "tasks", icon: "tasks", group: "day", load: () => import("./pages/tasks.js").then((m) => m.renderTasks) },
  { id: "reminders", nav: "tasks", load: () => import("./pages/reminders.js").then((m) => m.renderReminders) },
  { id: "scheme", icon: "list", group: "prepare", load: () => import("./pages/scheme.js").then((m) => m.renderScheme) },
  { id: "docs", icon: "file", group: "prepare", load: () => import("./pages/docs.js").then((m) => m.renderDocs) },
  { id: "tools", nav: "docs", load: () => import("./pages/tools.js").then((m) => m.renderTools) },
  { id: "library", icon: "folder", group: "prepare", load: () => import("./pages/library.js").then((m) => m.renderLibrary) },
  { id: "bank", nav: "library", load: () => import("./pages/bank.js").then((m) => m.renderBank) },
  { id: "chat", icon: "spark", group: "prepare", load: () => import("./pages/chat.js").then((m) => m.renderChat) },
  { id: "classes", icon: "classes", group: "classes", load: () => import("./pages/classes.js").then((m) => m.renderClasses) },
  { id: "log", nav: "classes", load: () => import("./pages/log.js").then((m) => m.renderLog) },
  { id: "progress", nav: "classes", load: () => import("./pages/progress.js").then((m) => m.renderProgress) },
  { id: "grades", nav: "classes", load: () => import("./pages/grades.js").then((m) => m.renderGrades) },
  { id: "resultsadmin", nav: "classes", load: () => import("./pages/results_admin.js").then((m) => m.renderResultsAdmin) },
  { id: "results", nav: "classes", load: () => import("./pages/results.js").then((m) => m.renderResults) },
  { id: "behavior", nav: "classes", load: () => import("./pages/behavior.js").then((m) => m.renderBehavior) },
  { id: "seating", nav: "classes", load: () => import("./pages/seating.js").then((m) => m.renderSeating) },
  { id: "insights", nav: "classes", load: () => import("./pages/insights.js").then((m) => m.renderInsights) },
  { id: "messages", icon: "mail", group: "comm", load: () => import("./pages/messages.js").then((m) => m.renderMessages) },
  { id: "announcements", icon: "megaphone", group: "comm", load: () => import("./pages/announcements.js").then((m) => m.renderAnnouncements) },
  { id: "admin", icon: "user", group: "admin", need: "admin", load: () => import("./pages/admin.js").then((m) => m.renderAdmin) },
  { id: "classtt", icon: "timetable", group: "admin", need: "admin", load: () => import("./pages/class_timetables.js").then((m) => m.renderClassTimetables) },
  { id: "cover", icon: "user", group: "admin", need: "admin", load: () => import("./pages/cover.js").then((m) => m.renderCover) },
  { id: "applications", icon: "mail", group: "admin", need: "admin", load: () => import("./pages/applications.js").then((m) => m.renderApplications) },
  { id: "department", icon: "tasks", group: "dept", need: "head", load: () => import("./pages/followup.js").then((m) => m.renderDepartment) },
  { id: "followup", icon: "tasks", group: "admin", need: "admin", load: () => import("./pages/followup.js").then((m) => m.renderFollowup) },
  { id: "settings", icon: "settings", group: "end", load: () => import("./pages/settings.js").then((m) => m.renderSettings) },
  { id: "help", icon: "help", group: "end", load: () => import("./pages/help.js").then((m) => m.renderHelp) },
];

let mode = "";          // "wizard" | "app"
let lastHash = "";

async function boot(forceWizardStep) {
  state.boot = await api.get("/api/bootstrap");
  if (state.boot.language) await setLang(state.boot.language);
  else await loadLang("en");          // the first wizard step (choose a language) is drawn in English
  drawTitlebar();
  if (!state.boot.language) return startWizard(root, () => boot(), "language");
  if (state.boot.folder_missing && !forceWizardStep) return folderMissingScreen(state.boot.folder_missing);
  if (!state.boot.data_folder) return startWizard(root, () => boot(), "folder");
  if (state.boot.data_locked && !forceWizardStep) return dataLockedScreen(state.boot.data_locked, state.boot.data_folder);
  if (!state.boot.setup_done || forceWizardStep) {
    // «work with a school or alone» is asked once; if setup was cut off before it was answered, it is asked again (otherwise the teacher could finish with no school at all)
    const asked = forceWizardStep || ((await api.get("/api/cloud").catch(() => ({ mode: "x" }))).mode ? "about" : "account");
    return startWizard(root, () => boot(), asked);
  }
  state.settings = state.boot.settings;
  mode = "app";
  drawShell();
  showProblems(state.boot.problems || []);
  if (state.boot.upgraded_from) { const n = h("div", { class: "notice", role: "status" }, icon("info"), h("div", { class: "grow" }, t("upgraded_note")), h("button", { class: "btn small", onClick: () => n.remove() }, t("ok"))); document.body.append(n); }
  api.get("/api/cloud").then((c) => {
    paintNet(c);
    if (c.signed_in) api.post("/api/cloud/check", {}).then(paintNet).catch(() => {});
    if (c.signed_in && c.role && !c.it) watchUnread();
    const today = new Date().toISOString().slice(0, 10);
    if (c.signed_in && (c.role === "teacher" || c.role === "admin")) {
      const push = () => api.post("/api/status/push", {}).catch(() => {});
      if (localStorage.getItem("pushed") !== today) { localStorage.setItem("pushed", today); push(); }
      setInterval(push, 20 * 60 * 1000);      // what was done today reaches the administration while the program is open, not only at the next start
    }
  }).catch(() => {});
  startReminders();
  checkForUpdate();
  if ((state.boot.whats_new || []).length) showWhatsNew(state.boot.whats_new);
  await route();
  document.body.dataset.booted = "1";      // the shell is drawn and the first page has rendered (the browser check scripts wait for this instead of a fixed pause)
}

// The data folder is not reachable (OneDrive paused, drive unplugged...): never silently start from scratch.
function folderMissingScreen(path) {
  mode = "";
  root.replaceChildren(h("div", { class: "wiz" }, h("div", { class: "wiz-body" }, h("div", { class: "page narrow" },
    h("div", { class: "banner warn" }, icon("warn"), h("div", {}, h("b", {}, t("folder_missing_title")), h("div", { class: "dir-ltr small" }, path), h("p", {}, t("folder_missing_lead")))),
    h("div", { class: "row" },
      h("button", { class: "btn primary", onClick: () => location.reload() }, t("folder_missing_retry")),
      h("button", { class: "btn", onClick: () => boot("folder") }, t("folder_missing_other")))))));
}

// What a page looks like while it loads (only shown when loading is slow).
function skeleton() {
  const bar = (w, hgt = "1rem") => h("div", { class: "skel-bar", style: { width: w, height: hgt } });
  return h("div", { class: "page skeleton", "aria-hidden": "true" }, bar("38%", "1.8rem"), bar("62%"),
    h("div", { class: "skel-card" }, bar("30%"), bar("92%"), bar("84%")),
    h("div", { class: "skel-card" }, bar("26%"), bar("90%"), bar("70%")));
}

// "A newer version is out": a clear notice the moment the program opens, with «Update now» inside the program itself (it never blocks anything; «Later» hides it for that version).
// In an installed program «Update now» fetches the installer, the program checks it, closes, and the new version opens by itself.
// Where the program cannot install by itself (running from the source, or no installer for this computer) the button opens the download page instead.
function checkForUpdate() {
  api.get("/api/update").then((u) => {
    if (!u.available) return;
    const status = h("div", { class: "small", "aria-live": "polite" });
    const nowBtn = h("button", { class: "btn primary", onClick: () => (u.install ? install() : guarded(() => api.post("/api/open-url", { url: u.url }))) }, icon("download"), u.install ? t("upd_now") : t("upd_get"));
    const laterBtn = h("button", { class: "btn", onClick: () => { api.post("/api/update/dismiss", { version: u.version }).catch(() => {}); box.remove(); } }, t("upd_later"));
    const pageBtn = h("button", { class: "btn", hidden: true, onClick: () => guarded(() => api.post("/api/open-url", { url: u.url })) }, t("upd_page"));   // shown only when the update by itself did not work
    const busy = (on) => { for (const b of [nowBtn, laterBtn]) b.disabled = on; };
    async function install() {
      busy(true);
      const fail = (code) => { status.textContent = t(`err_${code}`); pageBtn.hidden = false; busy(false); };
      try { await api.post("/api/update/install", {}); } catch (e) { return fail(e.code || "update_download_failed"); }
      for (;;) {
        await new Promise((r) => setTimeout(r, 700));
        let p; try { p = await api.get("/api/update/progress"); } catch { return fail("update_download_failed"); }
        if (p.state === "error") return fail(p.error);
        if (p.state === "ready") break;
        status.textContent = t("upd_downloading", { n: p.total ? Math.min(99, Math.round((100 * p.done) / p.total)) : 0 });
      }
      status.textContent = t("upd_installing");
      try { const r = await api.post("/api/update/launch", {}); status.textContent = r.quits ? t("upd_installing") : t("upd_mac_next"); if (!r.quits) busy(false); }
      catch (e) { fail(e.code || "update_download_failed"); }
    }
    const box = h("div", { class: "notice update-now", role: "alertdialog", "aria-label": t("upd_title", { v: u.version }) }, icon("info"),
      h("div", { class: "grow" }, h("b", {}, t("upd_title", { v: u.version })), u.notes ? h("div", { class: "small" }, u.notes) : null,
        u.install ? h("div", { class: "small muted" }, t("upd_safe")) : null, status), h("div", { class: "upd-btns" }, nowBtn, pageBtn, laterBtn));
    document.body.append(box);
    nowBtn.focus();
  }).catch(() => {});
}

// The folder was made by a newer app, or its upgrade stopped: nothing is saved, so nothing can be damaged.
function dataLockedScreen(why, path) {
  mode = "";
  root.replaceChildren(h("div", { class: "wiz" }, h("div", { class: "wiz-body" }, h("div", { class: "page narrow" },
    h("div", { class: "banner warn" }, icon("warn"), h("div", {}, h("b", {}, t(why === "newer" ? "locked_newer_title" : "locked_failed_title")), h("div", { class: "dir-ltr small" }, path), h("p", {}, t(why === "newer" ? "locked_newer_lead" : "locked_failed_lead")))),
    h("div", { class: "row" },
      h("button", { class: "btn primary", onClick: () => location.reload() }, t("folder_missing_retry")),
      h("button", { class: "btn", onClick: () => boot("folder") }, t("folder_missing_other")))))));
}

function showProblems(list) {
  if (!list.length) return;
  const files = [...new Set(list.map((p) => p.file))].join(", ");
  const lost = list.some((p) => !p.restored);
  const box = h("div", { class: `notice ${lost ? "bad" : ""}`, role: "alert" }, icon("warn"),
    h("div", { class: "grow" }, h("b", {}, t(lost ? "problem_lost" : "problem_restored")), h("div", { class: "small dir-ltr" }, files)),
    h("button", { class: "btn small", onClick: () => box.remove() }, t("ok")));
  document.body.append(box);
}

function feedbackDialog() {
  const text = h("textarea", { rows: 5, maxlength: 1500, placeholder: t("fb_ph") });
  const page = shownPage;
  modal({ title: t("fb_title"), body: h("div", {}, h("p", { class: "muted small" }, t("fb_lead")), text),
    actions: [
      { label: t("fb_export"), onClick: async () => { const r = await guarded(() => api.post("/api/feedback/export", {})); if (r) await guarded(() => api.post("/api/open", { path: r.path })); return false; }, close: false },
      { label: t("fb_mail"), onClick: async () => { await mailDeveloper(text.value, page); return false; }, close: false },
      { label: t("save"), kind: "primary", onClick: async () => { if (!text.value.trim()) return false; const r = await guarded(() => api.post("/api/feedback", { page, text: text.value })); if (!r) return false; toast(t("saved")); } }] });
}

// Ctrl+K (or Cmd+K) opens the quick search from anywhere inside the app
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.code === "KeyK" || String(e.key).toLowerCase() === "k") && mode === "app") { e.preventDefault(); openQuick(PAGES); }
});

const GROUPS = ["day", "prepare", "classes", "comm", "dept", "admin"];      // «dept» is shown to a head of department only and «admin» to the administration only; «classes» and «comm» (messages and announcements) are for everybody
const GROUP_NEED = { dept: "head", admin: "admin" };
let openGroup = "day";
// The bar on top has the three groups; the pages of the open group are listed under it, so every page is visible without scrolling anything.
function setGroup(g) {
  openGroup = g;
  document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.group === g)));
  document.querySelectorAll(".sub a").forEach((a) => a.classList.toggle("off", a.dataset.group !== g));
}
// The little number on «الرسائل»: unread MESSAGES (not conversations). The page itself reports changes straight away; the background check below keeps it up to date.
const setUnread = (n) => { state.msgUnread = n || 0; document.querySelectorAll('.nav a[data-page="messages"] .nav-dot, .tab[data-group="comm"] .nav-dot').forEach((el) => { el.textContent = n > 99 ? "99+" : String(n || ""); el.hidden = !n; }); };
document.addEventListener("ms-unread", (e) => setUnread(e.detail));
// The little numbers of the administration: on «لوحة الإدارة» the sensitive steps by the OTHER administrators that this person has not looked at (a family linked, a new password, a role,
// codes printed ...); on «البديل» the leave requests that still wait for an answer; on the «الإدارة» tab the two together.
const dotText = (els, n) => els.forEach((el) => { el.textContent = n > 99 ? "99+" : String(n || ""); el.hidden = !n; });
const paintAdminDots = () => {
  dotText(document.querySelectorAll('.nav a[data-page="admin"] .nav-dot'), state.adminUnseen || 0);
  dotText(document.querySelectorAll('.nav a[data-page="cover"] .nav-dot'), state.leavePending || 0);
  dotText(document.querySelectorAll('.nav a[data-page="applications"] .nav-dot'), state.applyNew || 0);
  dotText(document.querySelectorAll('.tab[data-group="admin"] .nav-dot'), (state.adminUnseen || 0) + (state.leavePending || 0) + (state.applyNew || 0));
};
const setAdminUnseen = (n) => { state.adminUnseen = n || 0; paintAdminDots(); };
document.addEventListener("ap-unseen", (e) => setAdminUnseen(e.detail));
document.addEventListener("lv-pending", (e) => { state.leavePending = e.detail || 0; paintAdminDots(); });
document.addEventListener("apply-pending", (e) => { state.applyNew = e.detail || 0; paintAdminDots(); });
let adminTimer = null;
function watchAdminUnseen() {
  if (adminTimer) return;
  const check = () => {
    api.get("/api/admin/unseen").then((d) => setAdminUnseen(d.n)).catch(() => {});
    api.get("/api/leave/pending").then((d) => document.dispatchEvent(new CustomEvent("lv-pending", { detail: d.n }))).catch(() => {});
    api.get("/api/apply/pending").then((d) => document.dispatchEvent(new CustomEvent("apply-pending", { detail: d.n }))).catch(() => {});
  };
  check(); adminTimer = setInterval(check, 2 * 60 * 1000);
}
let unreadTimer = null, noticeSeq = null;
// Asks the program's own copy of the messages every few seconds (no waiting for the school server: a worker inside the program does that).
// New messages and reports ring the notification area, show a message inside the program, and raise the numbers on the tab and on «اليوم».
function watchUnread() {
  if (unreadTimer) return;
  const check = () => api.get("/api/messages/notices" + (noticeSeq === null ? "" : `?since=${noticeSeq}`)).then((d) => {
    setUnread(d.unread_msgs || 0);
    document.dispatchEvent(new CustomEvent("ms-unread", { detail: d.unread_msgs || 0 }));
    const first = noticeSeq === null; noticeSeq = d.seq;
    if (!first) (d.events || []).forEach(announce);
    const rb = document.querySelector("[data-reports-dot]"); if (rb) { rb.textContent = d.reports || ""; rb.hidden = !d.reports; }
  }).catch(() => {});
  check(); unreadTimer = setInterval(check, 4000);
}
function announce(ev) {
  const title = ev.kind === "report" ? t("ms_notice_report") : `${t("ms_notice_title")} — ${ev.title}`;
  const reading = ev.kind === "msg" && location.hash.startsWith("#/messages") && document.hasFocus() && window.__openThread === ev.thread_id;   // already looking at that conversation
  if (!reading) {
    toast(ev.body ? `${title}: ${ev.body}` : title);
    try { window.pywebview?.api?.notify?.(title, ev.body || ""); } catch { /* a browser window has no notification area */ }
  }
}
let lastNet = null;
window.addEventListener("dlis-net", (e) => paintNet(e.detail));
// Paints the "connected to school server" chip and the admin-only nav links; re-run after every shell redraw.
function paintNet(c) {
  if (c) lastNet = c;
  if (c && c.signed_in && c.role && !c.it) watchUnread();
  if (c && c.signed_in && c.role === "admin") watchAdminUnseen();
  if (c && c.signed_in && c.role === "teacher" && !c.it) watchSchoolChanges(() => reloadApp());      // the administration's changes reach a connected teacher as a notice, never by themselves      // signing in after the program opened must start the message watcher too
  const n = lastNet; if (!n) return;
  document.querySelectorAll(".nav a[data-need], .tabs .tab[data-need]").forEach((a) => { a.hidden = !(n.signed_in && (a.dataset.need === "head" ? n.role === "teacher" && !!n.head_of : n.role === "admin")); });      // «head»: only a head of department sees the department page
  if (openGroup === "admin" && !(n.signed_in && n.role === "admin")) setGroup("day");
  document.querySelectorAll('.nav a[data-page="messages"]').forEach((a) => { a.hidden = !!n.it; });      // IT never sees the families' conversations   // only the teachers' follow-up hides; the other school-server pages say "not connected"
  const el = document.getElementById("net-chip"); if (!el) return; el.hidden = false;
  // "connected" only once the server accepted the saved sign-in; until then it says it is checking (it used to say connected from the saved file alone)
  const ok = n.signed_in && n.state === "ok";
  el.textContent = !n.signed_in ? `○ ${t("net_offline")}` : ok ? `● ${t("net_online")}` : n.state === "offline" ? `○ ${t("net_nointernet")}` : `◐ ${t("net_checking")}`;
  el.classList.toggle("on", ok);
}
function drawShell() {
  const s = state.settings;
  const link = (p) => h("a", { href: `#/${p.id}`, "data-page": p.id, "data-group": p.group, "data-need": p.need || null, hidden: p.need ? true : null, title: t(`nav_${p.id}`) }, icon(p.icon), h("span", {}, t(`nav_${p.id}`)), p.id === "messages" || p.id === "admin" || p.id === "cover" || p.id === "applications" ? h("b", { class: "nav-dot", hidden: true }) : null);
  root.replaceChildren(h("div", { class: "shell" },
    h("button", { class: "skip", type: "button", onClick: () => document.getElementById("main")?.focus() }, t("skip_main")),
    h("header", { class: "top" },
      h("div", { class: "brand" }, h("span", { class: "mark" }, h("img", { src: "/resources/logo-mark.png", alt: "" })), h("div", {}, h("b", {}, t("app_name")), h("small", {}, s.school_name))),
      h("div", { class: "tabs", role: "tablist", "aria-label": t("main_menu") }, GROUPS.map((g) => h("button", { class: "tab", role: "tab", type: "button", "data-group": g, "data-need": GROUP_NEED[g] || null, hidden: GROUP_NEED[g] ? true : null, "aria-selected": "false", onClick: () => setGroup(g) }, t(`grp_${g}`), g === "admin" || g === "comm" ? h("b", { class: "nav-dot", hidden: true }) : null))),
      h("div", { class: "tools" },
        h("button", { class: "quick-btn", type: "button", "aria-label": t("qk_btn"), onClick: () => openQuick(PAGES) }, icon("search"), h("span", {}, t("qk_btn")), h("kbd", {}, "Ctrl K")),
        h("a", { class: "net-chip", href: "#/settings", id: "net-chip", hidden: true }),
        h("div", { class: "nav" }, PAGES.filter((p) => p.group === "end").map(link)),
        h("div", { class: "who" }, h("b", {}, s.teacher_name || "—"), s.subject || ""))),
    h("nav", { class: "nav sub", "aria-label": t("main_menu") }, PAGES.filter((p) => p.icon && GROUPS.includes(p.group)).map(link)),
    noticeHost(),
    h("main", { class: "main", id: "main", tabindex: "-1" }),
    h("button", { class: "fb-btn", "aria-label": t("fb_title"), onClick: feedbackDialog }, t("fb_btn"))));
  drawAiBall(root.firstChild, (id) => { location.hash = `#/${id}`; });
  showAiBall((location.hash.replace(/^#\//, "") || "today").split("?")[0]);
  setGroup(openGroup);
  if (lastNet && lastNet.signed_in && lastNet.role === "teacher" && !lastNet.it) checkSchoolChanges();      // the shell was drawn again: the notice is drawn again too
}

// What was typed on a page is kept while the teacher visits another tab, and comes back when they return.
const DRAFT_PAGES = new Set(["docs", "tasks", "reminders", "log", "chat", "tools"]);
const drafts = new Map();
const fieldsOf = (main) => [...main.querySelectorAll("input, textarea, select")].filter((el) => el.type !== "password" && el.type !== "file" && el.type !== "button" && !el.closest("[data-nodraft]"));
function saveDraft(pageId) {
  const main = document.getElementById("main");
  if (!main || !pageId || !DRAFT_PAGES.has(pageId)) return;
  const fields = fieldsOf(main);
  if (!fields.length) return;
  drafts.set(pageId, {
    scroll: main.scrollTop,
    values: fields.map((el) => (el.type === "checkbox" || el.type === "radio" ? el.checked : el.value)),
    open: [...main.querySelectorAll("details")].map((d) => d.open),
  });
}
function restoreDraft(pageId) {
  const d = drafts.get(pageId), main = document.getElementById("main");
  if (!d || !main) return;
  const fields = fieldsOf(main);
  if (fields.length !== d.values.length) return;
  fields.forEach((el, i) => {
    const v = d.values[i];
    if (el.type === "checkbox" || el.type === "radio") { if (el.checked !== v) el.checked = v; return; }
    if (el.value === v || v === "") return;
    if (el.tagName === "SELECT" && location.hash.includes("?")) return; // opened from a link that picked a class/week
    el.value = v;
    if (el.tagName === "SELECT") { if (el.value === v) el.dispatchEvent(new Event("change", { bubbles: true })); }
    else el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  main.querySelectorAll("details").forEach((el, i) => { if (d.open[i] !== undefined) el.open = d.open[i]; });
  main.scrollTop = d.scroll;
}
applyFontSize();
applyDensity();
applyMotion();
let shownPage = null;

// What each page reads first, so the very first visit can also be prepared. After a page has been opened once, what it
// really read is remembered and used instead.
const SEED = {
  today: ["/api/tasks", "/api/log/last", "/api/log"], tasks: ["/api/tasks", "/api/weekly"],
  tools: ["/api/tools"], library: ["/api/library", "/api/publications"], chat: ["/api/chats"],
  announcements: ["/api/announcements"], followup: ["/api/cloud"], department: ["/api/cloud"], classtt: ["/api/class-timetables"], cover: ["/api/cover"],
  timetable: ["/api/timetable", "/api/structure"], calendar: ["/api/calendar", "/api/school-calendar", "/api/overview"], classes: ["/api/structure"],
};
const prepare = (id) => { const own = readsFor(id); warm(own.length ? own : (SEED[id] || [])); };
function listenForTabs() {
  // pointing at, pressing or focusing a menu entry starts its reads, so by the time the click lands they are on their way
  const go = (e) => { const a = e.target.closest?.(".nav a[data-page]"); if (a) prepare(a.dataset.page); };
  ["pointerover", "pointerdown", "focusin"].forEach((ev) => document.addEventListener(ev, go, { passive: true }));
}
listenForTabs();
// when a page has appeared, the pages next to it in the same bar get ready while the computer is idle
// After the first page is on the screen, quietly fetch the other pages one by one, so opening them later is instant.
let warmed = false;
function warmPages() {
  if (warmed) return;
  warmed = true;
  const idle = window.requestIdleCallback || ((f) => setTimeout(f, 800));
  idle(async () => {
    for (const p of PAGES) {
      if (p.render || !p.load) continue;
      try { p.render = await p.load(); } catch (e) { console.warn("page file did not load:", p.id, e); /* it is tried again when the teacher opens it, and a message is shown then if it still fails */ }
      await new Promise((r) => setTimeout(r, 120));
    }
  });
}

function prepareNeighbours(page) {
  warmPages();
  const idle = window.requestIdleCallback || ((f) => setTimeout(f, 400));
  idle(() => { [...document.querySelectorAll(`.sub a[data-group="${page.group}"]`)].forEach((a, i) => setTimeout(() => prepare(a.dataset.page), i * 150)); });
}

// Safety net for screen readers: a box with no label of its own is named after the text on its row, so it is never read as just "checkbox".
function nameLooseControls(root) {
  root.querySelectorAll("input:not([type=hidden]):not([aria-label]), select:not([aria-label]), textarea:not([aria-label])").forEach((el) => {
    if (el.labels && el.labels.length) return;
    const row = el.closest("label, tr, .row, .list-row, .task, .c-act-in") || el.parentElement;
    const txt = row ? row.textContent.replace(/\s+/g, " ").trim().slice(0, 50) : "";
    if (txt) el.setAttribute("aria-label", txt);
  });
}

// One page is drawn at a time. When a second route starts while the first is still loading (a slow computer: the teacher taps a menu item
// right after the app opens), the first one used to finish LAST and paint over the page just opened (the menu said Classes, the screen showed Today).
// Now a new route waits for the one in progress (at most a few seconds, in case a request hangs), and routes that were overtaken are skipped.
let routing = Promise.resolve();
let routeWanted = 0;
function route() {
  const mine = ++routeWanted;
  const wait = Promise.race([routing, new Promise((r) => setTimeout(r, 5000))]);
  routing = wait.then(() => (mine === routeWanted ? showRoute() : undefined), () => (mine === routeWanted ? showRoute() : undefined));
  return routing;
}

async function showRoute() {
  if (mode !== "app") return;
  saveDraft(shownPage);
  const id = (location.hash.replace(/^#\//, "") || "today").split("?")[0];
  const page = PAGES.find((p) => p.id === id) || PAGES[0];
  state.isDirty = null;
  document.querySelectorAll(".nav a").forEach((a) => { if (a.dataset.page === (page.nav || page.id)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  const owner = PAGES.find((p) => p.id === (page.nav || page.id));
  if (owner && GROUPS.includes(owner.group)) setGroup(owner.group);
  const main = document.getElementById("main");
  lastHash = `#/${page.id}`;
  document.title = hasKey(`nav_${page.id}`) ? `${t(`nav_${page.id}`)} · ${t("app_name")}` : t("app_name");   // the window title says where you are
  try {
    // if the teacher starts typing while the page is still loading, their new text wins over the old draft
    let typed = false;
    const mark = (e) => { if (e.isTrusted) typed = true; };
    main.addEventListener("input", mark, true); main.addEventListener("change", mark, true);
    main.classList.add("busy");
    inPage(page.id);
    const slow = setTimeout(() => document.body.classList.add("slow-nav"), 150);   // a thin progress line, only if loading is not instant
    // a page that has already drawn its own frame and is only waiting for its numbers must keep that frame: the grey blocks would wipe it and the numbers would then be drawn into nothing
    let drawn = false;
    const watch = new MutationObserver(() => { drawn = true; });
    watch.observe(main, { childList: true });
    const skel = setTimeout(() => { if (main.classList.contains("busy") && !drawn && !watch.takeRecords().length) main.replaceChildren(skeleton()); }, 450);   // still loading after almost half a second and nothing new drawn yet: grey blocks, not the old page
    // a page that has not appeared after 20 seconds says so, with a button, instead of leaving an empty screen
    const stuck = setTimeout(() => { if (main.classList.contains("busy")) main.replaceChildren(h("div", { class: "page" }, h("div", { class: "banner holiday" }, icon("warn"), h("div", { class: "grow" }, h("b", {}, t("err_page")), h("div", {}, t("page_stuck"))), h("button", { class: "btn small", onClick: () => route() }, t("retry"))))); }, 20000);
    try { if (!page.render) page.render = await page.load(); await page.render(main, { reloadApp }); } finally { clearTimeout(stuck); watch.disconnect(); clearTimeout(slow); clearTimeout(skel); document.body.classList.remove("slow-nav"); main.classList.remove("busy"); main.removeEventListener("input", mark, true); main.removeEventListener("change", mark, true); }
    if (shownPage !== page.id) { main.scrollTop = 0; play(main, "page-in", 260); } // a new tab starts at the top, not where the last one was scrolled to, and fades in
    shownPage = page.id;
    showAiBall(page.id);
    nameLooseControls(main);
    prepareNeighbours(page);
    api.note("/api/usage", { page: page.id }).catch(() => {});
    if (!typed) restoreDraft(page.id);
  } catch (e) {
    console.error(e);
    main.replaceChildren(h("div", { class: "page" }, h("div", { class: "banner holiday" }, icon("warn"), h("div", {}, h("b", {}, t("err_page")), h("div", {}, e.friendly || e.message)))));
  }
}

// Leaving a page with unsaved changes asks first.
let suppress = 0;
window.addEventListener("hashchange", async () => {
  if (suppress > 0) { suppress--; return; }
  if (state.isDirty && state.isDirty()) {
    const target = location.hash;
    suppress++; location.hash = lastHash;
    const leave = await confirmBox(t("unsaved_confirm"), { okLabel: t("leave_page"), danger: false });
    if (!leave) return;
    state.isDirty = null; suppress++; location.hash = target;
    return route();
  }
  route();
});

async function reloadApp(full) {
  if (full) return boot();
  state.boot = await api.get("/api/bootstrap");
  state.settings = state.boot.settings;
  drawShell(); paintNet(); route();
  api.get("/api/cloud").then(paintNet).catch(() => {});
}

// Lets the launcher know the window is still open (so closing the browser tab quits the app).
setInterval(() => api.get("/api/ping").catch(() => {}), 8000);

boot().catch((e) => {
  console.error(e);
  root.replaceChildren(h("div", { class: "wiz-body" }, h("div", { class: "wiz-card" }, h("h1", {}, "DLIS Teacher Assistant"), h("p", { class: "lead" }, String(e.message || e)))));
});
