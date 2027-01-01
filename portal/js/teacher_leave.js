"use strict";
// «طلب إجازة» on the teacher's phone: a button under his week that opens the form (days and a short reason) and his own requests with the administration's answers. The server decides who
// may write what (a teacher writes only his own, only as waiting; the administration answers). A school server that has not got the leave part of schema.sql yet shows nothing here.
import { h, clear, icon, t, api, fmtDay, errText, toast, say } from "./core.js";

const q = encodeURIComponent;
const tf = (k, o) => Object.entries(o).reduce((s, [a, b]) => s.replace(`{${a}}`, b), t(k));
const pad = (x) => String(x).padStart(2, "0");
const today = () => { const n = new Date(); return `${n.getFullYear()}-${pad(n.getMonth() + 1)}-${pad(n.getDate())}`; };
const days = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000) + 1;
const SEEN = "leave_seen";
const seenIds = () => { try { return new Set(JSON.parse(localStorage.getItem(SEEN) || "[]")); } catch { return new Set(); } };
const markSeen = (rows) => { try { localStorage.setItem(SEEN, JSON.stringify(rows.filter((r) => r.status !== "pending").map((r) => r.id).slice(-200))); } catch { /* nothing kept: the number simply shows again */ } };

export function leaveBox() {
  const box = h("div", { class: "card", hidden: true }), body = h("div", { class: "stack", hidden: true }), msg = h("div", { role: "alert" }), list = h("div", { class: "stack" });
  const num = h("b", { class: "dot", hidden: true });
  const toggle = h("button", { class: "btn", type: "button", "aria-expanded": "false" }, icon("timetable"), t("tLeaveBtn"), " ", num);
  let rows = [];
  const unread = () => { const s = seenIds(); return rows.filter((r) => r.status !== "pending" && !s.has(r.id)).length; };
  const paintNum = () => { const n = unread(); num.textContent = String(n || ""); num.hidden = !n; };
  const status = (r) => h("span", { class: "chip " + (r.status === "approved" ? "green" : r.status === "pending" ? "amber" : "") }, t(r.status === "pending" ? "tLeaveWaiting" : r.status === "approved" ? "tLeaveYes" : "tLeaveNo"));
  const draw = () => clear(list, h("h3", {}, t("tLeaveMine")), rows.length ? rows.map((r) => h("div", { class: "card" },
    h("div", { class: "row" }, h("b", {}, r.from_day === r.to_day ? fmtDay(r.from_day) : `${fmtDay(r.from_day)} – ${fmtDay(r.to_day)} (${tf("tLeaveDays", { n: days(r.from_day, r.to_day) })})`), status(r)),
    r.reason ? h("p", { class: "muted small" }, r.reason) : null,
    r.answer ? h("p", { class: "small" }, h("b", {}, t("tLeaveReply")), " ", r.answer) : null,
    r.status === "pending" ? h("button", { class: "btn small", type: "button", onclick: async () => {
      try { await api("DELETE", `/rest/v1/leave_requests?id=eq.${q(r.id)}&status=eq.pending`, undefined, { Prefer: "return=minimal" }); toast(t("tLeaveTaken")); load(); } catch (e) { toast(errText(e), true); }
    } }, icon("trash"), t("tLeaveTake")) : null)) : h("p", { class: "muted small" }, t("tLeaveNone")));
  async function load() {
    try { rows = await api("GET", "/rest/v1/leave_requests?select=id,from_day,to_day,reason,status,answer&order=from_day.desc,at.desc&limit=50"); }
    catch (e) { if (e.status === 404) return; box.hidden = true; return; }      // an older school server: no such table yet
    box.hidden = false; draw(); paintNum();
    if (!body.hidden) { markSeen(rows); paintNum(); }
  }
  const from = h("input", { type: "date", min: today(), value: today(), "aria-label": t("tLeaveFrom") });
  const to = h("input", { type: "date", min: today(), "aria-label": t("tLeaveTo") });
  const why = h("textarea", { rows: 3, maxlength: 300, placeholder: t("tLeaveWhy"), "aria-label": t("tLeaveWhy") });
  const send = h("button", { class: "btn primary", type: "button" }, icon("check"), t("tLeaveSend"));
  send.addEventListener("click", async () => {
    if (!from.value) return say(msg, t("tLeavePick"), true);
    const end = to.value || from.value;
    if (end < from.value) return say(msg, t("tLeaveOrder"), true);
    send.disabled = true;
    try {
      await api("POST", "/rest/v1/leave_requests", { from_day: from.value, to_day: end, reason: why.value.replace(/\s+/g, " ").trim().slice(0, 300) }, { Prefer: "return=minimal" });
      to.value = why.value = ""; clear(msg); toast(t("tLeaveSent")); load();
    } catch (e) { say(msg, e.status === 403 ? t("tLeaveRefused") : errText(e), true); }
    send.disabled = false;
  });
  clear(body, h("p", { class: "muted small" }, t("tLeaveLead")), h("label", { class: "mk-cell" }, h("span", {}, t("tLeaveFrom")), from), h("label", { class: "mk-cell" }, h("span", {}, t("tLeaveTo")), to), why, send, msg, list);
  toggle.addEventListener("click", () => {
    body.hidden = !body.hidden; toggle.setAttribute("aria-expanded", String(!body.hidden));
    if (!body.hidden) { markSeen(rows); paintNum(); }
  });
  clear(box, toggle, body);
  load();
  return box;
}
