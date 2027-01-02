"use strict";
// The family portal: sign in, then Home / Study / Talk. One page, no build step.
import { startPresence, stopPresence } from "./presence.js";
import { h, clear, icon, t, state, setLang, raw, api, auth, store, me, NetErr, ended, errText, say, toast, CFG, getSize, setSize, lastEmail, lsWipe } from "./core.js";
import "./i18n.js";
import { S, kid, kidName, kidShort, loadAccount, forget, refreshUnread } from "./data.js";
import { viewHome, viewWeek, viewFiles, viewGrades, viewResults, viewNews } from "./study.js";
import { viewMessages } from "./talk.js";
import { viewCalendar } from "./calendar.js";
import { viewTimetable } from "./timetable.js";
import { T, teacherBody, teacherBack, loadWeek } from "./teacher.js";
import { talkReset } from "./teacher_talk.js";
import { lastSeen, isNew } from "./fresh.js";
import { landing } from "./landing.js";
import { pubs, news } from "./data.js";

const app = document.getElementById("app");
const NAV = [["home", "home"], ["study", "study"], ["talk", "talk"]];
const SUBS = { study: [["week", "week"], ["timetable", "timetable"], ["files", "folder"], ["grades", "grades"], ["results", "grades"], ["calendar", "cal"]], talk: [["messages", "mail"], ["news", "news"]] };
const route = { tab: "home", sub: { study: "week", talk: "messages" } };
let leave = [], poll = null;
const onLeave = (fn) => leave.push(fn);
// ---------------------------------------------------------------- the back button (Android's, and the browser's)
// Back steps back through the screens the person went through and only leaves the app from the first screen. A screen that opens something over
// itself (a message thread) registers a function with ctx.onBack; it is asked first and answers true when it closed that something.
let where = "landing";                       // landing | login | signup | newpw | app
const trail = [];                            // the signed-in screens left behind, most recent last
const backs = [];
const onBack = (fn) => { backs.push(fn); onLeave(() => { const i = backs.indexOf(fn); if (i >= 0) backs.splice(i, 1); }); };
function goBack() {                          // true when it went back a step; false when there is nowhere to go (the app may close)
  for (let i = backs.length - 1; i >= 0; i--) if (backs[i]()) return true;
  if (where === "teacher") return teacherBack();
  if (where === "app") {
    const prev = trail.pop();
    if (prev) { route.tab = prev.tab; route.sub = prev.sub; render(); window.scrollTo(0, 0); return true; }
    if (route.tab !== "home") { route.tab = "home"; render(); window.scrollTo(0, 0); return true; }
    return false;
  }
  if (where === "signup") { loginScreen(false); return true; }
  if (inApp && (where === "login" || where === "newpw")) return false;
  if (where === "login" || where === "newpw") { history.replaceState(null, "", location.pathname + location.search); landingScreen(); return true; }
  const nav = document.querySelector(".lp_nav[data-open]"), mb = document.querySelector(".lp_menubtn"); if (nav && mb) { mb.click(); return true; }
  return false;
}
// the Android app: the App plugin (when the native app has it) tells us about the back button; with nothing left to step back to, the app closes
// the Android app opens on the sign-in (the school page is for the website), and its back button leaves the app from there
const inApp = !!(window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());
const capApp = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.App;
if (capApp && capApp.addListener) capApp.addListener("backButton", () => { if (!goBack() && capApp.exitApp) capApp.exitApp(); });
const stopAll = () => { leave.forEach((f) => f()); leave = []; };
const dot = () => h("span", { class: "dot", "data-b": "1", hidden: !S.unread }, S.unread);
const fresh = (name) => h("span", { class: "dot new", "data-n": name, hidden: true });
// the green numbers for what was published since this device last opened Files / Announcements
async function paintNew() {
  if (!S.kids.length) return;
  const k = kid(), set = (name, n) => document.querySelectorAll(`[data-n="${name}"]`).forEach((b) => { b.textContent = n; b.hidden = !n; });
  try {
    const [files, notes] = await Promise.all([pubs(k), news()]);
    const nf = files.filter((p) => isNew(p, lastSeen(k.code, "files"))).length, nn = notes.filter((a) => isNew(a, lastSeen("all", "news"))).length;
    set("files", nf); set("study", nf); set("news", nn);
  } catch { /* the marks are a courtesy: no marks if the server is slow */ }
}
const paintBadge = () => { document.querySelectorAll("[data-b]").forEach((b) => { b.textContent = S.unread; b.hidden = !S.unread; }); if (S.repaintTalk && document.querySelector(".card")) S.repaintTalk(); };
const school = () => (state.lang === "ar" ? CFG.schoolAr : CFG.schoolEn) || t("school");

