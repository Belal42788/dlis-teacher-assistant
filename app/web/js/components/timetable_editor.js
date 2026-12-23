import { h, icon, confirmBox } from "../dom.js";
import { t } from "../i18n.js";
import { dayName, shortRoomLabel, fmt12, stageTone } from "../labels.js";

// Weekly timetable: one row per school day (Sunday first), one column per period.
// Period times are fixed by the school. Between period 4 and 5 there is a "break duty" column,
// and at the end of the day a "late duty" column: tick the days you have them.
export function timetableEditor({ timetable, structure, workingDays, onChange }) {
  const periods = timetable.periods || [];
  const bell = timetable.bell || {};
  const grid = JSON.parse(JSON.stringify(timetable.grid || {}));
  const duties = JSON.parse(JSON.stringify(timetable.duties || {}));
  const overrides = timetable.overrides || {};
  const changed = () => onChange && onChange();
  const rooms = structure.rooms;
  const breakAfter = String(bell.break?.after ?? "4");

  const options = () => [h("option", { value: "" }, "—"), ...rooms.map((r) => h("option", { value: r.id }, shortRoomLabel(r, structure)))];

  const cols = [];
  for (const p of periods) {
    if (bell.breakfast && p.name === bell.breakfast.before) cols.push({ kind: "breakfast", span: bell.breakfast });
    cols.push({ kind: "period", p });
    if (p.name === breakAfter && bell.break) cols.push({ kind: "break", span: bell.break });
    if (bell.prayer && p.name === bell.prayer.after) cols.push({ kind: "prayer", span: bell.prayer });
  }
  if (bell.late) cols.push({ kind: "late", span: bell.late });

  const timeText = (a, b) => h("div", { class: "times" }, h("span", { class: "dir-ltr" }, fmt12(a)), h("span", { class: "dir-ltr" }, fmt12(b)));

  const isDuty = (c) => c.kind === "break" || c.kind === "late";
  const head = cols.map((c) => c.kind === "period"
    ? h("th", { class: "p", scope: "col" }, h("div", { class: "pn" }, t("period_n", { n: c.p.name })), timeText(c.p.start, c.p.end))
    : h("th", { class: `p ${isDuty(c) ? "duty-h" : "info-h"} ${c.kind}`, scope: "col" },
      h("div", { class: "pn" }, t(isDuty(c) ? `duty_${c.kind}` : `slot_${c.kind}`)), timeText(c.span.start, c.span.end)));

  // KG and primary have their break earlier, so the same lesson number is at another time for them: a lesson of such a class shows its own time INSIDE the lesson's box (a small band at the bottom, with a clock), never outside it.
  const ownTime = (roomId, p) => {
    const room = rooms.find((x) => x.id === roomId), grade = room && (structure.grades || []).find((g) => g.id === room.grade_id);
    const own = ((timetable.stages || {})[grade && grade.stage_id] || {}).periods?.find((x) => x.name === p.name);
    return own && (own.start !== p.start || own.end !== p.end) ? own : null;
  };
  function cell(day, c) {
    if (c.kind === "period") {
      const sel = h("select", {
        "aria-label": `${dayName(day)} - ${t("period_n", { n: c.p.name })}`,
        onChange: (e) => { (grid[day] ||= {})[c.p.name] = e.target.value; sel.classList.toggle("filled", !!e.target.value); tint(); changed(); },
      }, options());
      const own = h("div", { class: "own-time", title: t("tt_own_time") }, icon("clock"), h("span", { class: "ot-a dir-ltr" }), h("span", { class: "ot-b dir-ltr" }));
      const box = h("div", { class: "lbox" }, sel, own);
      const tint = () => {
        const r = rooms.find((x) => x.id === sel.value); box.style.setProperty("--tone", r ? stageTone(r.grade_id) : "");
        const o = ownTime(sel.value, c.p);
        own.querySelector(".ot-a").textContent = o ? fmt12(o.start) : ""; own.querySelector(".ot-b").textContent = o ? fmt12(o.end) : ""; own.hidden = !o;
        box.classList.toggle("has-own", !!o); box.classList.toggle("filled", !!sel.value);
        sel.title = o ? t("tt_own_time") : "";
      };
      sel.value = (grid[day] || {})[c.p.name] || ""; tint();
      sel.classList.toggle("filled", !!sel.value);
      return h("td", {}, box);
    }
    if (!isDuty(c)) return h("td", { class: "info-cell" });
    const on = (duties[day] || []).includes(c.kind);
    const btn = h("button", { class: `duty-btn${on ? " on" : ""}`, type: "button", "aria-pressed": String(on),
      "aria-label": `${dayName(day)} - ${t(`duty_${c.kind}`)}`,
      onClick: () => {
        const cur = new Set(duties[day] || []);
        cur.has(c.kind) ? cur.delete(c.kind) : cur.add(c.kind);
        duties[day] = [...cur];
        const now = cur.has(c.kind);
        btn.classList.toggle("on", now); btn.setAttribute("aria-pressed", String(now)); btn.replaceChildren(now ? icon("check") : "");
        changed();
      } }, on ? icon("check") : "");
    return h("td", { class: "duty-cell" }, btn);
  }

  const todayName = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][new Date().getDay()];
  // A repeating pattern is typed once: this day's lessons are copied to every other working day (the other days are replaced, so it asks first).
  async function copyDay(d) {
    if (!(await confirmBox(t("tt_copy_ask", { day: dayName(d) }), { okLabel: t("tt_copy"), danger: false }))) return;
    for (const other of workingDays) if (other !== d) grid[other] = { ...(grid[d] || {}) };
    const body = table.querySelector("tbody");
    workingDays.forEach((day, r) => { body.rows[r].querySelectorAll("select").forEach((sel, i) => { const c = cols.filter((x) => x.kind === "period")[i]; sel.value = (grid[day] || {})[c.p.name] || ""; sel.dispatchEvent(new Event("change")); }); });
    changed();
  }
  const dayHead = (d) => h("th", { class: `d${d === todayName ? " now" : ""}`, scope: "row" }, dayName(d), d === todayName ? h("span", { class: "tt-now" }, t("tt_now")) : null,
    workingDays.length > 1 ? h("button", { class: "tt-copy", type: "button", title: t("tt_copy"), "aria-label": `${dayName(d)}: ${t("tt_copy")}`, onClick: () => copyDay(d) }, icon("copy")) : null);

  const table = h("table", { class: "grid" },
    h("thead", {}, h("tr", {}, h("th", { class: "d" }, t("day")), head)),
    h("tbody", {}, workingDays.map((d) => h("tr", {}, dayHead(d), cols.map((c) => cell(d, c))))));

  const el = h("div", {},
    rooms.length ? null : h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("add_classes_first"))),
    h("p", { class: "muted small", style: { margin: "0 0 .6rem" } }, icon("clock"), " ", t("fixed_times_note")),
    h("div", { class: "tt-wrap" }, table));

  return { el, value: () => ({ grid, overrides, duties }) };
}
