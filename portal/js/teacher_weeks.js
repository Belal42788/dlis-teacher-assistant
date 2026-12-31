"use strict";
// The week a teacher is on (marks and the week plan share it): buttons for the weeks before and after, the term and the number the people read.
import { h, clear, t } from "./core.js";

let pick = null;
export const picked = (cal) => { if (!pick || !cal.list.some((w) => w.ti === pick.ti && w.n === pick.n)) pick = cal.now || cal.list[0]; return pick; };
export function weekBar(cal, onMove) {
  const bar = h("div", { class: "row wkbar" }), idx = () => cal.list.findIndex((w) => w.ti === pick.ti && w.n === pick.n);
  const paint = () => clear(bar, h("button", { class: "btn small", onclick: () => go(-1), disabled: idx() === 0 }, t("tMarksPrev")), h("b", { class: "grow", style: "text-align:center" }, `${t("term")} ${pick.ti + 1} · ${t("wk")} ${pick.no}`),
    h("button", { class: "btn small", onclick: () => go(1), disabled: idx() === cal.list.length - 1 }, t("tMarksNext")));
  const go = (d) => { const i = idx() + d; if (i >= 0 && i < cal.list.length) { pick = cal.list[i]; paint(); onMove(); } };
  picked(cal); paint(); return bar;
}
