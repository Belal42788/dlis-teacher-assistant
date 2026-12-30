import { h, icon, toast, confirmBox, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { state } from "../state.js";
import { dayName, fmt12 } from "../labels.js";
import { renderGenerator } from "./timetable_generator.js";

// The administration writes the timetable of every class here: choose the class, write the subject (and the teacher if wanted) in each period, save.
// Parents and students then see it in the school's family site. Only an administration account can open this page.
export async function renderClassTimetables(root) {
  let ov;
  try { ov = await api.get("/api/class-timetables"); }
  catch (e) {
    const msg = e.code === "cloud_admin_only" ? t("ctt_admin_only") : e.code === "cloud_signed_out" ? t("an_not_connected") : e.code === "cloud_offline" ? t("an_offline") : e.friendly || t("err_internal");
    root.replaceChildren(h("div", { class: "page" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_classtt")))), h("div", { class: "banner warn" }, icon("warn"), h("div", {}, msg)),
      h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))));
    return;
  }
  let cur = "", dirty = false, version = "";
  const cells = new Map();          // "Day|period" -> { subject: input, teacher: input }
  const status = h("span", { class: "saved" });
  const saveBtn = h("button", { class: "btn primary", disabled: true, onClick: save }, t("save"));
  const pick = h("select", { "aria-label": t("ctt_class"), onChange: () => choose(pick.value) },
    h("option", { value: "" }, t("ctt_choose")), ov.classes.map((c) => h("option", { value: c.id, "data-n": c.id }, label(c))));
  const copyFrom = h("select", { "aria-label": t("ctt_copy_from") });
  const area = h("div", {});
  state.isDirty = () => dirty;

  function label(c) { return c.lessons ? `${c.name} · ${t("ctt_lessons", { n: c.lessons })}` : `${c.name} · ${t("ctt_empty")}`; }
  const mark = () => { dirty = true; saveBtn.disabled = false; status.textContent = ""; };

  function fill(grid) {
    for (const [key, pair] of cells) {
      const [day, period] = key.split("|");
      const c = (grid[day] || {})[period] || { subject: "", teacher: "" };
      pair.subject.value = c.subject || ""; pair.teacher.value = c.teacher || "";
      pair.subject.closest("td").classList.toggle("on", !!pair.subject.value);
    }
  }

  const subjectList = h("datalist", { id: "ctt-subjects" }, ov.subjects.map((s) => h("option", { value: s })));
  const teacherList = h("datalist", { id: "ctt-teachers" }, ov.teachers.map((s) => h("option", { value: s })));

  function cell(day, p) {
    const subject = h("input", { type: "text", list: "ctt-subjects", maxlength: 60, class: "ctt-sub", placeholder: "—", "aria-label": `${dayName(day)} - ${t("period_n", { n: p.name })}` });
    const teacher = h("input", { type: "text", list: "ctt-teachers", maxlength: 60, class: "ctt-tch", placeholder: t("ctt_teacher"), "aria-label": `${dayName(day)} - ${t("period_n", { n: p.name })} - ${t("ctt_teacher")}` });
    const td = h("td", { class: "ctt-cell" }, subject, teacher);
    subject.addEventListener("input", () => { td.classList.toggle("on", !!subject.value.trim()); mark(); });
    teacher.addEventListener("input", mark);
    cells.set(`${day}|${p.name}`, { subject, teacher });
    return td;
  }

  function drawGrid(brk) {
    cells.clear();
    const gap = brk && brk.after && brk.start ? brk : null;       // the class's break: a band between the lessons it falls between (KG after 2, primary after 3, middle and high after 4)
    const bandHead = () => h("th", { class: "brk", scope: "col" }, h("div", { class: "pn" }, t("ctt_break")), h("div", { class: "times" }, h("span", { class: "dir-ltr" }, fmt12(gap.start)), h("span", { class: "dir-ltr" }, fmt12(gap.end))));
    const withBand = (items, band) => ov.periods.flatMap((p, i) => (gap && p.name === gap.after ? [items[i], band()] : [items[i]]));
    const head = withBand(ov.periods.map((p) => h("th", { class: "p", scope: "col", "data-p": p.name }, h("div", { class: "pn" }, t("period_n", { n: p.name })),
      h("div", { class: "times" }, h("span", { class: "dir-ltr" }, fmt12(p.start)), h("span", { class: "dir-ltr" }, fmt12(p.end))))), bandHead);
    const table = h("table", { class: "grid ctt" }, h("thead", {}, h("tr", {}, h("th", { class: "d" }, t("day")), head)),
      h("tbody", {}, ov.days.map((d) => h("tr", {}, h("th", { class: "d", scope: "row" }, dayName(d)), withBand(ov.periods.map((p) => cell(d, p)), () => h("td", { class: "brk", "aria-hidden": "true" }))))));
    area.replaceChildren(h("p", { class: "muted small", style: { margin: "0 0 .6rem" } }, icon("clock"), " ", t("ctt_note")), h("div", { class: "tt-wrap ctt-scroll" }, table), subjectList, teacherList);
  }

  async function choose(id) {
    if (dirty && !(await confirmBox(t("ctt_discard"), { okLabel: t("ctt_discard_ok") }))) { pick.value = cur; return; }
    cur = id; dirty = false; saveBtn.disabled = true; status.textContent = "";
    if (!id) { area.replaceChildren(h("p", { class: "muted" }, t("ctt_pick_first"))); copyBox.hidden = true; return; }
    cells.clear(); copyBox.hidden = true;
    area.replaceChildren(h("p", { class: "muted" }, t("ctt_loading")));
    const d = await guarded(() => api.get(`/api/class-timetables/${id}`));
    if (cur !== id) return;
    if (!d) {      // no empty grid to type into: saving it would wipe the timetable that is stored on the server
      area.replaceChildren(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("ctt_load_failed"))), h("button", { class: "btn", onClick: () => choose(id) }, t("retry")));
      return;
    }
    drawGrid(d.break); fill(d.grid); version = d.version || "";
    // a class that has its own clock times (KG, elementary, middle/high break at different times) shows them in the headings
    for (const th of area.querySelectorAll("th[data-p]")) {
      const own = (d.times || {})[th.dataset.p]; if (!own) continue;
      const [a, b] = th.querySelectorAll(".times span"); a.textContent = fmt12(own.start); b.textContent = fmt12(own.end);
    }
    copyBox.hidden = false;
    copyFrom.replaceChildren(h("option", { value: "" }, t("ctt_copy_pick")), ov.classes.filter((c) => c.id !== id && c.lessons).map((c) => h("option", { value: c.id }, label(c))));
  }

  async function copy() {
    const from = copyFrom.value;
    if (!from) return toast(t("ctt_copy_pick"), "error");
    const had = [...cells.values()].some((p) => p.subject.value.trim());
    if (had && !(await confirmBox(t("ctt_copy_replace"), { okLabel: t("ctt_copy_go") }))) return;
    const d = await guarded(() => api.get(`/api/class-timetables/${from}`));
    if (!d) return;
    fill(d.grid); mark(); toast(t("ctt_copied"));
  }

  async function save() {
    if (!cur) return;
    const grid = {};
    for (const [key, p] of cells) {
      const [day, period] = key.split("|");
      const subject = p.subject.value.trim();
      if (subject) (grid[day] ||= {})[period] = { subject, teacher: p.teacher.value.trim() };
    }
    let r;
    try { r = await api.put(`/api/class-timetables/${cur}`, { grid, base: version }); }
    catch (e) {
      if (e.code !== "changed_meanwhile") return guarded(() => { throw e; });
      // somebody else saved this class after it was opened here: nothing was written; the choice is to look at their version or to keep typing
      if (await confirmBox(t("ctt_changed"), { okLabel: t("ctt_changed_go"), danger: false })) { dirty = false; choose(cur); }
      return;
    }
    version = r.version || version;
    dirty = false; saveBtn.disabled = true; status.textContent = "✓ " + t("saved"); toast(t("saved"));
    const c = ov.classes.find((x) => x.id === cur);
    if (c) { c.lessons = r.saved; [...pick.options].find((o) => o.value === cur).textContent = label(c); }
    if (r.clashes && r.clashes.length) {
      const names = r.clashes.slice(0, 4).map((x) => t("ttc_clash_one", { teacher: x.teacher, day: dayName(x.day), period: x.period, cls: x.class_name })).join(" — ");
      toast(t("ttc_clash", { n: r.clashes.length, list: names }), "error");
    }
  }

  // The administration can load the timetables of many classes at once from a file the school was given (see «Import» in the guide).
  const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, onChange: () => importFile(file.files[0]) });
  async function importFile(f) {
    file.value = "";
    if (!f) return;
    let data; try { data = JSON.parse(await f.text()); } catch { return toast(t("ctt_import_bad"), "error"); }
    const n = Object.keys(data.classes || {}).length;
    if (!n) return toast(t("ctt_import_bad"), "error");
    if (!(await confirmBox(t("ctt_import_confirm", { n }), { okLabel: t("ctt_import_go"), danger: true }))) return;
    const r = await guarded(() => api.post("/api/class-timetables/import", data));
    if (!r) return;
    toast(t("ctt_import_done", { n: r.classes, m: r.lessons }));
    if ((r.clashes || []).length || (r.no_teacher || []).length || (r.adjusted || []).length) importReport(r);
    renderClassTimetables(root);
  }
  // what the file did wrong without being invalid: a teacher in two classes at the same time, and lessons that have no teacher (the same clash the single-class editor warns about)
  function importReport(r) {
    const list = (items) => h("ul", {}, items.map((x) => h("li", {}, x)));
    const body = [h("p", {}, t("ctt_import_done", { n: r.classes, m: r.lessons }))];
    if ((r.clashes || []).length) body.push(h("h4", {}, t("ctt_import_clashes", { n: r.clash_count })), list(r.clashes.map((x) => t("ctt_import_clash_one", { teacher: x.teacher, day: dayName(x.day), p1: x.period, c1: x.class_name, p2: x.other_period, c2: x.other_name }))), h("p", { class: "muted small" }, t("ctt_import_clash_note")));
    if ((r.no_teacher || []).length) body.push(h("h4", {}, t("ctt_import_noteacher", { n: r.no_teacher_count })), list(r.no_teacher.map((x) => t("ctt_import_noteacher_one", { cls: x.class_name, day: dayName(x.day), period: x.period, subject: x.subject }))));
    if ((r.adjusted || []).length) body.push(h("h4", {}, t("ctt_import_adjusted", { n: r.adjusted_count })), list(r.adjusted.map((x) => t("ctt_import_adjusted_one", { cls: x.class_name, day: dayName(x.day), period: x.period, given: x.given, own: x.own }))), h("p", { class: "muted small" }, t("ctt_import_adjusted_note")));
    modal({ title: t("ctt_import_report"), body: h("div", {}, body), actions: [{ label: t("close"), kind: "primary" }] });
  }
  const copyBox = h("div", { class: "row", hidden: true }, copyFrom, h("button", { class: "btn", onClick: copy }, icon("copy"), t("ctt_copy_go")));
  // lessons saved before the times followed the stage still carry another stage's clock: the page only says so (reading never rewrites), the button does it
  const staleBar = h("div", { class: "banner warn", hidden: !ov.stale_times }, icon("warn"), h("div", { class: "grow" }, t("ctt_stale", { n: ov.stale_times || 0 })),
    h("button", { class: "btn", onClick: async () => { const r = await guarded(() => api.post("/api/class-timetables/fix-times", {})); if (r) { toast(t("ctt_stale_done", { n: r.fixed })); renderClassTimetables(root); } } }, t("ctt_stale_go")));
  root.replaceChildren(h("div", { class: "page full" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_classtt")), h("p", {}, t("ctt_lead"))), h("div", { class: "row" }, status, h("button", { class: "btn", onClick: async () => { if (!dirty || await confirmBox(t("ctt_discard"), { okLabel: t("ctt_discard_ok") })) { dirty = false; renderGenerator(root, () => renderClassTimetables(root)); } } }, icon("timetable"), t("gen_open")), h("button", { class: "btn", onClick: () => file.click() }, icon("upload"), t("ctt_import")), file, saveBtn)),
    staleBar,
    h("div", { class: "panel" }, h("div", { class: "row ctt-bar" }, h("label", { class: "field" }, h("span", { class: "label" }, t("ctt_class")), pick), copyBox), area)));
  area.replaceChildren(h("p", { class: "muted" }, ov.classes.length ? t("ctt_pick_first") : t("ctt_no_classes")));
}
