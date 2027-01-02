"use strict";
// Messages: the conversations of the child (parents' talk and the student's talk), a chat with fast refresh, new message, and the report button.
import { h, clear, icon, t, api, me, fmtWhen, fmtShort, errText, toast, linkify, lsGet, lsSet, NetErr, newId } from "./core.js";
import { attachPicker, sendFile, attachmentNode, withFile } from "./attach.js";
import { S, kid, kidName, teachers, teachersCopy, threadsFor, threadsCopy, markRead, MY_KIND } from "./data.js";

const kindLabel = (k) => (k === "parent_teacher" ? t("talkParent") : t("talkStudent"));
const kindNote = (k) => (k === "parent_teacher" ? t("talkParentNote") : t("talkStudentNote"));
const roleName = (r) => t(r) === r ? "" : t(r);
const initial = (s) => ([...(s || "?")][0] || "?").toUpperCase();

export async function viewMessages(box, ctx) {
  const k = kid();
  // What was seen last time shows at once (also with no internet); the fresh answer replaces it a moment later.
  let data = threadsCopy(k) || { threads: [], last: {}, unread: {}, unreadN: {}, readAt: {}, count: 0, wait: true }, team = teachersCopy(k) || [], sel = null, picking = false, offline = false;
  const teacherOf = (th) => team.find((x) => x.id === th.teacher_id) || { id: th.teacher_id, name: "", subjects: [] };
  const teacherName = (th) => teacherOf(th).name || (data.last[th.id] && data.last[th.id].sender_role === "teacher" && data.last[th.id].sender_name) || t("teacher");
  const root = h("div", { class: "talk" }), side = h("div", { class: "threads card" }), pane = h("div", { class: "chat", style: "display:none" });
  root.append(side, pane); clear(box, root);

  const fresh = async () => {
    try { const [d, tm] = await Promise.all([threadsFor(k), teachers(k)]); data = d; team = tm; offline = false; S.unread = d.count; ctx.badge(); }
    catch (e) { if (!(e instanceof NetErr)) { data.wait = false; drawSide(); throw e; } offline = true; data.wait = false; }
    drawSide();
  };
  ctx.onBack && ctx.onBack(() => { if (!sel && !picking) return false; sel = null; picking = false; drawSide(); drawPane(); return true; });      // Android's back closes the open conversation first
  const drawSide = () => {
    root.classList.toggle("open", !!sel || picking);
    clear(side, h("div", { class: "head" }, h("h2", {}, icon("talk"), t("messages")), h("span", { class: "grow" }), h("button", { class: "btn primary small", onclick: () => { picking = true; sel = null; drawSide(); drawPane(); } }, icon("plus"), t("newMsg"))),
      data.threads.length ? data.threads.map((th) => {
        const last = data.last[th.id], un = data.unread[th.id];
        return h("button", { class: "thread" + (un ? " unread" : ""), "aria-current": sel === th.id ? "true" : "false", onclick: () => { sel = th.id; picking = false; drawSide(); drawPane(); } },
          h("span", { class: "avatar" }, initial(teacherName(th))), h("span", { class: "tx" }, h("b", {}, teacherName(th), h("span", { class: "chip " + (th.kind === "parent_teacher" ? "" : "indigo") }, th.kind === "parent_teacher" ? t("parent") : t("student"))),
            h("small", { dir: "auto" }, last ? (last.body || (last.attachment_path ? t("attachPreview") : "—")) : "—")), last ? h("span", { class: "when" }, fmtShort(last.created_at)) : null, un ? h("span", { class: "dot", title: `${data.unreadN[th.id]}` }, data.unreadN[th.id] > 99 ? "99+" : String(data.unreadN[th.id] || 1)) : null);
      }) : data.wait ? h("div", { class: "empty" }, t("loading")) : h("div", { class: "empty" }, icon("mail"), h("b", {}, t("noThreads")), h("span", {}, t("noThreadsText"))));
    if (offline) side.insertBefore(h("div", { class: "note lock-note" }, icon("info"), t("offlineCopy")), side.children[1] || null);
  };

  const drawPick = () => {
    pane.style.display = "";
    clear(pane, h("div", { class: "chat-head" }, h("button", { class: "btn ghost small", onclick: () => { picking = false; drawSide(); drawPane(); } }, icon("back"), t("back")), h("div", { class: "tx" }, h("b", {}, t("chooseTeacher")), h("small", {}, `${t("forWho")} ${kidName(k)} · ${S.role === "student" ? t("talkStudent") : t("talkParent")}`))),
      h("div", { class: "pick", style: "padding:.6rem" }, team.length ? team.map((m) => h("button", { type: "button", class: "row pick-row", onclick: () => start(m) }, h("span", { class: "avatar" }, initial(m.name)), h("span", { class: "tx" }, h("b", {}, m.name || t("teacher")), h("small", {}, m.subjects.join("، "))), icon("chevron"))) : h("div", { class: "empty" }, h("b", {}, t("noTeachers")))));
  };
  async function start(m) {
    const have = data.threads.find((x) => x.teacher_id === m.id && x.kind === MY_KIND());
    if (have) { sel = have.id; picking = false; drawSide(); return drawPane(); }
    try {
      const made = await api("POST", "/rest/v1/threads?select=id,kind,teacher_id,last_at", { kind: MY_KIND(), teacher_id: m.id, student_code: k.code }, { Prefer: "return=representation" });
      data = await threadsFor(k); sel = made[0].id; picking = false; drawSide(); drawPane();
    } catch (e) { toast(errText(e), true); }
  }

  let stop = null;
  const drawPane = () => {
    if (stop) { stop(); stop = null; }
    if (picking) return drawPick();
    const th = data.threads.find((x) => x.id === sel);
    if (!th) { pane.style.display = "none"; return; }
    pane.style.display = "";
    const mine = th.kind === MY_KIND(), log = h("div", { class: "log", "aria-live": "polite" }), seen = new Set();
    const tn = teacherName(th), who = th.kind === "parent_teacher" ? t("parent") : t("student");
    const bubble = (m) => {
      const own = m.sender_id === me().uid, rn = roleName(m.sender_role), nm = m.sender_role === "teacher" || m.sender_role === "admin" ? (m.sender_name || tn) : "";
      const rep = h("div", { class: "report-box", hidden: true });
      const b = h("div", { class: "bubble" + (own ? " mine" : "") + (m.pending ? " pending" : "") + (m.failed ? " failed" : "") },
        // A label only where it tells something new: never on your own messages, and not on the teacher whose name is already at the top of the chat
        !own && (m.sender_role === "admin" || !mine) ? h("div", { class: "who" }, h("span", { class: "r " + (m.sender_role || "") }, rn || "—"), nm) : null,
        m.body ? h("p", {}, ...linkify(m.body)) : null, attachmentNode(m),
        h("div", { class: "meta" }, m.failed ? h("button", { onclick: () => retry(m) }, t("sendFailRetry")) : h("span", {}, m.pending ? t("sending") : fmtWhen(m.created_at)), own || m.pending || m.failed ? null : h("button", { onclick: () => { rep.hidden = !rep.hidden; } }, icon("flag"), t("report"))), rep);
      const why = h("input", { type: "text", maxlength: "200", placeholder: t("reportWhy") });
      rep.append(why, h("button", { class: "btn small", onclick: async () => {
        try { await api("POST", "/rest/v1/message_reports", { message_id: m.id, reason: why.value.trim() }); toast(t("reportDone")); rep.hidden = true; }
        catch (e) { toast(e.status === 409 ? t("reportAgain") : errText(e), true); }
      } }, t("reportSend")), h("button", { class: "btn ghost small", onclick: () => { rep.hidden = true; } }, t("cancel")));
      return b;
    };
    let last = "", all = lsGet("tm_" + th.id) || [], newFrom = null, tmpN = 0;
    const readAt = Date.parse(data.readAt && data.readAt[th.id]) || 0, hadUnread = !!(data.unreadN && data.unreadN[th.id]), nodes = new Map();
    const emptyBox = () => h("div", { class: "empty" }, icon("mail"), h("b", {}, t("noMsgs")));
    const remember = () => lsSet("tm_" + th.id, all.slice(-60));
    const add = (rows) => {
      const near = log.scrollHeight - log.scrollTop - log.clientHeight < 80, fresh = rows.filter((m) => !seen.has(m.id));
      if (!fresh.length) return false;
      if (!seen.size) {
        log.replaceChildren();
        if (hadUnread && newFrom === null) { const f = fresh.find((m) => m.sender_id !== me().uid && Date.parse(m.created_at) > readAt); if (f) newFrom = f.id; }   // the line «new messages» goes above the first unread one
      }
      pane.querySelector(".kind-note")?.remove();
      fresh.forEach((m) => {
        seen.add(m.id); all.push(m); last = m.created_at;
        if (m.id === newFrom) log.append(h("div", { class: "newline", role: "separator" }, h("span", {}, t("newMsgs"))));
        log.append(bubble(m));
      });
      if (near || fresh.some((m) => m.sender_id === me().uid) || fresh.length === rows.length) log.scrollTop = log.scrollHeight;     // always down to the newest, where the writing box is
      return fresh.some((m) => m.sender_id !== me().uid);
    };
    const text = h("textarea", { rows: "1", maxlength: "1000", placeholder: t("writeHere"), "aria-label": t("writeHere") });
    // The message shows at once; a failed one stays with «try again» (nothing is lost, nothing waits for the server).
    const showTmp = (tmp) => { const n = bubble(tmp), old = nodes.get(tmp.id); old ? old.replaceWith(n) : log.append(n); nodes.set(tmp.id, n); log.scrollTop = log.scrollHeight; };
    const post = async (tmp) => {
      try {
        // The message has its own id from the first try. If an earlier try did arrive (its answer was lost), the server says «already there» (409): the message is then asked for, not stored again.
        let r;
        if (tmp.att && !tmp.path) tmp.path = await sendFile(th.id, tmp.att);              // the file goes first; a second try of the same message does not send it again
        const row = { id: tmp.cid, thread_id: th.id, body: tmp.body };
        if (tmp.path) { row.attachment_path = tmp.path; row.attachment_name = tmp.att.name; }
        try { r = await api("POST", "/rest/v1/messages", row, { Prefer: "return=representation" }); }
        catch (e) {
          if (e.status !== 409) throw e;
          r = await withFile(`/rest/v1/messages?select=id,sender_id,sender_role,sender_name,body,created_at&id=eq.${tmp.cid}&thread_id=eq.${th.id}&limit=1`);
          if (!r || !r.length || r[0].sender_id !== me().uid) throw e;
        }
        nodes.get(tmp.id)?.remove(); nodes.delete(tmp.id); add(r); remember();
        threadsFor(k).then((d) => { data = d; drawSide(); }).catch(() => {});
      } catch (e) { tmp.pending = false; tmp.failed = true; showTmp(tmp); toast(e.status === 413 ? t("attachBig") : e instanceof Error && e.status ? t("sendFail") : errText(e), true); }
    };
    const picker = attachPicker();
    const sendBody = (body, cid, att, path) => { if (!seen.size && !nodes.size) log.replaceChildren(); const tmp = { id: "tmp" + (++tmpN), cid: cid || newId(), sender_id: me().uid, sender_role: S.role, body, created_at: new Date().toISOString(), pending: true, att, path, attachment_path: att ? "pending" : "", attachment_name: att ? att.name : "" }; showTmp(tmp); post(tmp); };
    const retry = (m) => { nodes.get(m.id)?.remove(); nodes.delete(m.id); sendBody(m.body, m.cid, m.att, m.path); };
    const send = () => { const body = text.value.trim(), att = picker.get(); if (!body && !att) return; text.value = ""; picker.clear(); grow(); sendBody(body, undefined, att); text.focus(); };
    // the box grows with what is typed (up to 8rem), and the counter shows when the 1000-character limit is near
    const count = h("span", { class: "count", hidden: true, "aria-live": "polite" });
    const grow = () => { text.style.height = "auto"; text.style.height = Math.min(text.scrollHeight + 2, 128) + "px"; const n = text.value.length; count.hidden = n < 800; count.textContent = `${n} / 1000`; count.classList.toggle("full", n >= 1000); };
    text.addEventListener("input", grow);
    text.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); send(); } });
    // the keyboard must not cover the box: when it opens, the box is brought into view
    text.addEventListener("focus", () => setTimeout(() => { try { text.scrollIntoView({ block: "end" }); } catch { /* old browser */ } log.scrollTop = log.scrollHeight; }, 320));
    clear(pane,
      h("div", { class: "chat-head" }, h("button", { class: "btn ghost small only-phone", "aria-label": t("back"), onclick: () => { sel = null; drawSide(); drawPane(); } }, icon("back")), h("span", { class: "avatar" }, initial(tn)),
        h("div", { class: "tx" }, h("b", {}, tn), h("small", {}, teacherOf(th).subjects.join("، "))), h("span", { class: "chip " + (th.kind === "parent_teacher" ? "" : "indigo") }, kindLabel(th.kind))),
      h("div", { class: "note lock-note kind-note" }, icon("info"), kindNote(th.kind)),      // explains who is in the conversation; it goes once there are messages
      log,
      mine ? h("div", { class: "compose-wrap" }, picker.chip, h("div", { class: "compose" }, picker.input, picker.button, text, h("button", { class: "btn primary", onclick: send }, icon("send"), t("sendBtn"))), h("div", { class: "compose-hint" }, h("span", { class: "keys-hint" }, t("enterHint")), count)) : h("div", { class: "note lock-note" }, icon("lock"), t("readOnly").replace("{who}", who)),
      h("div", { class: "foot-note" }, icon("info"), t("watched")));
    if (all.length) add(all.splice(0)); else log.append(data.last[th.id] ? h("div", { class: "empty" }, t("loading")) : emptyBox());   // the copy shows at once; an empty conversation has nothing to load
    // On a phone the conversation fills the screen under the top bar, so the writing box is in view at once and the keyboard pushes it up instead of covering it.
    const fit = () => {
      if (!pane.isConnected) return;
      if (!matchMedia("(max-width: 720px)").matches) { pane.style.height = ""; return; }
      const vv = window.visualViewport, vh = vv ? vv.height : innerHeight, bar = document.querySelector(".sticky")?.offsetHeight || 0;
      pane.style.height = Math.max(240, vh - bar - 10) + "px";
      window.scrollTo(0, Math.max(0, pane.getBoundingClientRect().top + window.scrollY - bar - 4));
      log.scrollTop = log.scrollHeight;
    };
    requestAnimationFrame(fit); setTimeout(fit, 250);
    window.visualViewport?.addEventListener("resize", fit);
    const unfit = () => { window.visualViewport?.removeEventListener("resize", fit); pane.style.height = ""; };
    let busy = false;
    const pull = async (first) => {
      if (busy) return; busy = true;
      try {
        // the first time: everything (newest 300), so a message the administration hid is gone from the copy too; afterwards only the newer ones
        let rows = await withFile(`/rest/v1/messages?select=id,sender_id,sender_role,sender_name,body,created_at&thread_id=eq.${th.id}${!first && last ? "&created_at=gt." + encodeURIComponent(last) : ""}&order=created_at.${first ? "desc" : "asc"}&limit=300`);
        if (first) { rows = rows.reverse(); const ids = new Set(rows.map((m) => m.id)); if ([...seen].some((id) => !ids.has(id))) { seen.clear(); all.length = 0; last = ""; log.replaceChildren(); } }
        if (first && !rows.length && !seen.size) log.replaceChildren(emptyBox());
        const incoming = add(rows); remember();
        if (data.unread[th.id] || incoming) { markRead(th.id).catch(() => {}); data.unread[th.id] = false; data.unreadN[th.id] = 0; data.count = Object.values(data.unreadN).reduce((a, n) => a + n, 0); S.unread = Math.max(0, data.count); ctx.badge(); drawSide(); }
      } catch (e) { if (first && !seen.size) log.replaceChildren(e instanceof NetErr ? h("div", { class: "note lock-note" }, icon("info"), t("offlineCopy")) : h("div", { class: "note bad" }, errText(e))); }
      busy = false;
    };
    pull(true);
    const timer = setInterval(() => { if (!document.hidden) pull(false); }, 3000);
    stop = () => { clearInterval(timer); unfit(); };
    ctx.onLeave(() => stop && stop());
  };

  drawSide(); drawPane();
  fresh().catch(() => {});
  // the list itself refreshes now and then (new conversations, previews, the unread numbers)
  const every = setInterval(async () => { try { const d = await threadsFor(k); data = d; offline = false; S.unread = d.count; ctx.badge(); drawSide(); } catch { offline = true; drawSide(); } }, 20000);
  ctx.onLeave(() => clearInterval(every));

}