function setTitle() { document.title = `DLIS · ${t("app")}`; }

// ---------------------------------------------------------------- the school's public page (what a visitor sees before signing in)
// No top bar, no polling, nothing from the server. "Sign in as a student or a parent" sets #login in the address, and the hash branch below opens loginScreen(false).
let onLanding = false;
function landingScreen() {
  stopAll(); clearInterval(poll); onLanding = true; where = "landing"; trail.length = 0;
  if (location.hash) history.replaceState(null, "", location.pathname + location.search);
  const html = document.documentElement, page = landing({
    switchLang: (l) => { const y = window.scrollY; setLang(l); landingScreen(); window.scrollTo(0, y); const pill = app.querySelector(".lp_lang"); if (pill) pill.focus({ preventScroll: true }); },
    openFamily: () => { location.hash = "login"; },
  });
  html.classList.add("lp_page");
  onLeave(() => { onLanding = false; page.lpDispose(); html.classList.remove("lp_page", "lp_lock"); });
  document.title = t("lp_title");
  const md = document.querySelector('meta[name="description"]'); if (md) md.setAttribute("content", t("lp_desc"));
  clear(app, page);
}
window.addEventListener("hashchange", () => {            // the address is the router for the two public screens (not for the signed-in portal)
  if (store.get()) return;
  if (location.hash === "#login" && onLanding) { window.scrollTo(0, 0); loginScreen(false); }
  else if (!location.hash && !onLanding) landingScreen();
});

