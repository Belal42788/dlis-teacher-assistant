"use strict";
// The class timetable the administration wrote: one day at a time (the phone way), or the whole week in one table.
import { h, clear, icon, t, state } from "./core.js";
import { kid, classTimetable } from "./data.js";

const WEEK = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const pad = (n) => String(n).padStart(2, "0");
const mins = (hhmm) => { const m = /^(\d{1,2}):(\d{2})/.exec(hhmm || ""); return m ? +m[1] * 60 + +m[2] : null; };
// 13:40 -> 1:40 PM (or م/ص in Arabic); an empty time stays empty
function time12(hhmm) {
  const m = mins(hhmm); if (m === null) return "";
  const hr = Math.floor(m / 60), h12 = hr % 12 || 12, pm = hr >= 12;
  return `${h12}:${pad(m % 60)} ${state.lang === "ar" ? (pm ? "م" : "ص") : (pm ? "PM" : "AM")}`;
}
// start and end on two lines, each one left-to-right, so an Arabic sentence never turns "8:15 – 8:55" around
const spanLines = (r) => (r && r.start_time && r.end_time ? [h("small", { dir: "ltr" }, time12(r.start_time)), h("small", { dir: "ltr" }, time12(r.end_time))] : []);
const dayWord = (d) => (t("days") || {})[d] || d;

export async function viewTimetable(box) {
  const k = kid(), rows = await classTimetable(k);
  if (!rows.length) return clear(box, h("div", { class: "empty" }, icon("timetable"), h("b", {}, t("ttNone")), h("span", {}, t("ttNoneHint"))));
  const days = WEEK.filter((d) => rows.some((r) => r.day === d));
  const periods = [...new Set(rows.map((r) => r.period))].sort((a, b) => (parseFloat(a) || 0) - (parseFloat(b) || 0) || String(a).localeCompare(String(b)));
  const at = (d, p) => rows.find((r) => r.day === d && r.period === p);
  const timeOf = (p) => spanLines(rows.find((r) => r.period === p && r.start_time));
  const todayName = WEEK[new Date().getDay()];
  let sel = days.includes(todayName) ? todayName : days[0];

  const nowMin = () => { const n = new Date(); return n.getHours() * 60 + n.getMinutes(); };
  const isNow = (r) => { if (!r) return false; const a = mins(r.start_time), b = mins(r.end_time); return a !== null && b !== null && nowMin() >= a && nowMin() < b; };

  const dayList = (d) => h("div", { class: "card tt-day" }, periods.map((p) => {
    const r = at(d, p), live = d === todayName && isNow(r);
    return h("div", { class: "tt-row" + (r ? "" : " free") + (live ? " now" : "") },
      h("span", { class: "tt-no" }, p),
      h("div", { class: "tt-body" }, h("b", {}, r ? r.subject : t("ttFree")), r && r.teacher ? h("small", {}, r.teacher) : null),
      h("span", { class: "tt-time" }, live ? h("span", { class: "chip green" }, t("ttNow")) : null, timeOf(p)));
  }));

  const weekTable = () => h("div", { class: "card tbl" }, h("table", { class: "tt-week" },
    h("thead", {}, h("tr", {}, h("th", {}, t("ttPeriod")), days.map((d) => h("th", { class: d === todayName ? "today" : "" }, dayWord(d))))),
    h("tbody", {}, periods.map((p) => h("tr", {}, h("td", {}, h("b", {}, p), timeOf(p)),
      days.map((d) => { const r = at(d, p); return h("td", { class: (d === todayName ? "today " : "") + (r ? "" : "free") }, r ? [h("b", {}, r.subject), r.teacher ? h("small", {}, r.teacher) : null] : "·"); }))))));

  const draw = () => clear(box,
    h("div", { class: "chips" }, days.map((d) => h("button", { "aria-pressed": String(sel === d), onclick: () => { sel = d; draw(); } }, dayWord(d), d === todayName ? ` · ${t("today")}` : "")),
      h("button", { "aria-pressed": String(sel === "all"), onclick: () => { sel = "all"; draw(); } }, t("ttAll"))),
    sel === "all" ? weekTable() : dayList(sel));
  draw();
}
