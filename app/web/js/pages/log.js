import { hubTabs } from "../components/hubtabs.js";
import { h, icon, confirmBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { emptyState } from "../components/empty.js";
import { roomLabel, fmtDate, addDays, todayIso } from "../labels.js";
import { logDialog, lastLine } from "../components/log_dialog.js";

export async function renderLog(root) {
  const structure = await api.get("/api/structure");
  const q = new URLSearchParams((location.hash.split("?")[1]) || "");
  if (!structure.rooms.length) {
    root.replaceChildren(h("div", { class: "page" }, hubTabs("classes", "log"), h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("d_need_rooms"), " ", h("a", { href: "#/classes" }, t("nav_classes"))))));
    return;
  }
  // open on the class asked for, else the class logged most recently
  const lastAll = Object.values((await api.get("/api/log/last")).last).sort((a, b) => `${b.date}${b.created}`.localeCompare(`${a.date}${a.created}`));
  let room = (structure.rooms.find((r) => r.id === q.get("room")) || structure.rooms.find((r) => r.id === lastAll[0]?.room_id) || structure.rooms[0]).id;
  const sel = h("select", { "aria-label": t("d_class"), onChange: (e) => { room = e.target.value; limit = 200; draw(); } },
    structure.rooms.map((r) => h("option", { value: r.id }, roomLabel(r, structure))));
  sel.value = room;
  const body = h("div", {});

  let limit = 200;                                           // «show older» asks for 200 more
  // one week at a time (the week starts on Sunday), or every lesson; the number of the week is the school calendar's when it has that week
  const ov = await guarded(() => api.get("/api/overview")) || {};
  const sunday = (iso) => { const [y, m, d] = iso.split("-").map(Number); return addDays(iso, -new Date(Date.UTC(y, m - 1, d)).getUTCDay()); };
  const weekNo = new Map();
  for (const tri of ov.trimesters || []) for (const w of tri.weeks || []) weekNo.set(sunday(w.start), w.label || w.number);
  let wk = null;                                             // the Sunday that starts the shown week; null = all lessons
  const weekBar = h("div", { class: "chips", role: "group", "aria-label": t("log_by_week") });
  function drawBar() {
    const label = wk ? `${weekNo.has(wk) ? t("week_n", { n: weekNo.get(wk) }) + " · " : ""}${fmtDate(wk, { day: "numeric", month: "short" })} – ${fmtDate(addDays(wk, 6), { day: "numeric", month: "short" })}` : "";
    const go = (n) => { wk = addDays(wk, 7 * n); limit = 200; draw(); };
    weekBar.replaceChildren(
      h("button", { class: "chip" + (wk ? "" : " on"), "aria-pressed": String(!wk), onClick: () => { wk = null; limit = 200; draw(); } }, t("log_all")),
      h("button", { class: "chip" + (wk ? " on" : ""), "aria-pressed": String(!!wk), onClick: () => { wk = wk || sunday(todayIso()); limit = 200; draw(); } }, t("log_by_week")),
      wk ? [h("button", { class: "chip", onClick: () => go(-1) }, t("log_week_prev")), h("b", { class: "small", style: { alignSelf: "center" } }, label), h("button", { class: "chip", onClick: () => go(1) }, t("log_week_next")),
        wk === sunday(todayIso()) ? null : h("button", { class: "chip", onClick: () => { wk = sunday(todayIso()); draw(); } }, t("log_this_week"))] : null);
  }
  async function draw() {
    drawBar();
    const span = wk ? `&from=${wk}&to=${addDays(wk, 6)}` : "";
    const { entries, total } = await guarded(() => api.get(`/api/log?room=${room}&limit=${limit}${span}`)) || { entries: [], total: 0 };
    body.replaceChildren(
      entries.length ? lastLine(entries[0]) : null,
      !entries.length && wk ? h("p", { class: "muted" }, t("log_week_none")) : null,
      !entries.length && !wk ? null : h("div", { class: "row", style: { margin: ".6rem 0" } },
        h("button", { class: "btn small", onClick: () => logDialog({ room_id: room, date: new Date().toISOString().slice(0, 10), period: "", last: entries[0] || null, onSaved: draw }) }, icon("plus"), t("log_add"))),
      entries.length ? h("div", { class: "paper" }, h("table", { class: "tasks-table" },
        h("thead", {}, h("tr", {}, h("th", {}, t("log_date")), h("th", {}, t("log_topic")), h("th", {}, t("log_reached")), h("th", {}, t("log_note")), h("th", { class: "c-act" }, ""))),
        h("tbody", {}, entries.map((e) => h("tr", {},
          h("td", { style: { whiteSpace: "nowrap" } }, fmtDate(e.date, { day: "numeric", month: "short" })),
          h("td", {}, h("b", {}, e.topic || "—"), e.next_note ? h("div", { class: "small muted" }, `📌 ${e.next_note}`) : null),
          h("td", { dir: "ltr", style: { whiteSpace: "nowrap" } }, e.slide ? `${e.slide}${e.total ? " / " + e.total : ""}` : "—"),
          h("td", { class: "small" }, e.note || ""),
          h("td", { class: "c-act" },
            h("button", { class: "btn small ghost", onClick: () => logDialog({ room_id: room, date: e.date, period: e.period, entry: e, onSaved: draw }) }, t("edit")),
            h("button", { class: "btn icon ghost", "aria-label": t("remove"), onClick: async () => { if (await confirmBox(t("log_delete_confirm"), { okLabel: t("remove") })) { await guarded(() => api.post(`/api/log/${e.id}/delete`, {})); draw(); } } }, icon("trash")))))))) :
        wk ? null : emptyState({ icon: "list", title: t("log_none"), text: t("es_log_text"), action: { label: t("log_add"), icon: "plus", onClick: () => logDialog({ room_id: room, date: new Date().toISOString().slice(0, 10), period: "", last: null, onSaved: draw }) } }),
      total > entries.length ? h("div", { class: "row", style: { margin: ".6rem 0", alignItems: "center", gap: ".6rem" } }, h("span", { class: "muted small" }, t("log_shown", { n: entries.length, total })),
        h("button", { class: "btn small", onClick: () => { limit += 200; draw(); } }, t("log_older"))) : null);
  }
  root.replaceChildren(h("div", { class: "page" }, hubTabs("classes", "log"),
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_log")), h("p", {}, t("log_lead")))),
    h("div", { class: "panel" }, h("label", {}, h("span", { class: "label" }, t("d_class")), sel)), weekBar, body));
  await draw();
}
