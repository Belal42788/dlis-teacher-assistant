import { dateField } from "../components/date3.js";
import { hubTabs } from "../components/hubtabs.js";
import { h, icon } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { tasksTable } from "../components/tasks_table.js";
import { weeklyPanel } from "./weekly.js";

export async function renderTasks(root) {
  // fetch what the page needs at the same time, not one after the other
  let [data, weekly] = await Promise.all([api.get("/api/tasks"), weeklyPanel()]);
  const list = h("div", {});
  let fresh = "";   // the task just added drops into the list
  const title = h("input", { type: "text", placeholder: t("t_what"), "aria-label": t("t_what"), required: true, onKeydown: (e) => e.key === "Enter" && add() });
  const imp = h("select", { "aria-label": t("t_importance") }, ["high", "medium", "low"].map((k) => h("option", { value: k }, t(`imp_${k}`))));
  imp.value = "medium";
  const deadline = dateField({ label: t("t_deadline") });
  async function add() {
    if (!title.value.trim()) { title.focus(); return; }
    const r = await guarded(() => api.post("/api/tasks", { title: title.value, importance: imp.value, deadline: deadline.value }));
    if (r) { const before = new Set(data.tasks.map((x) => x.id)); data = r; title.value = ""; deadline.value = ""; fresh = (r.tasks.find((x) => !before.has(x.id)) || {}).id || ""; draw(); fresh = ""; }
  }
  function draw() {
    list.replaceChildren(tasksTable(data, { showDone: true, freshId: fresh, getData: () => data, onChange: (r) => { data = r; draw(); } }));
  }

  draw();   // the list is filled before the page is shown, so nothing jumps afterwards
  root.replaceChildren(h("div", { class: "page" }, hubTabs("tasks", "tasks"),
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_tasks")), h("p", {}, t("t_lead")))),
    weekly,
    h("h2", { class: "tasks-h" }, t("hub_tasks")),
    h("div", { class: "panel" }, h("div", { class: "task-add" }, title, imp, deadline, h("button", { class: "btn primary", onClick: add }, icon("plus"), t("t_add")))),
    list));
}
