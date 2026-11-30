import { h, icon, toast, confirmBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { state } from "../state.js";
import { timetableEditor } from "../components/timetable_editor.js";
import { openBellEditor } from "../components/bell_editor.js";

export async function renderTimetable(root) {
  const [tt, structure, settings] = await Promise.all([api.get("/api/timetable"), api.get("/api/structure"), api.get("/api/settings")]);
  state.structure = structure;
  let dirty = false;
  const saveBtn = h("button", { class: "btn primary", disabled: true, onClick: save }, t("save"));
  const status = h("span", { class: "saved" });
  const ed = timetableEditor({ timetable: tt, structure, workingDays: settings.working_days,
    onChange: () => { dirty = true; saveBtn.disabled = false; status.textContent = ""; } });

  async function save() {
    const r = await guarded(() => api.put("/api/timetable", ed.value()));
    if (r) { dirty = false; saveBtn.disabled = true; status.textContent = "✓ " + t("saved"); toast(t("saved")); }
  }
  state.isDirty = () => dirty;
  // lessons that would no longer show if the day had only n lessons (they stay saved and come back if the number goes up again)
  const usedCells = (n) => Object.values(tt.grid || {}).reduce((sum, row) => sum + Object.entries(row).filter(([p, r]) => r && +p > n).length, 0);
  const shape = () => openBellEditor({ usedCells, beforeSave: async () => { if (dirty) await save(); }, onSaved: () => { dirty = false; renderTimetable(root); } });

  // The administration writes the classes' timetables (with the teachers' names); this takes the lessons that carry this teacher's name.
  async function fromSchool() {
    const f = await guarded(() => api.get("/api/timetable/from-school"));
    if (!f) return;
    if (!f.lessons) return toast(t("tt_school_none", { name: f.name || "—" }), "error");
    if (!(await confirmBox(t("tt_school_confirm", { n: f.lessons, name: f.matched[0] || f.name }), { okLabel: t("tt_school_go"), danger: true }))) return;
    const r = await guarded(() => api.post("/api/timetable/from-school", {}));
    if (!r) return;
    dirty = false; toast(t("tt_school_done", { n: r.lessons }));
    renderTimetable(root);
  }
  root.replaceChildren(h("div", { class: "page full" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_timetable")), h("p", {}, t("timetable_page_lead"))),
      h("div", { class: "row" }, status, h("button", { class: "btn", onClick: fromSchool }, icon("download"), t("tt_school")), h("button", { class: "btn", onClick: shape }, icon("clock"), t("tt_shape")), saveBtn)),
    h("div", { class: "panel" }, ed.el)));
}
