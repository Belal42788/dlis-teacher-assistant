import { h } from "../dom.js";
import { t } from "../i18n.js";

/** A small row of buttons where one (or none) is on: { el, value }. options = [[value, i18nKey], ...]; tapping the one that is on turns it off when allowOff. */
export function choiceRow(label, options, initial, { allowOff = false } = {}) {
  let val = initial ?? "";
  const row = h("div", { class: "row", role: "group", "aria-label": label });
  const draw = () => row.replaceChildren(...options.map(([v, k]) => h("button", {
    type: "button", class: `chip${val === v ? " on" : ""}`, "aria-pressed": String(val === v),
    onClick: () => { val = allowOff && val === v ? "" : v; draw(); },
  }, t(k))));
  draw();
  return { el: row, get value() { return val; } };
}