// ---------------------------------------------------------------- sign in / sign up
// The eye button: shows what was typed, so a long password is not typed blind on a phone.
function showPw(input) {
  const b = h("button", { type: "button", class: "eye", "aria-pressed": "false", "aria-label": t("showPw"), title: t("showPw") }, icon("eye"));
  b.onclick = () => { const on = input.type === "password"; input.type = on ? "text" : "password"; b.setAttribute("aria-pressed", on ? "true" : "false"); b.setAttribute("aria-label", on ? t("hidePw") : t("showPw")); b.title = b.getAttribute("aria-label"); };
  return b;
}
function loginScreen(signup, note) {
  stopAll(); clearInterval(poll); setTitle(); where = signup ? "signup" : "login";
  const em = h("input", { type: "email", autocomplete: "username", name: "email", inputmode: "email", dir: "ltr", id: "em", value: lastEmail.get() }), pw = h("input", { type: "password", autocomplete: signup ? "new-password" : "current-password", name: "password", dir: "ltr", id: "pw" });
  const code = h("input", { type: "text", dir: "ltr", autocapitalize: "characters", autocomplete: "off", placeholder: "XXXX-XXXX", id: "cd" }), kp = kindPick();
  const msg = h("div", { role: "alert" }); if (note) say(msg, note, true);
  const sub = h("button", { class: "btn primary", type: "submit" }, signup ? t("signup") : t("login"));
  let working = false;
  const go = async () => {
    if (working) return;
    working = true; sub.disabled = true; sub.textContent = t("wait");     // the button says it is working, and a second tap does nothing
    try {
      if (signup) {
        if (pw.value.length < 8) return say(msg, t("pw8"), true);
        if (!code.value.trim()) return say(msg, t("badCode"), true);
        await auth("signup", { email: em.value.trim(), password: pw.value });
        if (!store.get()) await auth("token?grant_type=password", { email: em.value.trim(), password: pw.value });
        try { const r = await api("POST", "/rest/v1/rpc/claim_student", { p_code: code.value, p_as: kp.v }); if (typeof r === "string" && r.startsWith("!")) S.flash = r === "!locked" ? t("locked") : r === "!expired" ? t("expiredCode") : t("badCode"); } catch (e) { S.flash = e instanceof NetErr ? t("net") : t("badCode"); }
      } else await auth("token?grant_type=password", { email: em.value.trim(), password: pw.value });
      lastEmail.set(em.value.trim());
      boot();
    } catch (e) { say(msg, signup && e.status === 422 ? e.message : e.code === "email_not_confirmed" ? t("unconfirmed") : e.code === "user_banned" ? t("disabled") : e.status === 429 || /rate_limit/.test(e.code) ? t("rate") : e.status === 400 || e.status === 401 ? t("badLogin") : errText(e), true); }
    finally { if (sub.isConnected) { working = false; sub.disabled = false; sub.textContent = signup ? t("signup") : t("login"); } }
  };
  const form = h("form", { class: "card", onsubmit: (ev) => { ev.preventDefault(); go(); } },
    h("h1", {}, signup ? t("signup") : t("login")), h("p", { class: "lead" }, t("welcomeText")),
    h("label", { class: "f", for: "em" }, t("email")), em, h("label", { class: "f", for: "pw" }, t("pass")), h("div", { class: "pwrow" }, pw, showPw(pw)),
    signup ? [h("div", { class: "f" }, t("codeFor")), kp.box, h("label", { class: "f", for: "cd" }, t("code")), code, h("div", { class: "hint" }, t("codeHint"))] : null, msg,
    sub,
    h("div", { class: "links" }, h("button", { type: "button", class: "link", onclick: () => loginScreen(!signup) }, signup ? t("haveAcc") : t("noAcc")),
      signup ? null : h("button", { type: "button", class: "link", onclick: async () => { if (!em.value.trim()) { say(msg, t("needEmail"), true); em.focus(); return; } try { await raw("POST", "/auth/v1/recover", { email: em.value.trim() }); } catch { /* same message either way */ } say(msg, t("sent")); } }, t("forgot"))));
  clear(app, h("div", { class: "top" }, h("div", { class: "brand" }, h("span", { class: "mark" }, h("img", { src: "img/logo-mark.png", alt: "" })), h("div", {}, h("b", {}, t("app")), h("small", {}, school()))), h("span", { class: "grow" }),
    h("button", { class: "pill", id: "lang", onclick: () => { setLang(state.lang === "ar" ? "en" : "ar"); loginScreen(signup); } }, t("lang"))),
    h("main", {}, h("div", { class: "login" }, h("img", { class: "logo", src: "img/logo.png", alt: "DLIS" }), form)));
}

// ---------------------------------------------------------------- the link in the "forgot password" email
// The email opens this page with #access_token=...&type=recovery in the address; we keep that session only to set the new password.
function newPasswordScreen(access, refresh, expires) {
  stopAll(); clearInterval(poll); setTitle(); where = "newpw";
  const p1 = h("input", { type: "password", autocomplete: "new-password", dir: "ltr", id: "np1" }), p2 = h("input", { type: "password", autocomplete: "new-password", dir: "ltr", id: "np2" }), msg = h("div", {});
  const form = h("form", { class: "card", onsubmit: async (ev) => {
    ev.preventDefault();
    if (p1.value.length < 8) return say(msg, t("pw8"), true);
    if (p1.value !== p2.value) return say(msg, t("passDiff"), true);
    try { await raw("PUT", "/auth/v1/user", { password: p1.value }, access); await auth("token?grant_type=refresh_token", { refresh_token: refresh }); toast(t("passSaved")); boot(); } catch (e) { say(msg, e.status === 401 || e.status === 403 ? t("linkOld") : errText(e), true); }
  } }, h("h1", {}, t("newPassTitle")), h("p", { class: "lead" }, t("newPassLead")),
    h("label", { class: "f", for: "np1" }, t("newPass")), p1, h("label", { class: "f", for: "np2" }, t("newPass2")), p2, msg, h("button", { class: "btn primary", type: "submit" }, t("savePass")));
  clear(app, h("div", { class: "top" }, h("div", { class: "brand" }, h("span", { class: "mark" }, h("img", { src: "img/logo-mark.png", alt: "" })), h("div", {}, h("b", {}, t("app")), h("small", {}, school())))),
    h("main", {}, h("div", { class: "login" }, h("img", { class: "logo", src: "img/logo.png", alt: "DLIS" }), form)));
  store.set({ access, refresh, exp: Date.now() + (expires || 3000) * 1000 - 60000, uid: "", email: "" });
}

