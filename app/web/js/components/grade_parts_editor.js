import { h, icon, modal, toast, confirmBox } from "../dom.js";
import { api, guarded, ApiError } from "../api.js";
import { t, getLang } from "../i18n.js";
import { markBox } from "../numerals.js";

// The parts of the weekly mark sheet: the school's own (their marks can change) and extra ones, e.g. a monthly exam. Every part can be taken away.
export const partName = (p) => (p.builtin && getLang() === "ar" && p.label_ar ? p.label_ar : p.label);
export const partLabel = (p) => `${partName(p)} (${p.max})`;

export async function openPartsEditor(onSaved) {
  const cur = await guarded(() => api.get("/api/grades/parts"));
  if (!cur) return;
  if (cur.locked) {      // a teacher with a school: the parts are the administration's, shown only
    modal({ title: t("gp_title"), body: h("div", {}, h("p", { class: "muted small" }, t("gp_locked")), h("ul", {}, cur.parts.map((p) => h("li", {}, partLabel(p))))), actions: [{ label: t("close"), kind: "primary" }] });
    return;
  }
  let rows = cur.parts.map((p) => ({ ...p }));
  const list = h("div", {});
  const draw = () => list.replaceChildren(...rows.map((p, i) => h("div", { class: "row", style: { alignItems: "end", marginBottom: ".5rem" } },
    p.builtin ? h("b", { style: { minWidth: "9rem" } }, partName(p))
      : h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, t("gp_name")),
        h("input", { type: "text", maxlength: 30, value: p.label, placeholder: t("gp_name_ph"), onInput: (e) => { p.label = e.target.value; } })),
    h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, t("gp_max")),
      markBox(h, { value: p.max, style: { width: "6rem" }, onInput: (e) => { p.max = e.target.value; } })),
    h("button", { class: "btn small ghost", disabled: rows.length < 2, onClick: () => { rows.splice(i, 1); draw(); } }, icon("trash"), t("remove")))));
  draw();
  const save = async (confirmDrop) => {
    try { await api.put("/api/grades/parts", { parts: rows, confirm_drop: confirmDrop }); }
    catch (e) {
      if (e instanceof ApiError && e.code === "part_has_marks") {
        const what = (e.details.parts || []).map((x) => t("gp_drop_one", { name: x.label, n: x.marks })).join("\n");
        return (await confirmBox(t("gp_drop_confirm", { what }), { okLabel: t("gp_drop_ok"), danger: true })) ? save(true) : false;
      }
      toast(e instanceof ApiError ? e.friendly : t("err_internal"), "error");
      return false;
    }
    toast(t("saved")); onSaved && onSaved();
    return true;
  };
  const body = h("div", {}, h("p", { class: "muted small" }, t("gp_lead")), list,
    h("div", { style: { display: "flex", gap: ".5rem", flexWrap: "wrap" } },
      h("button", { class: "btn small", onClick: () => { if (rows.length >= 12) return toast(t("gp_too_many"), "error"); rows.push({ key: "", label: "", max: 20, builtin: false }); draw(); } }, icon("plus"), t("gp_add")),
      h("button", { class: "btn small ghost", onClick: () => { rows = (cur.school || []).map((p) => ({ ...p })); draw(); } }, icon("refresh"), t("gp_school"))),
    h("p", { class: "banner warn small", style: { marginTop: ".8rem" } }, icon("warn"), h("span", {}, t("gp_warn"))));
  modal({ title: t("gp_title"), body, actions: [{ label: t("cancel") }, { label: t("save"), kind: "primary", onClick: () => save(false) }] });
}
