"use strict";
// The teacher's day on the phone: the ladder of lessons of the teacher program's «Today» page, drawn for a narrow screen. A time on a line down the side, a white card for each
// lesson (the class big, the subject and the period under it), the lesson running now filled with the logo's blue and the minutes left, the ones that are over faded.
import { h, t } from "./core.js";
import { mins, time12 } from "./timetable.js";
import { classLabel } from "./data.js";

const num = (p) => parseFloat(p) || 0;
const tf = (k, o) => Object.entries(o).reduce((s, [a, b]) => s.replace(`{${a}}`, b), t(k));
// a colour for each school stage, from the logo (the same as the teacher program)
export function stageTone(classId) {
  const id = String(classId || "");
  if (id.startsWith("kg")) return "#8fb83f";
  const n = parseInt(id.replace(/\D/g, ""), 10);
  if (!n) return "#2f82a8";
  return n <= 3 ? "#4aa3cf" : n <= 6 ? "#2f82a8" : n <= 9 ? "#2d6b86" : "#2a2a72";
}
const clock = (hhmm) => { const s = time12(hhmm), i = s.lastIndexOf(" "); return i < 0 ? [s, ""] : [s.slice(0, i), s.slice(i + 1)]; };     // "1:40 PM" -> ["1:40", "PM"]

// rows: [{period, class_id, subject, start, end, absent?, cover?}], nowMin: minutes since midnight when this is today, else null
export function ladder(rows, nowMin) {
  const list = [...rows].sort((a, b) => num(a.period) - num(b.period));
  const state = (l) => {
    const s = mins(l.start), e = mins(l.end);
    if (nowMin === null || s === null) return "";
    return e !== null && nowMin >= e ? "over" : nowMin >= s ? "now" : "next";
  };
  const reached = list.map((l) => ["over", "now"].includes(state(l)));
  return h("div", { class: "lad" }, list.map((l, i) => {
    const st = state(l), [hm, ap] = clock(l.start), left = st === "now" && mins(l.end) !== null ? mins(l.end) - nowMin : null;
    return h("div", { class: "lad-slot" + (st ? " " + st : "") + (reached[i] ? " reached" : "") + (i && reached[i] ? " up" : "") + (i < list.length - 1 && reached[i + 1] ? " down" : "") + (i === 0 ? " first" : "") + (i === list.length - 1 ? " last" : "") },
      h("div", { class: "lad-rail" }, h("span", { class: "lad-time", dir: "ltr" }, h("b", {}, hm || "—"), ap ? h("small", {}, ap) : null)),
      h("div", { class: "lad-card", style: `--tone:${stageTone(l.class_id)}` },
        h("b", { class: "lad-class" }, classLabel(l.class_id)),
        h("div", { class: "lad-info" }, h("span", { class: "lad-subject" }, l.subject || "—"), h("span", { class: "lad-period" }, `${t("ttPeriod")} ${l.period}`),
          l.end ? h("span", { class: "lad-end", dir: "ltr" }, `→ ${time12(l.end)}`) : null),
        l.cover ? h("span", { class: "chip amber" }, l.absent ? `${t("tCover")} · ${t("tFor")} ${l.absent}` : t("tCover")) : null,
        left !== null ? h("span", { class: "lad-left" }, tf("tMinLeft", { n: String(left) })) : null));
  }));
}
