"use strict";
// A teacher's messages on the phone: the conversations he has with parents and students of his classes, a new conversation (class -> student -> parent or student), and the chat itself.
// The server decides who may talk to whom (teaches_student, thread_writable); this screen only asks and shows.
import { h, clear, icon, t, api, me, newId, fmtWhen, fmtShort, errText, toast, linkify, NetErr } from "./core.js";
import { fitChat } from "./fit.js";
import { onlineLine, presenceSwitch } from "./presence.js";
import { attachPicker, sendFile, attachmentNode, withFile } from "./attach.js";
import { classLabel, markRead, shortName } from "./data.js";
import { T } from "./teacher.js";
import { myClasses, ensureLink } from "./teacher_classes.js";

const q = encodeURIComponent;
const initial = (s) => ([...(s || "?")][0] || "?").toUpperCase();
const kindLabel = (k) => (k === "parent_teacher" ? t("talkParent") : t("talkStudent"));
const mineFirst = (a, b) => String(b.last_at).localeCompare(String(a.last_at));

// the conversations of this teacher, with the name of the child, the last message and what is unread
async function loadThreads() {
  const threads = await api("GET", `/rest/v1/threads?select=id,kind,student_code,last_at&teacher_id=eq.${q(me().uid)}&order=last_at.desc&limit=200`);
  const out = { threads, names: {}, last: {}, unreadN: {} };
  if (!threads.length) return out;
  const ids = threads.map((x) => x.id).join(","), codes = [...new Set(threads.map((x) => x.student_code))].join(",");
  const [kids, reads, msgs] = await Promise.all([
    api("GET", `/rest/v1/students?select=code,display_name,class_id&code=in.(${codes})`),
    api("GET", `/rest/v1/thread_reads?select=thread_id,read_at&thread_id=in.(${ids})`),
    withFile(`/rest/v1/messages?select=id,thread_id,sender_id,body,created_at&thread_id=in.(${ids})&order=created_at.desc&limit=150`)]);
  kids.forEach((k) => { out.names[k.code] = { name: k.display_name || k.code, cls: k.class_id }; });
  const readAt = Object.fromEntries(reads.map((r) => [r.thread_id, r.read_at]));
  msgs.forEach((m) => {
    if (!out.last[m.thread_id]) out.last[m.thread_id] = m;
    if (m.sender_id !== me().uid && (!readAt[m.thread_id] || new Date(readAt[m.thread_id]) < new Date(m.created_at))) out.unreadN[m.thread_id] = (out.unreadN[m.thread_id] || 0) + 1;
  });
  return out;
}

let view = { sel: null, picking: false };                     // what is open: a conversation, or the «new message» steps
export const talkReset = () => { view = { sel: null, picking: false }; };
export function talkBack() { if (!view.sel && !view.picking) return false; view = { sel: null, picking: false }; T.repaint(); return true; }

export async function talkView(box, week) {
  if (view.picking) return pickView(box, week);
  clear(box, h("div", { class: "boot inline" }, h("i", {})));
  let data; try { data = await loadThreads(); } catch (e) { return clear(box, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: () => T.repaint() }, t("retry"))); }
  if (view.sel) { const th = data.threads.find((x) => x.id === view.sel); if (th) return chat(box, th, data); view.sel = null; }
  const row = (th) => {
    const who = data.names[th.student_code] || { name: th.student_code, cls: "" }, last = data.last[th.id], un = data.unreadN[th.id];
    return h("button", { class: "thread" + (un ? " unread" : ""), onclick: () => { view.sel = th.id; T.repaint(); } },
      h("span", { class: "avatar" }, initial(who.name)),
      h("span", { class: "tx" }, h("b", {}, shortName(who.name)), h("small", {}, kindLabel(th.kind)), h("small", { dir: "auto" }, last ? (last.body || (last.attachment_path ? t("attachPreview") : "—")) : "—")),
      last ? h("span", { class: "when" }, fmtShort(last.created_at)) : null, un ? h("span", { class: "dot" }, un > 99 ? "99+" : String(un)) : null);
  };
  clear(box, h("div", { class: "row" }, h("p", { class: "muted small grow" }, t("tTalkLead")), h("button", { class: "btn primary small", onclick: () => { view.picking = true; T.repaint(); } }, icon("plus"), t("tTalkNew"))), presenceSwitch(),
    data.threads.length ? h("div", { class: "threads card tthreads" }, [...data.threads].sort(mineFirst).map(row)) : h("div", { class: "empty" }, icon("mail"), h("b", {}, t("tNoTalks")), h("span", {}, t("tNoTalksText"))));
}

