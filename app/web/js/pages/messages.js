import { h, icon, toast, linkify, newId, passBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";

// Messages with the families. A teacher writes to the STUDENT or to the STUDENT'S PARENTS (father and mother share one conversation).
// The administration also sees every conversation and the reports families sent about a message.
const kindName = (k) => (k === "parent_teacher" ? t("ms_kind_parent") : t("ms_kind_student"));
const clock = (iso) => { const d = new Date(iso); if (isNaN(d)) return ""; const today = d.toDateString() === new Date().toDateString(); const time = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", hour12: true }); return today ? time : `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${time}`; };
const roleName = (r) => ({ teacher: t("ms_r_teacher"), parent: t("ms_r_parent"), student: t("ms_r_student"), admin: t("ms_r_admin") }[r] || "");

export async function renderMessages(root) {
  let data = await api.get("/api/messages"), sel = null, mode = "talks", reports = null, timer = null, openLoad = 0;
  const page = h("div", { class: "page ms" });
  root.replaceChildren(page);
  const alive = () => root.isConnected && page.isConnected;
  const stop = () => { if (timer) { clearInterval(timer); timer = null; } };

  const badge = () => document.dispatchEvent(new CustomEvent("ms-unread", { detail: data.unread_msgs || 0 }));

  function head() {
    const tabs = data.role === "admin" ? h("div", { class: "seg", role: "tablist" },
      h("button", { class: "seg-btn", role: "tab", "aria-selected": String(mode === "talks"), onClick: () => { mode = "talks"; draw(); } }, t("ms_tab_talks")),
      h("button", { class: "seg-btn", role: "tab", "aria-selected": String(mode === "reports"), onClick: () => { mode = "reports"; draw(); } }, t("ms_tab_reports"), reports && reports.open ? h("span", { class: "dot-count" }, reports.open) : null)) : null;
    const again = h("button", { class: "btn ghost small", title: t("ms_refresh"), "aria-label": t("ms_refresh"), onClick: refreshNow }, icon("refresh"), t("ms_refresh"));
    return h("div", {}, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_messages")), h("p", {}, t("ms_lead"))), h("div", { class: "row" }, tabs, again)),
      data.offline ? h("div", { class: "banner warn ms-note" }, icon("info"), t("ms_offline")) : null);
  }
  // «Refresh»: asks the school server now (the page otherwise shows the local copy, which the program keeps fresh by itself)
  async function refreshNow() {
    const d = await guarded(() => api.post("/api/messages/refresh", {}));
    if (!d) return;
    data = d; badge();
    if (mode === "reports") return drawReports();
    const keep = sel; draw(); sel = keep;
  }

  // The saved sign-in ended: sign in again right here (email already filled in, Enter sends it), no trip to Settings.
  function signInForm(c) {
    const email = h("input", { type: "email", dir: "ltr", value: c.email || "", required: true, autocomplete: "username", "aria-label": t("cl_email") });
    const pass = h("input", { type: "password", dir: "ltr", required: true, autocomplete: "current-password", "aria-label": t("cl_pass") });
    const f = h("form", { class: "row", onSubmit: (e) => { e.preventDefault(); guarded(async () => {
      const r = await api.post("/api/cloud/login", { email: email.value, password: pass.value });
      window.dispatchEvent(new CustomEvent("dlis-net", { detail: r }));
      await refreshNow();
    }); } }, h("label", { class: "field" }, h("span", { class: "label" }, t("cl_email")), email), h("label", { class: "field" }, h("span", { class: "label" }, t("cl_pass")), passBox(pass)), h("button", { class: "btn primary", type: "submit" }, t("cl_login")));
    return f;
  }

  function draw() {
    stop();
    if (!data.connected) {
      const ended = ["cloud_session_expired", "cloud_signed_out", "cloud_bad_login"].includes(data.problem);
      const box = h("div", { class: "panel" }, h("p", {}, data.problem === "cloud_offline" ? t("an_offline") : ended ? t("ms_ended") : t("an_not_connected")));
      page.replaceChildren(head(), box);
      if (data.problem !== "cloud_offline") api.get("/api/cloud").then((c) => { if (alive() && !data.connected && c.configured) box.append(signInForm(c)); else if (alive() && !data.connected) box.append(h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))); }).catch(() => {});
      else box.append(h("button", { class: "btn", onClick: refreshNow }, icon("refresh"), t("ms_refresh")));
      return;
    }
    if (mode === "reports") return drawReports();
    const list = h("div", { class: "ms-list" }), pane = h("div", { class: "ms-pane" });
    page.replaceChildren(head(), h("div", { class: "ms-wrap" + (sel ? " open" : "") }, h("div", { class: "ms-side panel" }, h("button", { class: "btn primary", onClick: () => { sel = null; newTalk(pane); markOpen(); } }, icon("plus"), t("ms_new")), list), pane));
    fillList(list, pane);
    if (sel) openTalk(pane); else if (!data.threads.length) pane.append(emptyBox()); else pane.append(h("div", { class: "empty-note panel" }, icon("mail"), t("ms_pick")));
    timer = setInterval(async () => {
      if (!alive()) return stop();
      try { data = await api.get("/api/messages"); fillList(list, pane); badge(); } catch { /* the next round tries again */ }
    }, 5000);
  }
  const markOpen = () => page.querySelector(".ms-wrap")?.classList.toggle("open", true);
  const emptyBox = () => h("div", { class: "empty-note panel" }, icon("mail"), h("b", {}, t("ms_none")), h("span", {}, data.role === "admin" ? t("ms_none_admin") : t("ms_none_text")));

  function fillList(list, pane) {
    list.replaceChildren(...data.threads.map((th) => h("button", { class: "ms-item" + (th.unread ? " unread" : "") + (th.id === sel ? " on" : ""), onClick: () => { sel = th.id; page.querySelector(".ms-wrap")?.classList.add("open"); fillList(list, pane); openTalk(pane); } },
      h("span", { class: "ms-avatar" }, [...(th.student_name || "?")][0]),
      h("span", { class: "ms-tx" }, h("b", {}, h("span", { class: "ms-nm" }, th.student_name || "—"), " ", h("span", { class: "chip " + (th.kind === "parent_teacher" ? "" : "indigo") }, kindName(th.kind))),
        h("small", {}, [th.class_name, data.role === "admin" ? th.teacher_name : ""].filter(Boolean).join(" · ")), h("small", { class: "ms-last" }, th.last_body || "—")),
      h("span", { class: "ms-when" }, th.last_at ? clock(th.last_at) : "", th.unread_n ? h("span", { class: "dot-count", title: t("ms_unread_n", { n: th.unread_n }) }, th.unread_n > 99 ? "99+" : String(th.unread_n)) : null))));
  }

  // ---- a new conversation: class, student, and who the message is for
  async function newTalk(pane) {
    stop();
    const d = await api.get("/api/messages/students");
    if (!d.classes.length) return pane.replaceChildren(h("div", { class: "empty-note panel" }, h("b", {}, t("ms_no_classes")), h("span", {}, t("ms_no_classes_text"))));
    const cls = h("select", {}, d.classes.map((c) => h("option", { value: c.class_id }, c.name))), stu = h("select", {});
    let kind = "parent_teacher";
    const cards = h("div", { class: "ms-for" });
    const fillStudents = () => { const c = d.classes.find((x) => x.class_id === cls.value); stu.replaceChildren(...c.students.map((s) => h("option", { value: s.code }, s.name))); paintFor(); };
    const who = () => d.classes.find((x) => x.class_id === cls.value).students.find((s) => s.code === stu.value);
    function paintFor() {
      const s = who(); if (s && !s.student_login && kind === "student_teacher") kind = "parent_teacher";
      cards.replaceChildren(
        h("button", { class: "ms-for-card" + (kind === "student_teacher" ? " on" : ""), disabled: !(s && s.student_login), onClick: () => { kind = "student_teacher"; paintFor(); } }, h("b", {}, t("ms_kind_student")), h("small", {}, s && !s.student_login ? t("ms_kg_no_login") : t("ms_for_student_note"))),
        h("button", { class: "ms-for-card" + (kind === "parent_teacher" ? " on" : ""), onClick: () => { kind = "parent_teacher"; paintFor(); } }, h("b", {}, t("ms_kind_parent")), h("small", {}, t("ms_for_parent_note"))));
    }
    cls.addEventListener("change", fillStudents); stu.addEventListener("change", paintFor); fillStudents();
    const leave = () => { pane.replaceChildren(h("div", { class: "empty-note panel" }, icon("mail"), t("ms_pick"))); page.querySelector(".ms-wrap")?.classList.remove("open"); document.querySelector(".ms-side > .btn.primary")?.focus(); };      // Esc closes the new-message form
    pane.replaceChildren(h("div", { class: "panel", onKeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); leave(); } } }, h("h3", {}, t("ms_new")),
      h("label", { class: "field" }, h("span", { class: "label" }, t("ms_class")), cls), h("label", { class: "field" }, h("span", { class: "label" }, t("ms_student")), stu),
      h("div", { class: "field" }, h("span", { class: "label" }, t("ms_for")), cards),
      h("button", { class: "btn primary", onClick: () => guarded(async () => {
        const r = await api.post("/api/messages/start", { student_code: stu.value, kind });
        data = await api.get("/api/messages"); sel = r.id; draw();
      }) }, icon("send"), t("ms_start"))));
    cls.focus();
  }

  // ---- one conversation, refreshed every few seconds while it is open
  async function openTalk(pane) {
    const th = data.threads.find((x) => x.id === sel); if (!th) return pane.replaceChildren(h("div", { class: "empty-note panel" }, icon("mail"), t("ms_pick")));
    window.__openThread = th.id;
    const my = ++openLoad, log = h("div", { class: "ms-log", "aria-live": "polite" }), seen = new Map();
    const canWrite = !!th.mine;
    const text = h("textarea", { rows: 2, maxlength: 1000, placeholder: t("ms_write"), "aria-label": t("ms_write") });
    const bubble = (m) => h("div", { class: "ms-bubble" + (m.mine ? " mine" : "") + (m.hidden ? " hidden-msg" : "") + (m.pending ? " pending" : "") + (m.failed ? " failed" : "") },
      // A label only where it tells something new: never on your own messages; a teacher sees one only on messages from the administration; the administration sees who wrote what
      !m.mine && (m.sender_role === "admin" || data.role === "admin") || m.hidden ? h("div", { class: "ms-who" }, !m.mine ? h("span", { class: "ms-role " + m.sender_role }, roleName(m.sender_role)) : null, !m.mine ? (m.sender_name || "") : "", m.hidden ? h("em", {}, t("ms_hidden")) : null) : null,
      m.body ? h("p", {}, ...linkify(m.body)) : null, m.attachment_name || !m.body ? h("p", { class: "ms-file muted" }, `📎 ${m.attachment_name || t("ms_file")} — ${t("ms_file_note")}`) : null, h("div", { class: "ms-meta" }, m.failed ? h("button", { class: "linkish", onClick: () => retry(m) }, t("ms_failed")) : h("span", {}, m.pending ? t("ms_sending") : clock(m.created_at)),
        data.role === "admin" ? h("button", { class: "linkish", onClick: () => guarded(async () => { await api.post(`/api/messages/${m.id}/hide`, { hidden: !m.hidden }); m.hidden = !m.hidden; seen.set(m.id, bubble(m)); renderLog(); }) }, m.hidden ? t("ms_show") : t("ms_hide")) : null));
    const rows = new Map();
    let newFrom = null;       // the first message that was not read when the conversation was opened: a line is drawn above it
    function renderLog() {
      const out = [];
      seen.forEach((node, id) => { if (id === newFrom) out.push(h("div", { class: "ms-new", role: "separator" }, h("span", {}, t("ms_new_msgs", { n: th.unread_n || 1 })))); out.push(node); });
      log.replaceChildren(...out); const mark = log.querySelector(".ms-new"); if (mark && !log.dataset.scrolled) { log.dataset.scrolled = "1"; log.scrollTop = Math.max(0, mark.offsetTop - 12); } else if (!mark || log.dataset.stick !== "0") log.scrollTop = log.scrollHeight;
    }
    const add = (list) => { let fresh = false; if (!rows.size && th.unread_n) { const at = Date.parse(th.read_at) || 0; const f = list.find((m) => !m.mine && Date.parse(m.created_at) > at); if (f) newFrom = f.id; } list.forEach((m) => { if (!rows.has(m.id)) { rows.set(m.id, m); seen.set(m.id, bubble(m)); fresh = true; } }); if (fresh) renderLog(); return fresh; };
    const pull = async () => {
      if (my !== openLoad || !alive()) return stop();
      try {
        const d = await api.get(`/api/messages/${th.id}`);
        if (my !== openLoad) return;
        const fresh = add(d.messages);
        if (!rows.size) log.replaceChildren(h("div", { class: "empty-note panel" }, t("ms_no_msgs")));
        if (fresh && th.mine && th.unread) { api.post("/api/messages/read", { thread_id: th.id }).catch(() => {}); th.unread = false; th.unread_n = 0; data.unread = data.threads.filter((x) => x.unread).length; data.unread_msgs = data.threads.reduce((a, x) => a + (x.unread_n || 0), 0); badge(); }
      } catch { /* try again on the next round */ }
    };
    // The message shows at once (like WhatsApp); a failed one stays with «try again».
    let tmpN = 0;
    const post = async (tmp) => {
      let r = null;
      try { r = await api.post("/api/messages/send", { thread_id: th.id, body: tmp.body, id: tmp.cid }); } catch (e) { r = null; }
      if (!r) { tmp.pending = false; tmp.failed = true; seen.set(tmp.id, bubble(tmp)); renderLog(); return; }
      seen.delete(tmp.id); add([r.message]); renderLog();
      try { data = await api.get("/api/messages"); fillList(page.querySelector(".ms-list"), pane); } catch { /* the next round */ }
    };
    const retry = (m) => { seen.delete(m.id); send(m.body, m.cid); };
    const send = (again, cid) => {
      const body = typeof again === "string" ? again : text.value.trim(); if (!body) return;
      if (typeof again !== "string") text.value = "";
      // the message's own id: the same one on «try again», so a message that did arrive is never stored twice
      const tmp = { id: "tmp" + (++tmpN), cid: cid || newId(), mine: true, sender_role: data.role, body, created_at: new Date().toISOString(), pending: true };
      seen.set(tmp.id, bubble(tmp)); renderLog(); post(tmp);
    };
    text.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
    pane.replaceChildren(h("div", { class: "ms-chat" },
      h("div", { class: "ms-chat-head" }, h("button", { class: "btn ghost small ms-back", "aria-label": t("back"), onClick: () => { sel = null; page.querySelector(".ms-wrap")?.classList.remove("open"); stop(); draw(); } }, icon("back")),
        h("div", { class: "grow" }, h("b", {}, th.student_name || "—"), h("small", {}, [th.class_name, data.role === "admin" ? th.teacher_name : ""].filter(Boolean).join(" · "))), h("span", { class: "chip " + (th.kind === "parent_teacher" ? "" : "indigo") }, kindName(th.kind))),
      h("div", { class: "banner info ms-note" }, icon("info"), th.kind === "parent_teacher" ? t("ms_parent_note") : t("ms_student_note")),
      log, canWrite ? h("div", { class: "ms-compose" }, text, h("button", { class: "btn primary", onClick: () => send() }, icon("send"), t("ms_send"))) : h("div", { class: "banner info ms-note" }, icon("info"), t("ms_readonly"))));
    log.append(h("div", { class: "empty-note panel" }, th.last_body ? t("ms_loading") : t("ms_no_msgs")));
    await pull();
    stop(); timer = setInterval(pull, 2000);
    const list = setInterval(async () => { if (my !== openLoad || !alive()) return clearInterval(list); try { data = await api.get("/api/messages"); fillList(page.querySelector(".ms-list"), pane); badge(); } catch { /* later */ } }, 5000);
  }

  // ---- reports (administration)
  async function openFromReport(r) {
    if (!r.thread_id) return;
    data = await guarded(() => api.get("/api/messages")) || data;
    mode = "talks"; sel = r.thread_id; draw();
  }
  async function drawReports() {
    reports = await api.get("/api/messages/reports");
    page.replaceChildren(head(), reports.reports.length ? h("div", { class: "ms-reports" }, reports.reports.map((r) => h("div", { class: "panel ms-rep" + (r.status === "done" ? " done" : "") },
      h("div", { class: "row" }, h("b", {}, r.student_name || "—"), h("span", { class: "chip " + (r.kind === "parent_teacher" ? "" : "indigo") }, kindName(r.kind)), h("span", { class: "grow" }), h("span", { class: "muted small" }, clock(r.created_at))),
      h("blockquote", {}, h("div", { class: "ms-who" }, h("span", { class: "ms-role " + r.sender_role }, roleName(r.sender_role)), r.sender_name || ""), r.body, r.hidden ? h("em", { class: "muted" }, ` (${t("ms_hidden")})`) : null),
      r.reason ? h("p", { class: "muted" }, `${t("ms_reason")}: ${r.reason}`) : null,
      r.status === "open" ? h("div", { class: "row" },
        h("button", { class: "btn small", onClick: () => openFromReport(r) }, icon("mail"), t("ms_open_talk")),
        h("button", { class: "btn small", onClick: () => guarded(async () => { await api.post(`/api/reports/${r.id}/done`, {}); toast(t("ms_closed")); drawReports(); }) }, icon("check"), t("ms_keep")),
        h("button", { class: "btn small danger", onClick: () => guarded(async () => { await api.post(`/api/reports/${r.id}/done`, { hide: true }); toast(t("ms_closed")); drawReports(); }) }, icon("trash"), t("ms_hide_close"))) : h("span", { class: "chip green" }, t("ms_done"))))) : h("div", { class: "panel" }, h("p", { class: "muted" }, t("ms_reports_none"))));
  }

  draw();
  if (data.role === "admin" && data.connected) api.get("/api/messages/reports").then((r) => { reports = r; if (mode === "talks" && alive()) draw(); }).catch(() => {});
}
