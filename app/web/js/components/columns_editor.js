import { h, icon, modal } from "../dom.js";
import { t } from "../i18n.js";

// The standard columns (the same eight as DEFAULT_COLUMNS in weekly_service.py and the first rows of followup_columns in schema.sql).
export const STANDARD_COLUMNS = [["attendance", "حضور الأسبوع", "Week attendance"], ["presentation_made", "البريزنتيشن: اتعملت", "Presentation: made"], ["presentation_lms", "البريزنتيشن: اترفعت على الـ LMS", "Presentation: on the LMS"],
  ["lesson_plan_made", "خطة الدرس: اتعملت", "Lesson plan: made"], ["lesson_plan_sent", "خطة الدرس: اتبعتت لمستر شريف", "Lesson plan: sent to Mr Sherif"], ["quiz_made", "الكويز: اتعمل", "Quiz: made"],
  ["quiz_sent", "الكويز: اتبعت لمستر شريف", "Quiz: sent to Mr Sherif"], ["weekly_plan", "خطة الأسبوع الجاي", "Next week's weekly plan"]].map(([key, ar, en]) => ({ key, ar, en }));

// The columns of the week follow-up: a list the person edits (a label in Arabic and in English, order, add, remove).
// `save(columns)` stores them and gives back something true when it worked; `reset()` puts the standard ones back. Used by the administration (for the whole school) and by a teacher who works alone (for himself).
export function editColumns({ title, lead, columns, save, reset }) {
  let rows = columns.map((c) => ({ ...c }));
  const list = h("div", { class: "col-edit" });
  const draw = () => list.replaceChildren(...rows.map((r, i) => h("div", { class: "col-row" },
    h("input", { type: "text", dir: "rtl", lang: "ar", maxlength: 60, value: r.ar, placeholder: t("ce_ar"), "aria-label": t("ce_ar"), onInput: (e) => { r.ar = e.target.value; } }),
    h("input", { type: "text", dir: "ltr", lang: "en", maxlength: 60, value: r.en, placeholder: t("ce_en"), "aria-label": t("ce_en"), onInput: (e) => { r.en = e.target.value; } }),
    h("button", { class: "btn icon ghost", "aria-label": t("ce_up"), disabled: i === 0, onClick: () => { [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]]; draw(); } }, icon("up")),
    h("button", { class: "btn icon ghost", "aria-label": t("ce_down"), disabled: i === rows.length - 1, onClick: () => { [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]]; draw(); } }, icon("down")),
    h("button", { class: "btn icon ghost", "aria-label": t("remove"), onClick: () => { rows.splice(i, 1); draw(); } }, icon("trash")))));
  draw();
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    modal({
      title, wide: true, onClose: () => finish(false),
      body: h("div", {}, lead ? h("p", { class: "muted" }, lead) : null, list,
        h("div", { class: "row", style: { marginTop: ".6rem" } },
          h("button", { class: "btn", onClick: () => { rows.push({ key: "", ar: "", en: "" }); draw(); list.lastElementChild?.querySelector("input")?.focus(); } }, icon("plus"), t("ce_add")),
          reset ? h("button", { class: "btn ghost", onClick: () => { rows = reset().map((c) => ({ ...c })); draw(); } }, t("ce_standard")) : null)),
      actions: [{ label: t("cancel"), onClick: () => finish(false) },
        { label: t("save"), kind: "primary", onClick: async () => {
          const clean = rows.filter((r) => (r.ar || "").trim() || (r.en || "").trim());
          if (!clean.length) return false;
          const ok = await save(clean);        // falsy = it did not save (the reason was already shown): the box stays open
          if (!ok) return false;
          finish(true);
        } }],
    });
  });
}
