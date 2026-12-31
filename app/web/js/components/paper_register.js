import { h } from "../dom.js";
import { t, getLang } from "../i18n.js";
import { partName } from "./grade_parts_editor.js";
import { fmtDate } from "../labels.js";

// The paper register of one class for one week, printed and filled by hand during the week, then typed into the weekly marks.
// A list of names; for each part five very small boxes (one for each school day); the quiz has one wider box; the school's logo on top.
const DAYS = 5, WIDE = new Set(["quiz"]), FIRST = ["attendance", "behavior", "classwork", "homework"];      // the school's paper register order; parts the teacher added come after them, the quiz last
const EN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

// the first five working days of the week, as {narrow weekday, day of the month}
export function weekDays(startIso, workingDays) {
  const [y, m, d] = String(startIso || "").split("-").map(Number); if (!y) return [];
  const out = [];
  for (let i = 0; i < 7 && out.length < DAYS; i++) {
    const day = new Date(Date.UTC(y, m - 1, d + i)), iso = day.toISOString().slice(0, 10);
    if ((workingDays || []).includes(EN[day.getUTCDay()])) out.push({ label: fmtDate(iso, { weekday: "narrow" }), num: String(day.getUTCDate()) });
  }
  return out;
}

export function buildRegister({ data, room, settings, term, week }) {
  const ar = getLang() === "ar", days = weekDays(week && week.start, settings.working_days);
  const small = (p) => !WIDE.has(p.key);
  const rank = (p) => (FIRST.includes(p.key) ? FIRST.indexOf(p.key) : WIDE.has(p.key) ? 1000 : 100);
  data = { ...data, parts: [...data.parts].sort((a, b) => rank(a) - rank(b)) };
  const meta = (label, v) => h("div", {}, h("span", {}, label), h("b", {}, v || "—"));
  const head = h("div", { class: "reg-head" }, h("img", { src: "/resources/logo.png", alt: "" }),
    h("div", { class: "reg-title" }, h("b", {}, settings.school_name || ""), h("span", {}, t("rg_title"))),
    h("div", { class: "reg-meta" }, meta(t("d_class"), room), meta(t("rg_subject"), settings.subject), meta(t("rg_teacher"), settings.teacher_name),
      meta(t("d_trimester"), term), meta(t("d_week"), week ? `${week.label || week.number}${week.start ? ` · ${fmtDate(week.start, { day: "numeric", month: "short" })} → ${fmtDate(week.end, { day: "numeric", month: "short" })}` : ""}` : "")));
  const row1 = h("tr", {}, h("th", { rowspan: 2, class: "no" }, "#"), h("th", { rowspan: 2, class: "nm" }, t("rg_name")),
    data.parts.map((p) => (small(p) ? h("th", { colspan: DAYS, class: "pt" }, `${partName(p)} (${p.max})`) : h("th", { rowspan: 2, class: "pt wide" }, `${partName(p)} (${p.max})`))));
  const row2 = h("tr", {}, data.parts.filter(small).map(() => Array.from({ length: DAYS }, (_, i) => h("th", { class: "dy" }, days[i] ? [days[i].label, h("br"), days[i].num] : ""))));
  const body = data.students.map((s, i) => h("tr", {}, h("td", { class: "no" }, String(i + 1)), h("td", { class: "nm", dir: "auto" }, ar ? s.name : (s.en || s.name)),
    data.parts.map((p) => (small(p) ? Array.from({ length: DAYS }, () => h("td", { class: "bx" })) : h("td", { class: "bx wide" })))));
  return h("div", { class: "reg-print" }, h("style", {}, "@page { size: A4 landscape; margin: 10mm; }"), head, h("table", { class: "reg" }, h("thead", {}, row1, row2), h("tbody", {}, body)));
}

let shown = null;
export function printRegister(args) {
  if (shown) shown.remove();
  const el = shown = buildRegister(args);
  document.body.append(el); document.body.classList.add("printing-register");
  const done = () => { el.remove(); document.body.classList.remove("printing-register"); if (shown === el) shown = null; };
  window.addEventListener("afterprint", done, { once: true });
  window.print();
}