// new message: the class, then the child, then who to write to (parent or student)
async function pickView(box, week) {
  const st = { cls: null, kid: null };
  const back = h("button", { class: "btn small", onclick: () => { if (st.kid) st.kid = null; else if (st.cls) st.cls = null; else { view.picking = false; return T.repaint(); } draw(); } }, t("back"));
  const body = h("div", {}), draw = async () => {
    clear(body, h("div", { class: "boot inline" }, h("i", {})));
    try {
      if (!st.cls) {
        const all = await myClasses(week), classes = [...new Map(all.map((c) => [c.class_id, c])).values()];
        return clear(body, h("h3", {}, t("tChooseClass")), classes.length ? h("div", { class: "pick full" }, classes.map((c) => h("button", { class: "row", onclick: () => { st.cls = c; draw(); } }, h("span", { class: "avatar" }, classLabel(c.class_id).slice(-1)), h("div", { class: "tx" }, h("b", {}, classLabel(c.class_id)))))) : h("div", { class: "empty" }, t("tNoClasses")));
      }
      if (!st.kid) {
        await ensureLink(st.cls, week.name);
        const kids = await api("GET", `/rest/v1/students?select=code,display_name&class_id=eq.${q(st.cls.class_id)}&archived_at=is.null&order=display_name&limit=300`);
        return clear(body, h("h3", {}, `${t("tChooseStudent")} · ${classLabel(st.cls.class_id)}`), kids.length ? h("div", { class: "pick full" }, kids.map((k) => h("button", { class: "row", onclick: () => { st.kid = k; draw(); } }, h("span", { class: "avatar" }, initial(k.display_name || k.code)), h("div", { class: "tx" }, h("b", {}, k.display_name || k.code))))) : h("div", { class: "empty" }, t("tNoStudents")));
      }
      const go = (kind) => open(kind, st.kid.code);
      clear(body, h("h3", {}, st.kid.display_name || st.kid.code), h("div", { class: "pick full" },
        h("button", { class: "row", onclick: () => go("parent_teacher") }, icon("user"), h("div", { class: "tx" }, h("b", {}, t("tToParent")))),
        h("button", { class: "row", onclick: () => go("student_teacher") }, icon("study"), h("div", { class: "tx" }, h("b", {}, t("tToStudent"))))));
    } catch (e) { clear(body, h("div", { class: "note bad" }, errText(e))); }
  };
  clear(box, h("div", { class: "row" }, back, h("h2", { style: "margin:0 .6rem" }, t("tTalkNew"))), body); draw();
}
async function open(kind, code) {                // one conversation per teacher, child and kind (the server keeps it unique): a second tap finds the first
  try {
    let got = await api("GET", `/rest/v1/threads?select=id&teacher_id=eq.${q(me().uid)}&student_code=eq.${q(code)}&kind=eq.${kind}&limit=1`);
    if (!got.length) {
      try { got = await api("POST", "/rest/v1/threads?select=id", { kind, teacher_id: me().uid, student_code: code }, { Prefer: "return=representation" }); }
      catch (e) { if (e.status !== 409) throw e; got = await api("GET", `/rest/v1/threads?select=id&teacher_id=eq.${q(me().uid)}&student_code=eq.${q(code)}&kind=eq.${kind}&limit=1`); }
    }
    view = { sel: got[0].id, picking: false }; T.repaint();
  } catch (e) { toast(e.status === 403 ? t("tTalkRefused") : errText(e), true); }
}

