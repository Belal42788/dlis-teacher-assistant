"use strict";
// A teacher (or an administrator who teaches) who signs in to the school site or the Android app: his own week (the lessons the class timetables give to his name, and the cover the
// administration gave him) and his classes (js/teacher_classes.js). Making content (AI, quizzes, exams, files) stays in the teacher program on the computer.
import { h, clear, icon, t } from "./core.js";
import { api } from "./core.js";
import { WEEK, time12, dayWord } from "./timetable.js";
import { classLabel } from "./data.js";
import { classesView } from "./teacher_classes.js";
import { talkView, talkBack } from "./teacher_talk.js";
import { newsView } from "./teacher_news.js";
import { ladder } from "./teacher_day.js";
import { leaveBox } from "./teacher_leave.js";

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const num = (p) => parseFloat(p) || 0;
const byPeriod = (a, b) => num(a.period) - num(b.period) || String(a.period).localeCompare(String(b.period));

// the answer of the server's my_week(): { name, lessons: [{day, period, class_id, subject, start, end}], cover: [{day, period, class_id, subject, absent}] }
export async function loadWeek() {
  try { const r = await api("POST", "/rest/v1/rpc/my_week", {}); return r && typeof r === "object" ? { name: r.name || "", lessons: r.lessons || [], cover: r.cover || [] } : { name: "", lessons: [], cover: [] }; }
  catch (e) { if (e.status === 404) return { name: "", lessons: [], cover: [], old: true }; throw e; }          // a school server that has not been updated yet
}

// Where the teacher is on his screen: the tab (week | classes), and the class he opened (with its section)
export const T = { tab: "week", cls: null, sec: "files", repaint: () => {} };      // tab: week | classes | talk | news
export function teacherBack() {                           // the phone's back button: one step back, false when there is nowhere to go (the app may close)
  if (T.tab === "talk" && talkBack()) return true;
  if (T.cls) { T.cls = null; T.repaint(); return true; }
  if (T.tab !== "week") { T.tab = "week"; T.repaint(); return true; }
  return false;
}
export function teacherBody(box, data) {
  if (T.tab === "classes") return classesView(box, data);
  if (T.tab === "talk") return talkView(box, data);
  if (T.tab === "news") return newsView(box, data);
  return weekView(box, data);
}

let tick = null;                                           // the minute hand: the ladder is drawn again each minute while he looks at it
let lv = null;
function weekView(box, data) {
  if (tick) clearInterval(tick);
  const now = new Date(), todayName = WEEK[now.getDay()], today = iso(now);
  const dateOf = (d) => { const x = new Date(now.getFullYear(), now.getMonth(), now.getDate() - now.getDay() + WEEK.indexOf(d)); return x; };      // the day of this week (it starts on Sunday)
  const times = {};                                       // a cover lesson has no clock of its own: it takes the time of that period
  data.lessons.forEach((l) => { if (l.start && !times[l.period]) times[l.period] = { start: l.start, end: l.end }; });
  const coverOn = (d) => data.cover.filter((c) => c.day === iso(dateOf(d))).map((c) => ({ ...c, ...(times[c.period] || {}), cover: true }));
  const days = WEEK.filter((d) => data.lessons.some((l) => l.day === d) || coverOn(d).length);
  let sel = days.includes(T.day) ? T.day : days.includes(todayName) ? todayName : days[0] || "";      // the day he chose stays chosen when the minute hand redraws

  const coverCard = () => {
    if (!data.cover.length) return null;
    const rows = [...data.cover].sort((a, b) => a.day.localeCompare(b.day) || byPeriod(a, b));
    return h("div", { class: "card" }, h("h2", {}, icon("timetable"), t("tCover")),
      h("div", { class: "tt-day" }, rows.map((c) => h("div", { class: "tt-row changed" }, h("span", { class: "tt-no" }, c.period),
        h("div", { class: "tt-body" }, h("b", {}, c.subject || "—"), h("small", {}, classLabel(c.class_id)),
          h("span", { class: "chip amber" }, `${c.day === today ? t("today") : dayWord(WEEK[new Date(c.day + "T12:00:00").getDay()])} · ${c.day}${c.absent ? ` · ${t("tFor")} ${c.absent}` : ""}`))))));
  };
  lv = lv || leaveBox();      // made once: the minute redraw must not close a form he is writing in
  const draw = () => clear(box,
    h("div", { class: "card" }, h("h2", {}, icon("user"), data.name || t("teacher")), h("p", { class: "muted small" }, t("tLead"))),
    lv,
    days.length ? [h("div", { class: "days" }, days.map((d) => h("button", { class: d === todayName ? "today" : "", "aria-pressed": String(sel === d), onclick: () => { sel = T.day = d; draw(); } }, h("span", {}, dayWord(d)), h("b", {}, String(dateOf(d).getDate())), h("small", {}, d === todayName ? t("today") : "\u00a0")))),
      ladder([...data.lessons.filter((l) => l.day === sel), ...coverOn(sel)], sel === todayName ? now.getHours() * 60 + now.getMinutes() : null), coverCard()]      // the cover list under the ladder: the ladder is what he opens the screen for
      : [h("div", { class: "empty" }, icon("timetable"), h("b", {}, t("tNone")), h("span", {}, data.old ? t("tOld") : t("tNoneHint"))), coverCard()]);
  draw();
  tick = setInterval(() => { if (!box.isConnected) { clearInterval(tick); tick = null; } else if (!document.hidden && T.tab === "week") weekView(box, data); }, 60000);
}
