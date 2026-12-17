import { h, icon, toast } from "../dom.js";
import { api, guarded } from "../api.js";
import { t, getLang } from "../i18n.js";
import { editColumns, STANDARD_COLUMNS } from "../components/columns_editor.js";

const MARK = { wait: "", done: "✓", no: "✗" };
const label = (c) => (getLang() === "en" ? c.en || c.ar : c.ar || c.en);

// For the administration: what every teacher has done this week, column by column (numbers and ticks only, never the files),
// and the columns themselves: they are set here, once, for every teacher connected to the school.
export async function renderFollowup(root) {
  const c = await api.get("/api/cloud");
  if (!c.signed_in || c.role !== "admin") {
    root.replaceChildren(h("div", { class: "page" }, h("div", { class: "page-head" }, h("h1", {}, t("nav_followup"))), h("div", { class: "panel" }, h("p", {}, t("fu_admin_only")))));
    return;
  }
  const d = await api.get("/api/status/staff");
  const pct = (r) => (r.total ? Math.round((100 * r.done) / r.total) : 0);
  const cls = (p) => (p >= 80 ? "" : p >= 50 ? "warn" : "bad");
  const cols = d.columns || [];
  const editBtn = h("button", { class: "btn", onClick: async () => {
    const ok = await editColumns({ title: t("fu_cols_title"), lead: t("fu_cols_lead"), columns: cols,
      save: (columns) => guarded(() => api.put("/api/followup/columns", { columns })).then((r) => !!r),
      reset: () => STANDARD_COLUMNS });
    if (ok) { toast(t("saved")); renderFollowup(root); }
  } }, icon("edit"), t("fu_cols_edit"));
  // one teacher's week: a row per grade, a column per job, in the administration's order
  const grid = (r) => {
    const items = Array.isArray(r.items) ? r.items : [];
    if (!items.length || !cols.length) return h("p", { class: "muted small" }, t("fu_not_sent"));
    return h("div", { class: "wc-scroll" }, h("table", { class: "wc" },
      h("thead", {}, h("tr", {}, h("th", { class: "wc-corner" }, t("wc_grade")), cols.map((k) => h("th", { class: "wc-g" }, label(k))))),
      h("tbody", {}, items.map((it) => h("tr", {}, h("th", { scope: "row" }, it.name),
        cols.map((k) => { const st = (it.states || {})[k.key] || ""; return h("td", {}, h("span", { class: `wc-cell ${st}`, title: `${label(k)}: ${st ? t(`wc_s_${st}`) : t("fu_not_sent")}` }, MARK[st] || "")); }))))));
  };
  root.replaceChildren(h("div", { class: "page" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_followup")), h("p", {}, t("fu_lead"))), editBtn),
    d.rows.length ? h("div", { class: "paper" }, h("table", { class: "tasks-table" },
      h("thead", {}, h("tr", {}, [t("fu_teacher"), t("fu_week"), t("fu_progress"), t("fu_cover"), t("fu_updated")].map((x) => h("th", {}, x)))),
      h("tbody", {}, d.rows.flatMap((r) => [h("tr", {},
        h("td", {}, h("b", {}, r.teacher_name || "—"), h("div", { class: "small muted" }, r.subject)),
        h("td", { class: "small" }, `${r.week}`),
        h("td", {}, h("div", { class: `bar ${cls(pct(r))}`, title: `${pct(r)}%` }, h("i", { style: { width: `${pct(r)}%` } })), h("span", { class: "small muted" }, `${r.done} / ${r.total}`)),
        h("td", { class: "small" }, `${r.progress_percent}%`),
        h("td", { class: "small muted" }, r.updated_at)),
        h("tr", {}, h("td", { colspan: 5 }, h("details", {}, h("summary", { class: "small" }, t("fu_details")), grid(r))))])))) : h("div", { class: "paper empty" }, h("h3", {}, t("fu_none"))),
    h("p", { class: "muted small" }, t("fu_note"))));
}