function chat(box, th, data) {
  const who = data.names[th.student_code] || { name: th.student_code, cls: "" };
  const log = h("div", { class: "log", "aria-live": "polite" }), seen = new Set(); let last = "", busy = false, tmpN = 0, timer = null;
  const text = h("textarea", { rows: "1", maxlength: "1000", placeholder: t("writeHere"), "aria-label": t("writeHere") });
  const bubble = (m) => {
    const own = m.sender_id === me().uid;
    return h("div", { class: "bubble" + (own ? " mine" : "") + (m.pending ? " pending" : "") + (m.failed ? " failed" : "") }, m.body ? h("p", {}, ...linkify(m.body)) : null, attachmentNode(m),
      h("div", { class: "meta" }, m.failed ? h("button", { onclick: () => { node.get(m.id)?.remove(); node.delete(m.id); send(m.body, m.cid, m.att, m.path); } }, t("sendFailRetry")) : h("span", {}, m.pending ? t("sending") : fmtWhen(m.created_at))));
  };
  const node = new Map();
  const add = (rows) => {
    const fresh = rows.filter((m) => !seen.has(m.id)); if (!fresh.length) return false;
    if (!seen.size) log.replaceChildren();
    fresh.forEach((m) => { seen.add(m.id); last = m.created_at; log.append(bubble(m)); });
    log.scrollTop = log.scrollHeight; return fresh.some((m) => m.sender_id !== me().uid);
  };
  const show = (tmp) => { const n = bubble(tmp), old = node.get(tmp.id); old ? old.replaceWith(n) : log.append(n); node.set(tmp.id, n); log.scrollTop = log.scrollHeight; };
  async function send(body, cid, att, path) {     // the message has its own id from the first try: a try whose answer was lost does not send it twice
    const tmp = { id: "tmp" + (++tmpN), cid: cid || newId(), sender_id: me().uid, body, created_at: new Date().toISOString(), pending: true, att, path, attachment_path: att ? "pending" : "", attachment_name: att ? att.name : "" };
    if (!seen.size && !node.size) log.replaceChildren(); show(tmp);
    try {
      let r;
      if (att && !tmp.path) tmp.path = await sendFile(th.id, att);                // the file goes first; a second try of the same message does not send it again
      const row = { id: tmp.cid, thread_id: th.id, body };
      if (tmp.path) { row.attachment_path = tmp.path; row.attachment_name = att.name; }
      try { r = await api("POST", "/rest/v1/messages", row, { Prefer: "return=representation" }); }
      catch (e) {
        if (e.status !== 409) throw e;
        r = await withFile(`/rest/v1/messages?select=id,sender_id,body,created_at&id=eq.${tmp.cid}&thread_id=eq.${th.id}&limit=1`);
        if (!r || !r.length || r[0].sender_id !== me().uid) throw e;
      }
      node.get(tmp.id)?.remove(); node.delete(tmp.id); add(r);
    } catch (e) { tmp.pending = false; tmp.failed = true; show(tmp); toast(e instanceof NetErr ? t("sendFail") : e.status === 413 ? t("attachBig") : e.status === 403 ? t("tTalkRefused") : errText(e), true); }
  }
  const pull = async (first) => {
    if (busy) return; busy = true;
    try {
      const rows = await withFile(`/rest/v1/messages?select=id,sender_id,body,created_at&thread_id=eq.${th.id}${!first && last ? "&created_at=gt." + q(last) : ""}&order=created_at.${first ? "desc" : "asc"}&limit=${first ? 300 : 100}`);
      const got = add(first ? rows.reverse() : rows);
      if (first && !rows.length) log.replaceChildren(h("div", { class: "empty" }, icon("mail"), h("b", {}, t("noMsgs"))));
      if (first || got) markRead(th.id).catch(() => { /* the read mark is a convenience: a lost one only keeps a number on the list a little longer */ });
    } catch (e) { if (first && !seen.size) log.replaceChildren(e instanceof NetErr ? h("div", { class: "note lock-note" }, icon("info"), t("offlineCopy")) : h("div", { class: "note bad" }, errText(e))); }
    busy = false;
  };
  const picker = attachPicker();
  const go = () => { const b = text.value.trim(), a = picker.get(); if (!b && !a) return; text.value = ""; picker.clear(); send(b, undefined, a); text.focus(); };
  text.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); go(); } });
  const pane = h("div", { class: "chat" },
    h("div", { class: "chat-head" }, h("button", { class: "btn ghost small", "aria-label": t("back"), onclick: () => talkBack() }, icon("back")), h("span", { class: "avatar" }, initial(who.name)),
      h("div", { class: "tx" }, h("b", {}, shortName(who.name)), h("small", {}, who.cls ? classLabel(who.cls) : ""), onlineLine(th.id, () => pane.isConnected && view.sel === th.id)), h("span", { class: "chip " + (th.kind === "parent_teacher" ? "" : "indigo") }, kindLabel(th.kind))),
    log, h("div", { class: "compose-wrap" }, picker.chip, h("div", { class: "compose" }, picker.input, picker.button, text, h("button", { class: "btn primary", onclick: go }, icon("send"), t("sendBtn")))));
  clear(box, h("div", { class: "talk open" }, pane));
  const unfit = fitChat(pane, log);            // the conversation fills the page; the messages scroll inside it
  log.append(h("div", { class: "empty" }, t("loading"))); pull(true);
  timer = setInterval(() => { if (!log.isConnected) { clearInterval(timer); unfit(); return; } if (!document.hidden) pull(false); }, 3000);
}
