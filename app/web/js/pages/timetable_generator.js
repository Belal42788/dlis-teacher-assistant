import { h, icon, toast, confirmBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { dayName } from "../labels.js";

// A draft of the class timetables made by the program. The administration writes, for each class, the subjects with their teacher and the lessons a week;
// the program places them (nobody twice at the same time, a subject spread over the week) and shows the draft. Nothing is saved until «Apply».
const GAP = { display: "grid", gap: ".7rem" };

export async function renderGenerator(root, back) {
  const info = await guarded(() => api.get("/api/class-timetables/generator"));
  if (!info) return back();
  const rows = new Map();                    // class id -> [{ subject, teacher, lessons } inputs]
  const picked = new Map();                  // class id -> checkbox
  const out = h("div", {});
  let seed = 0, draft = null;

  const teacherList = h("datalist", { id: "gen-teachers" }, info.teachers.map((x) => h("option", { value: x })));
  const subjectList = h("datalist", { id: "gen-subjects" }, info.subjects.map((x) => h("option", { value: x })));

  function rowEl(list, cid, r, tbody) {
    const subject = h("input", { type: "text", list: "gen-subjects", maxlength: 60, value: r.subject, "aria-label": t("gen_subject") });
    const teacher = h("input", { type: "text", list: "gen-teachers", maxlength: 120, value: r.teacher, placeholder: t("ctt_teacher"), "aria-label": t("ctt_teacher") });
    const lessons = h("input", { type: "number", min: 0, max: 30, value: r.lessons, class: "gen-n", "aria-label": t("gen_lessons") });
    const item = { subject, teacher, lessons };
    list.push(item);
    const tr = h("tr", {}, h("td", {}, subject), h("td", {}, teacher), h("td", {}, lessons));
    lessons.addEventListener("input", () => total(cid));
    tbody.append(tr);
    return item;
  }
  const sums = new Map();
  function total(cid) {
    const c = info.classes.find((x) => x.id === cid);
    const n = rows.get(cid).reduce((a, r) => a + (parseInt(r.lessons.value, 10) || 0), 0);
    const el = sums.get(cid);
    el.textContent = t("gen_total", { n, slots: c.slots });
    el.classList.toggle("bad", n > c.slots);
  }

  const blocks = info.classes.map((c) => {
    const list = []; rows.set(c.id, list);
    const tbody = h("tbody", {});
    c.subjects.forEach((r) => rowEl(list, c.id, r, tbody));
    const box = h("input", { type: "checkbox", checked: c.subjects.some((r) => r.lessons > 0), "aria-label": t("gen_include", { cls: c.name }) });
    picked.set(c.id, box);
    const sum = h("span", { class: "small muted" }); sums.set(c.id, sum);
    const add = h("button", { class: "btn small", onClick: () => { rowEl(list, c.id, { subject: "", teacher: "", lessons: 0 }, tbody); } }, icon("plus"), t("gen_add"));
    const d = h("details", { class: "panel" }, h("summary", {}, box, " ", h("b", {}, c.name), " ", sum),
      h("table", { class: "tasks-table" }, h("thead", {}, h("tr", {}, [t("gen_subject"), t("ctt_teacher"), t("gen_lessons")].map((x) => h("th", {}, x)))), tbody), add);
    total(c.id);
    return d;
  });

  async function make() {
    const needs = [];
    for (const c of info.classes) {
      if (!picked.get(c.id).checked) continue;
      for (const r of rows.get(c.id)) {
        const lessons = parseInt(r.lessons.value, 10) || 0, subject = r.subject.value.trim();
        if (subject && lessons > 0) needs.push({ class_id: c.id, subject, teacher: r.teacher.value.trim(), lessons });
      }
    }
    if (!needs.length) return toast(t("gen_nothing"), "error");
    const r = await guarded(() => api.post("/api/class-timetables/generate", { needs, seed }));
    if (!r) return;
    draft = r; show();
  }

  function show() {
    const names = Object.fromEntries(info.classes.map((c) => [c.id, c.name]));
    const grid = (cid, lessons) => {
      const by = {}; for (const l of lessons) (by[l.day] ||= {})[l.period] = l;
      const periods = [...new Set(lessons.map((l) => l.period))].sort((a, b) => a - b);
      return h("div", { class: "tt-wrap" }, h("table", { class: "grid ctt" }, h("thead", {}, h("tr", {}, h("th", { class: "d" }, t("day")), periods.map((p) => h("th", { class: "p" }, t("period_n", { n: p }))))),
        h("tbody", {}, info.days.map((d) => h("tr", {}, h("th", { class: "d", scope: "row" }, dayName(d)),
          periods.map((p) => { const l = (by[d] || {})[p]; return h("td", { class: l ? "on" : "" }, l ? h("div", {}, h("b", {}, l.subject), h("div", { class: "small muted" }, l.teacher)) : "—"); }))))));
    };
    const miss = draft.unplaced.length ? h("div", { class: "banner warn" }, icon("warn"), h("div", {}, h("b", {}, t("gen_unplaced", { n: draft.unplaced.reduce((a, u) => a + u.missing, 0) })),
      h("ul", {}, draft.unplaced.map((u) => h("li", {}, t("gen_unplaced_one", { cls: u.class_name, subject: u.subject, teacher: u.teacher || "—", n: u.missing }))))))
      : h("div", { class: "banner" }, icon("check"), h("div", {}, t("gen_all_placed", { n: draft.placed })));
    out.replaceChildren(h("h2", {}, t("gen_draft")), miss,
      h("div", { style: { ...GAP, margin: ".8rem 0" } }, Object.entries(draft.classes).map(([cid, lessons]) => h("details", { class: "panel" }, h("summary", {}, h("b", {}, names[cid] || cid), " ", h("span", { class: "small muted" }, t("ctt_lessons", { n: lessons.length }))), grid(cid, lessons)))),
      h("div", { class: "row" }, h("button", { class: "btn", onClick: () => { seed += 1; make(); } }, icon("refresh"), t("gen_again")),
        h("button", { class: "btn primary", onClick: apply }, icon("check"), t("gen_apply"))));
  }

  async function apply() {
    const n = Object.keys(draft.classes).length;
    if (!(await confirmBox(t("gen_apply_confirm", { n }), { okLabel: t("gen_apply"), danger: true }))) return;
    const r = await guarded(() => api.post("/api/class-timetables/import", { classes: draft.classes }));
    if (!r) return;
    toast(t("ctt_import_done", { n: r.classes, m: r.lessons }));
    if (r.clash_count) toast(t("gen_clashes", { n: r.clash_count }), "error");
    back();
  }

  root.replaceChildren(h("div", { class: "page full" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("gen_title")), h("p", {}, t("gen_lead"))), h("div", { class: "row" }, h("button", { class: "btn", onClick: back }, t("back")))),
    h("div", { style: GAP }, blocks), teacherList, subjectList,
    h("div", { class: "row", style: { margin: "1rem 0" } }, h("button", { class: "btn primary", onClick: () => { seed = 0; make(); } }, icon("timetable"), t("gen_make"))), out));
}
