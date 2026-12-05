import { h, icon, modal, toast } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";

// The parts of the weekly mark sheet: the school's five (their marks can change) and extra ones, e.g. a monthly exam.
export const partName = (p) => (p.builtin ? t(`gs_pname_${p.key}`) : p.label);
export const partLabel = (p) => `${partName(p)} (${p.max})`;

export async function openPartsEditor(onSaved) {
  const cur = await guarded(() => api.get("/api/grades/parts"));
  if (!cur) return;
  const rows = cur.parts.map((p) => ({ ...p }));
  const list = h("div", {});
  const draw = () => list.replaceChildren(...rows.map((p, i) => h("div", { class: "row", style: { alignItems: "end", marginBottom: ".5rem" } },
    p.builtin ? h("b", { style: { minWidth: "9rem" } }, partName(p))
      : h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, t("gp_name")),
        h("input", { type: "text", maxlength: 30, value: p.label, placeholder: t("gp_name_ph"), onInput: (e) => { p.label = e.target.value; } })),
    h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, t("gp_max")),
      h("input", { type: "number", min: 0.5, max: 100, step: 0.5, dir: "ltr", value: p.max, style: { width: "6rem" }, onInput: (e) => { p.max = e.target.value; } })),
    p.builtin ? null : h("button", { class: "btn small ghost", onClick: () => { rows.splice(i, 1); draw(); } }, icon("trash"), t("remove")))));
  draw();
  const body = h("div", {}, h("p", { class: "muted small" }, t("gp_lead")), list,
    h("button", { class: "btn small", onClick: () => { if (rows.filter((p) => !p.builtin).length >= 6) return toast(t("gp_too_many"), "error"); rows.push({ key: "", label: "", max: 20, builtin: false }); draw(); } }, icon("plus"), t("gp_add")),
    h("p", { class: "banner warn small", style: { marginTop: ".8rem" } }, icon("warn"), h("span", {}, t("gp_warn"))));
  modal({ title: t("gp_title"), body, actions: [{ label: t("cancel") }, { label: t("save"), kind: "primary", onClick: async () => {
    const r = await guarded(() => api.put("/api/grades/parts", { parts: rows }));
    if (!r) return false;
    toast(t("saved")); onSaved && onSaved();
  } }] });
}
