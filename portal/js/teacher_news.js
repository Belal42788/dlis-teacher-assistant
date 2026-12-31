"use strict";
// A teacher's announcements from the phone: for the families, or for the whole school. He sees and deletes only his own (the server enforces it, like the limits:
// no picture, never the public website, never the staff only). His name is added at the end so the families know who wrote it.
import { h, clear, icon, t, api, me, newId, fmtDay, errText, toast, say } from "./core.js";
import { T } from "./teacher.js";

const q = encodeURIComponent;
const tf = (k, o) => Object.entries(o).reduce((s, [a, b]) => s.replace(`{${a}}`, b), t(k));
const today = () => { const n = new Date(), p = (x) => String(x).padStart(2, "0"); return `${n.getFullYear()}-${p(n.getMonth() + 1)}-${p(n.getDate())}`; };

export async function newsView(box, week) {
  const msg = h("div", { role: "alert" }), list = h("div", { class: "stack" });
  const load = async () => {
    clear(list, h("div", { class: "boot inline" }, h("i", {})));
    try {
      const rows = await api("GET", `/rest/v1/announcements?select=id,title,body,audience,starts_on,ends_on,created_at&created_by=eq.${q(me().uid)}&order=created_at.desc&limit=50`);
      clear(list, rows.length ? rows.map(row) : h("div", { class: "empty" }, icon("news"), h("b", {}, t("tNewsNone"))));
    } catch (e) { clear(list, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: load }, t("retry"))); }
  };
  const row = (r) => {
    const over = r.ends_on && r.ends_on < today();
    return h("div", { class: "card" }, h("b", {}, r.title), h("div", { class: "row" }, h("span", { class: "chip " + (r.audience === "all" ? "indigo" : "") }, t(r.audience === "all" ? "tNewsAll" : "tNewsParents")),
      h("span", { class: "muted small" }, [fmtDay(r.created_at), r.ends_on ? `${over ? t("tNewsEnded") : t("tNewsUntil")} ${fmtDay(r.ends_on)}` : ""].filter(Boolean).join(" · "))),
      h("p", { class: "small", style: "white-space:pre-wrap" }, r.body),
      h("button", { class: "btn small", onclick: async () => {
        if (!window.confirm(tf("tDeleteSure", { title: r.title }))) return;
        try { await api("DELETE", `/rest/v1/announcements?id=eq.${q(r.id)}`, undefined, { Prefer: "return=minimal" }); load(); } catch (e) { toast(errText(e), true); }
      } }, icon("trash"), t("tDelete")));
  };
  const title = h("input", { type: "text", maxlength: 120, placeholder: t("tTitle"), "aria-label": t("tTitle") });
  const body = h("textarea", { rows: 4, maxlength: 1500, placeholder: t("tNewsBody"), "aria-label": t("tNewsBody") });
  const who = h("select", { "aria-label": t("tNewsFor") }, h("option", { value: "parents" }, t("tNewsParents")), h("option", { value: "all" }, t("tNewsAll")));
  const ends = h("input", { type: "date", min: today(), "aria-label": t("tNewsEnds") });
  const id = { v: newId() }, send = h("button", { class: "btn primary", type: "button" }, icon("check"), t("tNewsSend"));
  send.addEventListener("click", async () => {
    const name = title.value.replace(/\s+/g, " ").trim().slice(0, 120), text = body.value.trim();
    if (!name || !text) return say(msg, t("tNewsNeed"), true);
    send.disabled = true;
    const row = { id: id.v, title: name, body: `${text}\n\n— ${week.name || ""}`.trim().slice(0, 2000), audience: who.value };
    if (ends.value) row.ends_on = ends.value;
    try {
      try { await api("POST", "/rest/v1/announcements", row, { Prefer: "return=minimal" }); } catch (e) { if (e.status !== 409) throw e; }      // the same form sent twice (a lost answer): the first one stands
      id.v = newId(); title.value = body.value = ends.value = ""; clear(msg); toast(t("tNewsSent")); load();
    } catch (e) { say(msg, e.status === 403 ? t("tNewsRefused") : errText(e), true); }
    send.disabled = false;
  });
  clear(box, h("p", { class: "muted small" }, t("tNewsLead")), h("div", { class: "card stack" }, title, body, h("label", { class: "mk-cell" }, h("span", {}, t("tNewsFor")), who), h("label", { class: "mk-cell" }, h("span", {}, t("tNewsEnds")), ends), msg, h("div", { class: "row" }, send)), list);
  load();
}