// ---------------------------------------------------------------- the page after sign in
function signOut() { stopPresence(); store.set(null); lsWipe(); forget(); S.kids = []; S.role = ""; S.cur = 0; if (inApp) loginScreen(false); else landingScreen(); }
function go(tab, sub) {
  const here = { tab: route.tab, sub: { ...route.sub } };
  if (tab !== route.tab || (sub && sub !== route.sub[tab])) { trail.push(here); if (trail.length > 30) trail.shift(); }       // what the back button returns to
  route.tab = tab; if (sub) route.sub[tab] = sub; render(); window.scrollTo(0, 0);
}

function topBar() {
  const kids = S.kids;
  // one box: the role first, then the child's short name (a select when there are several children)
  const names = kids.length > 1 ? h("select", { class: "bare", "aria-label": t("children"), onchange: (ev) => { S.cur = +ev.target.value; forget(); render(); } }, kids.map((k, i) => h("option", { value: i, selected: i === S.cur }, kidShort(k))))
    : kids.length ? h("span", { class: "nm" }, kidShort(kid())) : null;
  const who = h("div", { role: "button", tabindex: "0", class: "pill who" + (S.role === "student" ? " student" : ""), onclick: (ev) => { if (!ev.target.closest("select")) go("account"); } }, icon("user"), h("b", {}, S.role === "student" ? t("student") : t("parent")), names ? [h("span", { class: "sep" }, "·"), names] : null);
  return h("header", { class: "top" },
    h("div", { class: "brand" }, h("span", { class: "mark" }, h("img", { src: "img/logo-mark.png", alt: "" })), h("div", {}, h("b", {}, t("app")), h("small", {}, school()))),
    kids.length ? h("nav", { class: "tabs", role: "tablist" }, NAV.map(([id, ic]) => h("button", { class: "tab", role: "tab", "aria-selected": route.tab === id ? "true" : "false", onclick: () => go(id) }, icon(ic), t(id), id === "talk" ? dot() : id === "study" ? fresh("study") : null))) : h("span", { class: "grow tabs" }),
    h("div", { class: "tools" }, who, h("button", { class: "pill gear", id: "settings", title: t("settings"), "aria-label": t("settings"), onclick: () => go("account") }, icon("gear")),
      h("button", { class: "pill", id: "lang", onclick: () => { setLang(state.lang === "ar" ? "en" : "ar"); render(); } }, t("lang"))));
}
function subBar() {
  const subs = SUBS[route.tab]; if (!subs) return null;
  return h("nav", { class: "sub" }, subs.map(([id, ic]) => h("button", { "aria-current": route.sub[route.tab] === id ? "page" : "false", onclick: () => go(route.tab, id) }, icon(ic), t(id), id === "messages" ? dot() : id === "files" ? fresh("files") : id === "news" ? fresh("news") : null)));
}
// A parent's code and a student's code do different things (the second turns the account into the student's own login), so the person says which one they are typing
function kindPick() {
  const st = { v: "parent" }, box = h("div", { class: "seg", role: "group", "aria-label": t("codeFor") });
  const mk = (id, label) => { const b = h("button", { type: "button", "aria-pressed": String(st.v === id), onclick: () => { st.v = id; for (const x of box.children) x.setAttribute("aria-pressed", String(x.dataset.k === st.v)); } }, label); b.dataset.k = id; return b; };
  box.append(mk("parent", t("asParent")), mk("student", t("asStudent")));
  return { box, get v() { return st.v; } };
}
const addKidBox = () => {
  const code = h("input", { type: "text", class: "code-in", dir: "ltr", autocapitalize: "characters", placeholder: "XXXX-XXXX", "aria-label": t("code") }), msg = h("div", { role: "alert" });
  const kp = S.kids.length ? null : kindPick();      // an account that already has a child can only add another child; an empty one may still be a student's first sign-up
  return h("div", { class: "card" }, h("h2", {}, icon("plus"), t("addKid")), h("p", { class: "muted" }, S.kids.length ? t("addKidText") : t("noKids")), kp ? kp.box : null, code, msg,
    h("button", { class: "btn primary", style: "margin-top:.6rem", onclick: async () => { if (!code.value.trim()) return say(msg, t("badCode"), true); try { const r = await api("POST", "/rest/v1/rpc/claim_student", { p_code: code.value, p_as: kp ? kp.v : "parent" }); if (typeof r === "string" && r.startsWith("!")) return say(msg, r === "!locked" ? t("locked") : r === "!expired" ? t("expiredCode") : t("badCode"), true); forget(); S.flash = ""; await loadAccount(); render(); } catch (e) { say(msg, e instanceof NetErr ? t("net") : t("badCode"), true); } } }, t("add")));
};
const segs = (labels, value, onpick) => h("div", { class: "seg", role: "group" }, labels.map((l, i) => h("button", { type: "button", "aria-pressed": String(i === value), onclick: () => onpick(i) }, l)));
function account(box) {
  const s = me();
  const look = () => h("div", { class: "card" }, h("h2", {}, icon("gear"), t("settings")),
    h("div", { class: "sec" }, t("textSize")), segs([t("sizeS"), t("sizeM"), t("sizeL"), t("sizeXL")], getSize(), (i) => { setSize(i); render(); }), h("p", { class: "muted small" }, t("sizeHint")),
    h("div", { class: "sec" }, t("language")), segs(["العربية", "English"], state.lang === "ar" ? 0 : 1, (i) => { setLang(i ? "en" : "ar"); render(); }));
  clear(box, look(), h("div", { class: "card" }, h("h2", {}, icon("user"), t("account")), h("p", {}, t("signedAs"), " ", h("b", { dir: "ltr" }, s.email || "—"), " ", h("span", { class: "chip " + (S.role === "student" ? "indigo" : "green") }, S.role === "student" ? t("studentAcc") : t("parentAcc"))),
    S.kids.length ? [h("div", { class: "sec" }, S.role === "student" ? t("myself") : t("children")), S.kids.map((k) => h("div", { class: "row" }, h("span", { class: "avatar" }, kidName(k)[0] || "?"), h("div", { class: "tx" }, h("b", {}, kidName(k)))))] : null,
    h("button", { class: "btn", style: "margin-top:.8rem", onclick: signOut }, icon("logout"), t("out"))),
    S.role === "parent" ? addKidBox() : null);
}

