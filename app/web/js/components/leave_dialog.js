import { h, modal, toast } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { dateField } from "./date3.js";
import { fmtShort, todayIso } from "../labels.js";

// «طلب إجازة» for a teacher: one small window with the form and, under it, his own requests with the administration's answers. The button sits on the Today page; it shows a little
// number for answers he has not read yet (the ids he has read are kept in this browser).
const SEEN = "leave_seen";
const seenIds = () => { try { return new Set(JSON.parse(localStorage.getItem(SEEN) || "[]")); } catch { return new Set(); } };
const markSeen = (items) => { try { localStorage.setItem(SEEN, JSON.stringify(items.filter((x) => x.status !== "pending").map((x) => x.id).slice(-200))); } catch { /* a browser that keeps nothing just shows the number again */ } };
const unread = (items) => { const s = seenIds(); return items.filter((x) => x.status !== "pending" && !s.has(x.id)).length; };
const dayCount = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000) + 1;

export const statusTag = (status, waiting = "lv_s_pending") => h("span", { class: `tag ${status === "approved" ? "ok" : status === "pending" ? "warn" : ""}` }, t(status === "pending" ? waiting : `lv_s_${status}`));
export const rangeText = (r) => (r.from_day === r.to_day ? fmtShort(r.from_day) : `${t("lv_range", { a: fmtShort(r.from_day), b: fmtShort(r.to_day) })} (${t("lv_days_n", { n: dayCount(r.from_day, r.to_day) })})`);

// The button: hidden until the school server says this person is a teacher who can use it.
export function leaveButton() {
  const num = h("b", { class: "nav-dot", hidden: true });
  const btn = h("button", { class: "btn", type: "button", hidden: true, onClick: () => leaveDialog(() => refresh()) }, t("lv_btn"), " ", num);
  async function refresh() {
    let d;
    try { d = await api.get("/api/leave/mine"); } catch { return; }
    btn.hidden = !d.connected;
    const n = d.connected ? unread(d.items) : 0;
    num.textContent = String(n || ""); num.hidden = !n;
  }
  refresh();
  return btn;
}

export async function leaveDialog(onChange) {
  const d = await guarded(() => api.get("/api/leave/mine"));
  if (!d) return;
  if (!d.connected) { modal({ title: t("lv_title"), body: h("p", {}, t("lv_not_connected")), actions: [{ label: t("close") }] }); return; }
  const from = dateField({ value: todayIso(), label: t("lv_from") }), to = dateField({ label: t("lv_to") });
  const reason = h("textarea", { rows: 3, maxlength: 300, "aria-label": t("lv_reason"), placeholder: t("lv_reason") });
  const list = h("div", { class: "grid-gap" });
  const draw = (items) => {
    list.replaceChildren(h("h4", {}, t("lv_mine")), items.length ? items.map((r) => h("div", { class: "card" },
      h("div", { class: "row" }, h("b", {}, rangeText(r)), statusTag(r.status, "lv_wait_admin")),
      r.reason ? h("p", { class: "small muted" }, r.reason) : null,
      r.answer ? h("p", { class: "small" }, h("b", {}, t("lv_reply")), " ", r.answer) : null,
      r.status === "pending" ? h("button", { class: "btn small", type: "button", onClick: async () => {
        if (await guarded(() => api.post("/api/leave/cancel", { id: r.id }))) { toast(t("lv_taken")); await reload(); onChange && onChange(); }
      } }, t("lv_take_back")) : null)) : h("p", { class: "muted small" }, t("lv_none_mine")));
  };
  async function reload() { const x = await guarded(() => api.get("/api/leave/mine")); if (x) { draw(x.items); markSeen(x.items); } }
  draw(d.items); markSeen(d.items);
  const m = modal({ title: t("lv_title"), body: h("div", { class: "grid-gap" }, h("p", { class: "muted small" }, t("lv_lead")),
    h("label", { class: "field" }, h("span", { class: "label" }, t("lv_from")), from), h("label", { class: "field" }, h("span", { class: "label" }, t("lv_to")), to),
    h("label", { class: "field" }, h("span", { class: "label" }, t("lv_reason")), reason), list),
    actions: [{ label: t("close") }, { label: t("lv_send"), kind: "primary", close: false, onClick: async () => {
      if (!from.value) { toast(t("lv_pick_day"), "error"); return; }
      const r = await guarded(() => api.post("/api/leave", { from_day: from.value, to_day: to.value || from.value, reason: reason.value }));
      if (!r) return;
      toast(t("lv_sent")); reason.value = ""; to.value = ""; await reload(); onChange && onChange();
    } }] });
  return m;
}
