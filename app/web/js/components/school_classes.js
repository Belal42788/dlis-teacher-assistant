import { h, icon, toast, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { roomLabel } from "../labels.js";

// A teacher who works with a school does not type classes or student lists: they come from the school (the classes his lessons are in, the school's lists for them).
// Steps: look (nothing is written) → show what would change, class by class → apply. Resolves true when something was taken.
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
      body: h("div", {}, h("p", {}, f.linked ? t("sc_confirm_linked", { c: f.classes.length }) : t("sc_confirm", { n: f.lessons, name: f.matched[0] || f.name, c: f.classes.length })), h("ul", { class: "sc-list" }, f.classes.map(line)),
        h("p", { class: "muted small" }, t("sc_note_keep"))),
      actions: [{ label: t("cancel"), onClick: () => finish(false) }, { label: t("sc_go"), kind: "primary", onClick: () => finish(true) }],
    });
  });
}

export async function pullFromSchool(structure) {
  const f = await guarded(() => api.post("/api/structure/from-school", {}));
  if (!f) return false;
  if (f.mismatch) {          // the school server finds a teacher by his account name, written like the class timetable writes it: a near spelling gets no students, so say what to fix
    modal({ title: t("sc_mismatch_title"), body: h("div", {}, h("p", {}, t("sc_mismatch", { name: f.name || "—" })),
      (f.near || []).length ? h("p", {}, t("sc_mismatch_near"), " ", h("b", {}, f.near.join(" · "))) : null, h("p", { class: "muted" }, t("sc_mismatch_fix"))),
      actions: [{ label: t("close"), kind: "primary" }] });
    return false;
  }
  if (!f.lessons && !f.linked) { toast(t("sc_no_lessons", { name: f.name || "—" }), "error"); return false; }
  if (!(await confirmList(f, structure))) return false;
  const r = await guarded(() => api.post("/api/structure/from-school", { apply: true }));
  if (!r || !r.applied) return false;
  toast(t("sc_done", { n: r.classes.length }));
  return true;
}

export const pullButton = (onDone, structure) => h("button", { class: "btn primary", onClick: async () => { if (await pullFromSchool(structure)) onDone(); } }, icon("download"), t("sc_btn"));