async function render() {
  stopAll(); setTitle(); where = "app";
  const body = h("main", {}, h("div", { class: "boot inline" }, h("img", { src: "img/logo-mark.png", alt: "" }), h("i", {})));
  clear(app, h("div", { class: "sticky" }, topBar(), subBar()), body);
  try {
    if (!S.kids.length && S.role === "parent") { clear(body, S.flash ? h("div", { class: "note bad" }, S.flash) : null, addKidBox()); if (route.tab === "account") account(body); return; }
    const ctx = { onLeave, onBack, badge: paintBadge };
    if (route.tab === "account") return account(body);
    if (route.tab === "home") { refreshUnread().then(paintBadge).catch(() => {}); await viewHome(body, go); return paintNew(); }
    const view = { week: viewWeek, timetable: viewTimetable, files: viewFiles, grades: viewGrades, results: viewResults, messages: viewMessages, news: viewNews, calendar: viewCalendar }[route.sub[route.tab]];
    await view(body, ctx); paintNew();
  } catch (e) {
    if (e.message === "signedout") return signedOut();
    clear(body, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: () => { forget(); render(); } }, t("retry")));
  }
}

// a session the server ended says so on the login screen; a person who was never signed in (or signed out on purpose) sees the school page
function signedOut() { if (ended.v) { ended.v = false; return loginScreen(false, t("sessionEnded")); } return inApp ? loginScreen(false) : landingScreen(); }
const bootScreen = () => h("div", { class: "boot" }, h("img", { src: "img/logo-mark.png", alt: "" }), h("span", {}, "DLIS"), h("i", {}));
// A teacher's own screen (js/teacher.js): his week and his classes. The bar has the two tabs, the language and sign out.
let weekData = null;
async function teacherScreen() {
  stopAll(); clearInterval(poll); setTitle(); where = "teacher"; trail.length = 0; T.tab = "week"; T.cls = null; weekData = null; talkReset();
  const body = h("main", {}, h("div", { class: "boot inline" }, h("img", { src: "img/logo-mark.png", alt: "" }), h("i", {})));
  const tab = (id, label) => h("button", { class: "tab", role: "tab", "aria-selected": T.tab === id ? "true" : "false", onclick: () => { T.tab = id; T.cls = null; talkReset(); T.repaint(); } }, icon(id === "week" ? "timetable" : id === "talk" ? "mail" : id === "news" ? "news" : "folder"), label);
  const bar = () => h("div", { class: "sticky" }, h("header", { class: "top" },
    h("div", { class: "brand" }, h("span", { class: "mark" }, h("img", { src: "img/logo-mark.png", alt: "" })), h("div", {}, h("b", {}, t("app")), h("small", {}, school()))),
    h("nav", { class: "tabs", role: "tablist" }, tab("week", t("tabWeek")), tab("classes", t("tabClasses")), tab("talk", t("tabTalk")), tab("news", t("tabNews"))),
    h("div", { class: "tools" }, h("button", { class: "pill", id: "lang", onclick: () => { setLang(state.lang === "ar" ? "en" : "ar"); T.repaint(); } }, t("lang")),
      h("button", { class: "pill", id: "signout", onclick: signOut }, icon("logout"), t("out")))));
  T.repaint = () => { if (where !== "teacher") return; clear(app, bar(), body); if (weekData) teacherBody(body, weekData); window.scrollTo(0, 0); };
  clear(app, bar(), body);
  try { weekData = await loadWeek(); T.repaint(); }
  catch (e) {
    if (e.message === "signedout") return signedOut();
    clear(body, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: teacherScreen }, t("retry")));
  }
}
async function boot() {
  clear(app, bootScreen());
  try { await loadAccount(); } catch (e) { if (e.message === "signedout") return signedOut(); return clear(app, h("main", {}, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: boot }, t("retry")))); }
  if (S.role === "teacher" || S.role === "admin") { await startPresence(); return teacherScreen(); }
  if (S.role !== "parent" && S.role !== "student") { store.set(null); return loginScreen(false, t("staffAccount")); }
  await startPresence();
  route.tab = "home"; trail.length = 0;
  render();
  clearInterval(poll);
  const tick = async () => {
    if (!store.get() || document.hidden) return;
    const before = S.unread; await refreshUnread().catch(() => {}); paintBadge(); paintNew();
    if (S.unread > before && route.tab !== "messages") toast(t("newMsgToast"));    // a new message while the site is open (a phone notification needs the Android app, which comes later)
  };
  poll = setInterval(tick, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
}

setLang(state.lang); setSize(getSize());
const link = new URLSearchParams(location.hash.replace(/^#/, ""));
if (link.get("type") === "recovery" && link.get("access_token")) {
  const [a, r, e] = [link.get("access_token"), link.get("refresh_token"), +link.get("expires_in")];
  history.replaceState(null, "", location.pathname + location.search); newPasswordScreen(a, r, e);
} else if (link.get("error_code") || link.get("error")) { history.replaceState(null, "", location.pathname + location.search); loginScreen(false, t("linkOld")); }
else if (store.get()) boot();
else if (location.hash === "#login" || inApp) loginScreen(false);
else landingScreen();
