"use strict";
// The class timetable the administration wrote: one day at a time (the phone way), or the whole week in one table.
import { h, clear, icon, t, state } from "./core.js";
import { kid, classTimetable, lessonChanges } from "./data.js";

export const WEEK = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const pad = (n) => String(n).padStart(2, "0");
export const mins = (hhmm) => { const m = /^(\d{1,2}):(\d{2})/.exec(hhmm || ""); return m ? +m[1] * 60 + +m[2] : null; };
// 13:40 -> 1:40 PM (or م/ص in Arabic); an empty time stays empty
export function time12(hhmm) {
  const m = mins(hhmm); if (m === null) return "";
  const hr = Math.floor(m / 60), h12 = hr % 12 || 12, pm = hr >= 12;
  return `${h12}:${pad(m % 60)} ${state.lang === "ar" ? (pm ? "م" : "ص") : (pm ? "PM" : "AM")}`;
}
// start and end on two lines, each one left-to-right, so an Arabic sentence never turns "8:15 – 8:55" around
const spanLines = (r) => (r && r.start_time && r.end_time ? [h("small", { dir: "ltr" }, time12(r.start_time)), h("small", { dir: "ltr" }, time12(r.end_time))] : []);
export const dayWord = (d) => (t("days") || {})[d] || d;

export async function viewTimetable(box) {
  const k = kid(), rows = await classTimetable(k);
  const changes = await lessonChanges(k).catch(() => []);                     // never stops the timetable from showing
  if (!rows.length) return clear(box, h("div", { class: "empty" }, icon("timetable"), h("b", {}, t("ttNone")), h("span", {}, t("ttNoneHint"))));
  const days = WEEK.filter((d) => rows.some((r) => r.day === d));
  const periods = [...new Set([...rows.map((r) => r.period), ...changes.map((c) => c.period)])].sort((a, b) => (parseFloat(a) || 0) - (parseFloat(b) || 0) || String(a).localeCompare(String(b)));
  const at = (d, p) => rows.find((r) => r.day === d && r.period === p);
  const timeOf = (p) => spanLines(rows.find((r) => r.period === p && r.start_time));
  const todayName = WEEK[new Date().getDay()];
  // the date of a weekday of THIS week (the week starts on Sunday), to match the teachers' changes of that day
  const isoOf = (d) => { const x = new Date(); x.setDate(x.getDate() + WEEK.indexOf(d) - x.getDay()); return `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`; };
  // one cell of the table with what the teachers changed: base = the normal lesson, shown = a lesson that now sits here, off = cancelled, to = where the cancelled one went
  const cellOf = (d, p) => {
    const day = isoOf(d), ch = changes.filter((c) => c.day === day);
    const shown = ch.find((c) => c.period === p && c.kind !== "cancelled"), base = at(d, p);
    return { base, shown, off: !shown && base && ch.some((c) => c.period === p && c.kind === "cancelled"), to: (ch.find((c) => c.kind === "moved" && c.from_period === p) || {}).period };
  };
  const tag = (c) => (c.shown ? (c.shown.kind === "moved" ? `${t("ttMovedFrom")} ${c.shown.from_period}` : t("ttCover")) : c.off ? `${t("ttCancelled")}${c.to ? ` · ${t("ttMovedTo")} ${c.to}` : ""}` : "");
  const what = (c) => (c.shown ? c.shown.subject || (c.base && c.base.subject) || t("ttCover") : c.base ? c.base.subject : "");
  let sel = days.includes(todayName) ? todayName : days[0];

  const nowMin = () => { const n = new Date(); return n.getHours() * 60 + n.getMinutes(); };
  const isNow = (r) => { if (!r) return false; const a = mins(r.start_time), b = mins(r.end_time); return a !== null && b !== null && nowMin() >= a && nowMin() < b; };

  const dayList = (d) => h("div", { class: "card tt-day" }, periods.map((p) => {
    const c = cellOf(d, p), r = c.base, any = r || c.shown, live = d === todayName && isNow(r) && !c.off;
    return h("div", { class: "tt-row" + (any ? "" : " free") + (live ? " now" : "") + (c.off ? " off" : "") + (c.shown ? " changed" : "") },
      h("span", { class: "tt-no" }, p),
      h("div", { class: "tt-body" }, h("b", {}, any ? what(c) : t("ttFree")), c.shown ? (c.shown.teacher_name ? h("small", {}, c.shown.teacher_name) : null) : r && r.teacher ? h("small", {}, r.teacher) : null,
        tag(c) ? h("span", { class: "chip " + (c.off ? "red" : "amber") }, tag(c)) : null),
      h("span", { class: "tt-time" }, live ? h("span", { class: "chip green" }, t("ttNow")) : null, timeOf(p)));
  }));

  const weekTable = () => h("div", { class: "card tbl" }, h("table", { class: "tt-week" },
    h("thead", {}, h("tr", {}, h("th", {}, t("ttPeriod")), days.map((d) => h("th", { class: d === todayName ? "today" : "" }, dayWord(d))))),
    h("tbody", {}, periods.map((p) => h("tr", {}, h("td", {}, h("b", {}, p), timeOf(p)),
      days.map((d) => { const c = cellOf(d, p), r = c.base, any = r || c.shown;
        return h("td", { class: (d === todayName ? "today " : "") + (any ? "" : "free ") + (c.off ? "off" : "") }, any ? [h("b", {}, what(c)), c.shown ? (c.shown.teacher_name ? h("small", {}, c.shown.teacher_name) : null) : r.teacher ? h("small", {}, r.teacher) : null, tag(c) ? h("small", { class: "tt-tag" }, tag(c)) : null] : "·"); }))))));

  const draw = () => clear(box,
    h("div", { class: "chips" }, days.map((d) => h("button", { "aria-pressed": String(sel === d), onclick: () => { sel = d; draw(); } }, dayWord(d), d === todayName ? ` · ${t("today")}` : "")),
      h("button", { "aria-pressed": String(sel === "all"), onclick: () => { sel = "all"; draw(); } }, t("ttAll"))),
    sel === "all" ? weekTable() : dayList(sel));
  draw();
}
