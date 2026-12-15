import { h, icon, toast, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { roomLabel } from "../labels.js";

// A teacher who works with a school does not type classes or student lists: they come from the school (the classes his lessons are in, the school's lists for them).
// Steps: look (nothing is written) → show what would change, class by class → apply. Resolves true when something was taken.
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

function confirmList(f, structure) {
  const label = (c) => { const r = structure?.rooms?.find((x) => x.id === c.id); return r ? roomLabel(r, structure) : c.id; };
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    const line = (c) => h("li", {}, h("b", {}, label(c)), " · ",
      c.empty ? h("span", { class: "muted" }, t("sc_empty")) : t("sc_line", { n: c.server, add: c.add, remove: c.remove }),
      c.new_class ? h("span", { class: "muted small" }, " · ", t("sc_new")) : null);
    modal({
      title: t("sc_title"), wide: true, onClose: () => finish(false),
      body: h("div", {}, h("p", {}, t("sc_confirm", { n: f.lessons, name: f.matched[0] || f.name, c: f.classes.length })), h("ul", { class: "sc-list" }, f.classes.map(line)),
        h("p", { class: "muted small" }, t("sc_note_keep"))),
      actions: [{ label: t("cancel"), onClick: () => finish(false) }, { label: t("sc_go"), kind: "primary", onClick: () => finish(true) }],
    });
  });
}

export async function pullFromSchool(structure) {
  let pick = "";
  let f = await guarded(() => api.post("/api/structure/from-school", {}));
  if (!f) return false;
  if (!f.lessons) {
    if (!(f.candidates || []).length) { toast(t("tt_school_none", { name: f.name || "—" }), "error"); return false; }
    pick = await pickName(f.candidates, f.name);
    if (!pick) return false;
    f = await guarded(() => api.post("/api/structure/from-school", { pick }));
    if (!f) return false;
    if (!f.lessons) { toast(t("tt_school_none", { name: pick }), "error"); return false; }
  }
  if (!(await confirmList(f, structure))) return false;
  const r = await guarded(() => api.post("/api/structure/from-school", { apply: true, pick }));
  if (!r || !r.applied) return false;
  toast(t("sc_done", { n: r.classes.length }));
  return true;
}

export const pullButton = (onDone, structure) => h("button", { class: "btn primary", onClick: async () => { if (await pullFromSchool(structure)) onDone(); } }, icon("download"), t("sc_btn"));
