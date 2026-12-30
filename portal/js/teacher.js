"use strict";
// A teacher (or an administrator who teaches) who signs in to the school site or the Android app sees his own week: the lessons the class timetables give to his name, and the cover
// the administration gave him. Read only: marks, files and the rest stay in the teacher program on the computer for now.
import { h, clear, icon, t } from "./core.js";
import { api } from "./core.js";
import { WEEK, time12, dayWord } from "./timetable.js";

// g4-a -> «Grade 4 A», kg1-b -> «KG1 B»; anything else is shown as written
export function classLabel(id) {
  const m = /^(kg|g)(\d{1,2})-(.+)$/i.exec(String(id || ""));
  if (!m) return String(id || "");
  return (m[1].toLowerCase() === "kg" ? `KG${m[2]}` : `${t("classGrade")} ${m[2]}`) + " " + m[3].toUpperCase();
}
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const num = (p) => parseFloat(p) || 0;
const byPeriod = (a, b) => num(a.period) - num(b.period) || String(a.period).localeCompare(String(b.period));

// the answer of the server's my_week(): { name, lessons: [{day, period, class_id, subject, start, end}], cover: [{day, period, class_id, subject, absent}] }
export async function loadWeek() {
  try { const r = await api("POST", "/rest/v1/rpc/my_week", {}); return r && typeof r === "object" ? { name: r.name || "", lessons: r.lessons || [], cover: r.cover || [] } : { name: "", lessons: [], cover: [] }; }
  catch (e) { if (e.status === 404) return { name: "", lessons: [], cover: [], old: true }; throw e; }          // a school server that has not been updated yet
}

export function teacherView(box, data) {
  const todayName = WEEK[new Date().getDay()], today = iso(new Date());
  const days = WEEK.filter((d) => data.lessons.some((l) => l.day === d));
  let sel = days.includes(todayName) ? todayName : days[0] || "";
  const slot = (l, extra) => h("div", { class: "tt-row" + (extra ? " changed" : "") }, h("span", { class: "tt-no" }, l.period),
    h("div", { class: "tt-body" }, h("b", {}, l.subject || "—"), h("small", {}, classLabel(l.class_id)), extra || null),
    h("span", { class: "tt-time" }, l.start && l.end ? [h("small", { dir: "ltr" }, time12(l.start)), h("small", { dir: "ltr" }, time12(l.end))] : null));

  const coverCard = () => {
    if (!data.cover.length) return null;
    const rows = [...data.cover].sort((a, b) => a.day.localeCompare(b.day) || byPeriod(a, b));
    return h("div", { class: "card" }, h("h2", {}, icon("timetable"), t("tCover")),
      h("div", { class: "tt-day" }, rows.map((c) => slot({ ...c }, h("span", { class: "chip amber" }, `${c.day === today ? t("today") : dayWord(WEEK[new Date(c.day + "T12:00:00").getDay()])} · ${c.day}${c.absent ? ` · ${t("tFor")} ${c.absent}` : ""}`)))));
  };
  const dayCard = (d) => h("div", { class: "card tt-day" }, data.lessons.filter((l) => l.day === d).sort(byPeriod).map((l) => slot(l)));
  const weekCard = () => {
    const periods = [...new Set(data.lessons.map((l) => l.period))].sort((a, b) => num(a) - num(b));
    return h("div", { class: "card tbl" }, h("table", { class: "tt-week" },
      h("thead", {}, h("tr", {}, h("th", {}, t("ttPeriod")), days.map((d) => h("th", { class: d === todayName ? "today" : "" }, dayWord(d))))),
      h("tbody", {}, periods.map((p) => h("tr", {}, h("td", {}, h("b", {}, p)), days.map((d) => {
        const ls = data.lessons.filter((l) => l.day === d && l.period === p);
        return h("td", { class: (d === todayName ? "today " : "") + (ls.length ? "" : "free") }, ls.map((l) => [h("b", {}, l.subject), h("small", {}, classLabel(l.class_id))]));
      }))))));
  };

  const draw = () => clear(box,
    h("div", { class: "card" }, h("h2", {}, icon("user"), data.name || t("teacher")), h("p", { class: "muted small" }, t("tLead"))),
    coverCard(),
    days.length ? [h("div", { class: "chips" }, days.map((d) => h("button", { "aria-pressed": String(sel === d), onclick: () => { sel = d; draw(); } }, dayWord(d), d === todayName ? ` · ${t("today")}` : "")),
      h("button", { "aria-pressed": String(sel === "all"), onclick: () => { sel = "all"; draw(); } }, t("ttAll"))), sel === "all" ? weekCard() : dayCard(sel)]
      : h("div", { class: "empty" }, icon("timetable"), h("b", {}, t("tNone")), h("span", {}, data.old ? t("tOld") : t("tNoneHint"))));
  draw();
}

