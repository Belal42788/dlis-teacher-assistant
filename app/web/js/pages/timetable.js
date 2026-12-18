import { h, icon, toast, confirmBox, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { state } from "../state.js";
import { dayName } from "../labels.js";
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
  // The sheet may spell the name differently («Belal» / «Bilal»): when nothing matches, the teacher picks their name from the list.
  function pickName(list, typed) {
    return new Promise((resolve) => {
      const sel = h("select", { class: "input" }, list.map((n) => h("option", { value: n }, n)));
      let done = false;
      const finish = (v) => { if (!done) { done = true; resolve(v); } };
      modal({
        title: t("tt_school_pick_title"), onClose: () => finish(""),
        body: h("div", {}, h("p", {}, t("tt_school_none", { name: typed || "—" })), h("p", { class: "muted" }, t("tt_school_pick_lead")), h("label", { class: "field" }, h("span", { class: "label" }, t("tt_school_pick_label")), sel)),
        actions: [{ label: t("cancel"), onClick: () => finish("") }, { label: t("tt_school_pick_go"), kind: "primary", onClick: () => finish(sel.value) }],
      });
    });
  }
  async function fromSchool() {
    let f = await guarded(() => api.get("/api/timetable/from-school"));
    if (!f) return;
    let pick = "";
    if (!f.lessons) {
      if (!(f.candidates || []).length) return toast(t("tt_school_none", { name: f.name || "—" }), "error");
      pick = await pickName(f.candidates, f.name);
      if (!pick) return;
      f = await guarded(() => api.post("/api/timetable/from-school-preview", { name: pick }));
      if (!f) return;
      if (!f.lessons) return toast(t("tt_school_none", { name: pick }), "error");
    }
    if (!(await confirmBox(t("tt_school_confirm", { n: f.lessons, name: f.matched[0] || f.name }), { okLabel: t("tt_school_go"), danger: true }))) return;
    const r = await guarded(() => api.post("/api/timetable/from-school", { name: pick }));
    if (!r) return;
    dirty = false; toast(t("tt_school_done", { n: r.lessons }));
    if ((r.collisions || []).length) {
      const list = r.collisions.slice(0, 6).map((x) => t("tt_school_collision_one", { day: dayName(x.day), period: x.period, a: x.class_name, b: x.other_name })).join(" — ");
      modal({ title: t("tt_school_collision_title"), body: h("p", {}, t("tt_school_collision", { n: r.collisions.length, list })), actions: [{ label: t("close"), kind: "primary" }] });
    }
    renderTimetable(root);
  }
  // connected to a school: the administration sets the timetable and the bell times; this person only looks (and takes their lessons from the school)
  const managed = !!((await api.get("/api/cloud").catch(() => ({}))) || {}).managed;
  root.replaceChildren(h("div", { class: "page full" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_timetable")), h("p", {}, t("timetable_page_lead"))),
      h("div", { class: "row" }, status, h("button", { class: "btn", onClick: fromSchool }, icon("download"), t("tt_school")), managed ? null : h("button", { class: "btn", onClick: shape }, icon("clock"), t("tt_shape")), managed ? null : saveBtn)),
    managed ? h("div", { class: "banner info" }, icon("info"), h("div", {}, h("b", {}, t("sm_note")), " · ", t("sm_note_lead"))) : null,
    h("div", { class: "panel" }, managed ? h("fieldset", { disabled: true, style: "border:0;padding:0;margin:0;min-width:0" }, ed.el) : ed.el)));
}
