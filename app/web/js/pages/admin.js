import { h, icon, toast, confirmBox, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { segTabs } from "../components/seg.js";
import { state } from "../state.js";
import { gradeName, subjectLabel } from "../labels.js";
import { sentence, changes, when as auditWhen, targetName, TARGETS } from "../components/audit_words.js";

// The administration panel (administration and IT only): people and their roles, the classes, the subjects, the grade settings, and the log of who changed what.
// Everything is kept on the school server; the server checks every change again (IT can never make or remove an administrator, nobody can edit the log).
const ROLES = ["admin", "it", "teacher", "parent", "student"];
const roleName = (r) => t(`ap_role_${r}`);
const when = (at) => String(at || "").slice(0, 16).replace("T", " ");

export async function renderAdmin(root) {
  const c = await api.get("/api/cloud");
  const head = h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_admin")), h("p", {}, t("ap_lead"))));
  if (!c.signed_in || c.role !== "admin") {
    root.replaceChildren(h("div", { class: "page" }, head, h("div", { class: "banner warn" }, icon("warn"), h("div", {}, c.signed_in ? t("fu_admin_only") : t("an_not_connected"))),
      h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))));
    return;
  }
  const people = h("div", { class: "paper" }), classes = h("div", { class: "paper" }), subjects = h("div", { class: "paper" }), log = h("div", { class: "paper" }), gsets = h("div", { class: "paper" });
  root.replaceChildren(h("div", { class: "page full" }, head, ...segTabs("admin", [["people", t("ap_people"), people], ["classes", t("ap_classes"), classes], ["subjects", t("ap_subjects"), subjects], ["grades", t("ap_grades"), gsets], ["log", t("ap_log"), log]])));

  const fail = (box, e) => box.replaceChildren(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, e.friendly || t("err_internal"))));
  const field = (value, attrs = {}) => h("input", { type: "text", value: value || "", ...attrs });
  const bar = (...kids) => h("div", { class: "row", style: "display:flex;gap:.6rem;align-items:center;margin-bottom:.6rem" }, kids);      // a few controls side by side, not stretched over the page
  const saved = (n) => toast(n ? t("ap_saved") : t("ap_nothing"));
  // two people on the same row: the server refuses the second save («changed_meanwhile»); the list is shown again so the other person's values are in front of this one
  const saveRow = (fn, reload) => guarded(async () => { try { await fn(); } catch (e) { if (e.code === "changed_meanwhile") { reload(); } throw e; } });

  // ---------------------------------------------------------- people
  let term = "";
  const search = field("", { placeholder: t("ap_search"), "aria-label": t("ap_search"), style: "max-width:22rem", onKeydown: (e) => { if (e.key === "Enter") { term = search.value; loadPeople(); } } });
  async function loadPeople() {
    try {
      const d = await api.get(`/api/admin/people${term.trim() ? `?q=${encodeURIComponent(term.trim())}` : ""}`);
      const rows = d.people.map((p) => personRow(p, d.departments || []));
      people.replaceChildren(
        bar(search, h("button", { class: "btn", onClick: () => { term = search.value; loadPeople(); } }, t("ap_find"))),
        h("p", { class: "muted small" }, d.searched ? t("ap_found", { n: d.people.length }) : t("ap_staff_note")),
        d.people.length ? h("table", { class: "tasks-table" }, h("thead", {}, h("tr", {}, [t("ap_name"), t("ap_email"), t("ap_main_role"), t("ap_also"), t("ap_head_of"), ""].map((x) => h("th", {}, x)))), h("tbody", {}, rows)) : h("p", { class: "muted" }, t("ap_none")));
    } catch (e) { fail(people, e); }
  }
  function personRow(p, departments) {
    const name = field(p.name, { "aria-label": t("ap_name") });
    const me = p.id === c.uid;                                                  // nobody takes their own administration away; the server keeps at least one administrator too
    const main = h("select", { "aria-label": t("ap_main_role"), disabled: me && p.role === "admin" ? true : null }, ROLES.filter((r) => !(c.it && r === "admin" && p.role !== "admin")).map((r) => h("option", { value: r, selected: r === p.role ? true : null }, roleName(r))));
    const boxes = ROLES.map((r) => ({ r, box: h("input", { type: "checkbox", checked: p.roles.includes(r) && r !== p.role ? true : null, "aria-label": roleName(r) }) }));
    const also = h("div", { class: "row small" }, boxes.filter((x) => !(c.it && x.r === "admin")).map((x) => h("label", {}, x.box, " ", roleName(x.r))));
    const sync = () => boxes.forEach((x) => { x.box.disabled = x.r === main.value; if (x.r === main.value) x.box.checked = false; });
    main.addEventListener("change", sync); sync();
    const staff = ["admin", "it", "teacher"].includes(p.role);                    // a family member is never a head of department
    const heads = staff ? h("select", { "aria-label": t("ap_head_of") }, h("option", { value: "" }, t("ap_head_none")),
      [...new Set([...departments, ...(p.head_of ? [p.head_of] : [])])].map((x) => h("option", { value: x, selected: x === p.head_of ? true : null }, x))) : null;
    const save = h("button", { class: "btn", onClick: () => guarded(async () => {
      const r = await api.post("/api/admin/people", { id: p.id, name: name.value, role: main.value, roles: boxes.filter((x) => x.box.checked).map((x) => x.r), ...(heads ? { head_of: heads.value } : {}) });
      saved(r.changed.length); loadPeople();
    }) }, t("save"));
    const off = h("button", { class: p.disabled ? "btn" : "btn danger", disabled: me ? true : null, onClick: () => guarded(async () => {
      if (!p.disabled && !await confirmBox(t("ap_disable_confirm", { name: p.name || p.email }), { okLabel: t("ap_disable") })) return;
      await api.post("/api/admin/people/disable", { id: p.id, disabled: !p.disabled }); toast(t(p.disabled ? "ap_enabled" : "ap_disabled_done")); loadPeople();
    }) }, t(p.disabled ? "ap_enable" : "ap_disable"));
    const mine = c.it && (p.role === "admin" || p.roles.includes("admin"));      // IT never changes an administrator (the school server refuses it too)
    if (mine) { name.disabled = true; main.disabled = true; if (heads) heads.disabled = true; boxes.forEach((x) => { x.box.disabled = true; }); save.disabled = true; off.disabled = true; }
    const reset = h("button", { class: "btn", disabled: me || mine ? true : null, onClick: () => guarded(async () => {
      if (!await confirmBox(t("ap_reset_confirm", { name: p.name || p.email }), { okLabel: t("ap_reset"), danger: false })) return;
      const r = await api.post("/api/admin/people/reset-password", { id: p.id });
      document.dispatchEvent(new CustomEvent("ap-refresh-log"));
      modal({ title: t("ap_reset_done_title"), body: h("div", {}, h("p", {}, t("ap_reset_done", { name: p.name || p.email })),
        h("p", { class: "dir-ltr", style: "font-size:1.6rem;font-weight:800;letter-spacing:.08em;text-align:center;user-select:all" }, r.password), h("p", { class: "muted small" }, t("ap_reset_note"))),
        actions: [{ label: t("close"), kind: "primary" }] });
    }) }, t("ap_reset"));
    return h("tr", { class: p.disabled ? "muted" : "" }, h("td", {}, name, p.disabled ? h("div", { class: "small" }, h("b", {}, t("ap_is_disabled"))) : null), h("td", { class: "small", dir: "ltr" }, p.email), h("td", {}, main), h("td", {}, also), h("td", {}, heads || "—"), h("td", {}, h("div", { class: "row" }, save, reset, off)));
  }

  // ---------------------------------------------------------- classes
  const GRADES = ["kg1", "kg2", ...Array.from({ length: 12 }, (_, n) => "g" + (n + 1))];
  function classRow(k) {
    const ar = field(k.name, { "aria-label": t("ap_name_ar") }), en = field(k.name_en, { dir: "ltr", "aria-label": t("ap_name_en") }), arch = h("input", { type: "checkbox", checked: k.archived ? true : null, "aria-label": t("ap_archived") });
    const dirty = () => ar.value !== (k.name || "") || en.value !== (k.name_en || "") || arch.checked !== !!k.archived;
    const mark = () => tr.classList.toggle("dirty", dirty());
    [ar, en, arch].forEach((x) => x.addEventListener("input", mark));
    const save = async () => {                                                  // only this row is saved and only this row is touched: what is typed in the other rows stays
      const r = await api.post("/api/admin/classes", { id: k.id, name: ar.value, name_en: en.value, archived: arch.checked, was: { name: k.name, name_en: k.name_en, archived: !!k.archived } });
      k.name = ar.value.trim(); k.name_en = en.value.trim(); k.archived = arch.checked;
      mark(); tr.classList.toggle("muted", k.archived); return r.changed.length;
    };
    const twice = k.twice ? h("div", { class: "ap-twice", title: t("ap_twice_tip") }, icon("warn"), " ", t("ap_twice", { n: k.twice })) : null;
    const tr = h("tr", { class: k.archived ? "muted" : "" }, h("td", { dir: "ltr" }, h("b", {}, k.id)), h("td", {}, ar), h("td", {}, en), h("td", {}, h("b", {}, String(k.students)), twice), h("td", {}, arch),
      h("td", {}, h("button", { class: "btn", onClick: () => saveRow(async () => { saved(await save()); }, loadClasses) }, t("save"))));
    return { tr, dirty, save };
  }
  async function loadClasses() {
    try {
      const d = await api.get("/api/admin/classes");
      const rows = d.classes.map(classRow);
      const grade = h("select", { "aria-label": t("ap_grade") }, GRADES.map((g) => h("option", { value: g }, g.toUpperCase()))), letter = h("select", { "aria-label": t("ap_letter") }, "ABCDEFGH".split("").map((x) => h("option", { value: x.toLowerCase() }, x)));
      classes.replaceChildren(h("p", { class: "muted small ap-note" }, t("ap_classes_note")),
        h("div", { class: "ap-bar" }, h("b", {}, t("ap_class_new")), grade, letter, h("button", { class: "btn", onClick: () => guarded(async () => { await api.post("/api/admin/classes/add", { grade: grade.value, letter: letter.value }); toast(t("ap_class_added")); loadClasses(); }) }, t("ap_class_add")),
          h("span", { class: "grow" }), h("button", { class: "btn primary", onClick: () => saveRow(async () => { let n = 0; for (const r of rows) if (r.dirty()) { await r.save(); n++; } toast(n ? t("ap_saved_n", { n }) : t("ap_nothing")); }, loadClasses) }, t("ap_save_all"))),
        d.classes.length ? h("table", { class: "tasks-table ap-classes" }, h("thead", {}, h("tr", {}, [t("ap_id"), t("ap_name_ar"), t("ap_name_en"), t("ap_students"), t("ap_archived"), ""].map((x) => h("th", {}, x)))),
          h("tbody", {}, rows.map((r) => r.tr))) : h("p", { class: "muted ap-note" }, t("ap_none")));
    } catch (e) { fail(classes, e); }
  }

  // ---------------------------------------------------------- subjects
  async function loadSubjects() {
    try {
      const d = await api.get("/api/admin/subjects");
      const add = field("", { placeholder: t("ap_new_subject"), "aria-label": t("ap_new_subject"), style: "max-width:22rem" });
      subjects.replaceChildren(
        bar(add, h("button", { class: "btn primary", onClick: () => guarded(async () => { await api.post("/api/admin/subjects", { name: add.value }); toast(t("ap_saved")); loadSubjects(); }) }, icon("plus"), t("ap_add"))),
        h("p", { class: "muted small" }, t("ap_subjects_note")),
        d.subjects.length ? h("table", { class: "tasks-table" }, h("thead", {}, h("tr", {}, [t("ap_subject"), t("ap_name_ar"), t("ap_name_en"), t("ap_department"), t("ap_archived"), ""].map((x) => h("th", {}, x)))),
          h("tbody", {}, d.subjects.map((s) => {
            const ar = field(s.name_ar), en = field(s.name_en, { dir: "ltr" }), dep = field(s.department), arch = h("input", { type: "checkbox", checked: s.archived ? true : null, "aria-label": t("ap_archived") });
            return h("tr", { class: s.archived ? "muted" : "" }, h("td", {}, h("b", {}, s.name)), h("td", {}, ar), h("td", {}, en), h("td", {}, dep), h("td", {}, arch),
              h("td", {}, h("button", { class: "btn", onClick: () => saveRow(async () => { const r = await api.post("/api/admin/subjects", { id: s.id, name_ar: ar.value, name_en: en.value, department: dep.value, archived: arch.checked, was: { name_ar: s.name_ar, name_en: s.name_en, department: s.department, archived: !!s.archived } }); saved(r.changed.length); loadSubjects(); }, loadSubjects) }, t("save"))));
          }))) : h("p", { class: "muted" }, t("ap_none")));
    } catch (e) { fail(subjects, e); }
  }

  // ---------------------------------------------------------- grade settings (taken by every connected teacher)
  async function loadGrades() {
    try {
      const d = await api.get("/api/admin/grade-settings");
      const gradeSel = (v) => h("select", { "aria-label": t("ap_grade") }, d.grades.map((g) => h("option", { value: g.id, selected: g.id === v ? true : null }, gradeName(g))));
      const subjSel = (v) => h("select", { "aria-label": t("ap_subject") }, h("option", { value: "" }, t("ap_all_subjects")),
        (state.boot.subjects || []).map((s) => h("option", { value: s.en, selected: s.en === v ? true : null }, subjectLabel(s.en, state.boot.subjects))));
      const bandSel = (v) => h("select", { "aria-label": t("age_band") }, h("option", { value: "" }, "—"), d.bands.map((b) => h("option", { value: b, selected: b === v ? true : null }, t(`band_${b}`))));
      const line = (r, fresh) => {
        const g = gradeSel(r.grade_id), sb = subjSel(r.subject || ""), mins = h("input", { type: "number", min: 5, max: 240, value: r.period_minutes || "", style: "max-width:5rem", "aria-label": t("period_minutes") });
        const book = field(r.textbook, { "aria-label": t("textbook") }), lms = field(r.lms_stage_name, { dir: "ltr", "aria-label": t("lms_stage") }), band = bandSel(r.age_band || "");
        const post = (extra) => guarded(async () => { await api.post("/api/admin/grade-settings", { grade_id: g.value, subject: sb.value, period_minutes: mins.value, textbook: book.value, lms_stage_name: lms.value, age_band: band.value, ...extra }); toast(t("ap_saved")); loadGrades(); });
        if (!fresh) { g.disabled = true; sb.disabled = true; }                                     // a row is named by its grade and subject: to change those, add a new row
        return h("tr", {}, h("td", {}, g), h("td", {}, sb), h("td", {}, mins), h("td", {}, book), h("td", {}, lms), h("td", {}, band),
          h("td", {}, h("div", { class: "row" }, h("button", { class: "btn", onClick: () => post({}) }, fresh ? t("ap_add") : t("save")),
            fresh ? null : h("button", { class: "btn danger", onClick: () => guarded(async () => { await api.post("/api/admin/grade-settings", { grade_id: r.grade_id, subject: r.subject || "", delete: true }); loadGrades(); }) }, t("ap_remove")))));
      };
      gsets.replaceChildren(h("p", { class: "muted small" }, t("ap_grades_note")),
        h("table", { class: "tasks-table" }, h("thead", {}, h("tr", {}, [t("ap_grade"), t("ap_subject"), t("period_minutes"), t("textbook"), t("lms_stage"), t("age_band"), ""].map((x) => h("th", {}, x)))),
          h("tbody", {}, d.rows.map((r) => line(r, false)), line({ grade_id: d.grades[0]?.id || "" }, true))),
        h("h3", { style: "margin-top:1.6rem" }, t("ap_marks")), marks);
      loadMarks();
    } catch (e) { fail(gsets, e); }
  }

  // ---------------------------------------------------------- the school's marks: the parts of the weekly sheet, the term and final maximum, the subjects with their own
  const marks = h("div", { class: "marks-box" });
  async function loadMarks() {
    try {
      const d = await api.get("/api/admin/grade-setup");
      const st = d.setup;
      const rows = st.parts.map((p) => ({ ...p }));
      const subj = Object.entries(st.subject_max || {}).map(([name, v]) => ({ name, term_max: v.term_max ?? "", final_max: v.final_max ?? "" }));
      const num = (v, attrs = {}) => h("input", { type: "number", min: 0, step: 0.5, value: v ?? "", style: "max-width:6rem", ...attrs });
      const term = num(st.term_max, { "aria-label": t("ap_term_max") }), fin = num(st.final_max, { "aria-label": t("ap_final_max") });
      const partsBox = h("div", {}), subjBox = h("div", {});
      const drawParts = () => partsBox.replaceChildren(h("table", { class: "tasks-table" }, h("thead", {}, h("tr", {}, [t("ap_part_en"), t("ap_part_ar"), t("gp_max"), ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, rows.map((p, i) => h("tr", {}, h("td", {}, field(p.en, { maxlength: 30, dir: "ltr", onInput: (e) => { p.en = e.target.value; } })), h("td", {}, field(p.ar, { maxlength: 30, onInput: (e) => { p.ar = e.target.value; } })),
          h("td", {}, num(p.max, { onInput: (e) => { p.max = e.target.value; } })), h("td", {}, h("button", { class: "btn danger", disabled: rows.length < 2, onClick: () => { rows.splice(i, 1); drawParts(); } }, t("ap_remove"))))))),
        h("button", { class: "btn", style: "margin-top:.5rem", disabled: rows.length >= d.max_parts, onClick: () => { rows.push({ key: "", en: "", ar: "", max: 10 }); drawParts(); } }, icon("plus"), t("ap_add")));
      const drawSubj = () => subjBox.replaceChildren(...subj.map((x, i) => h("div", { class: "row", style: "margin-bottom:.4rem" },
        field(x.name, { placeholder: t("ap_subject"), onInput: (e) => { x.name = e.target.value; } }), num(x.term_max, { placeholder: t("ap_term_max"), onInput: (e) => { x.term_max = e.target.value; } }),
        num(x.final_max, { placeholder: t("ap_final_max"), onInput: (e) => { x.final_max = e.target.value; } }), h("button", { class: "btn danger", onClick: () => { subj.splice(i, 1); drawSubj(); } }, t("ap_remove")))),
        h("button", { class: "btn", onClick: () => { subj.push({ name: "", term_max: "", final_max: "" }); drawSubj(); } }, icon("plus"), t("ap_add_subject_marks")));
      drawParts(); drawSubj();
      const save = () => guarded(async () => {
        await api.post("/api/admin/grade-setup", { parts: rows, term_max: term.value, final_max: fin.value, subject_max: Object.fromEntries(subj.filter((x) => x.name.trim()).map((x) => [x.name.trim(), { term_max: x.term_max, final_max: x.final_max }])) });
        toast(t("ap_saved")); loadMarks();
      });
      const reset = async () => { if (await confirmBox(t("ap_marks_reset_confirm"), { okLabel: t("ap_marks_reset"), danger: true })) guarded(async () => { await api.post("/api/admin/grade-setup", { reset: true }); toast(t("ap_saved")); loadMarks(); }); };
      marks.replaceChildren(h("p", { class: "muted small" }, d.custom ? t("ap_marks_custom") : t("ap_marks_code")), h("p", { class: "banner warn small" }, icon("warn"), h("span", {}, t("ap_marks_warn"))), partsBox,
        h("div", { class: "row", style: "margin:.8rem 0" }, h("label", { class: "field" }, h("span", { class: "label" }, t("ap_term_max")), term), h("label", { class: "field" }, h("span", { class: "label" }, t("ap_final_max")), fin)),
        h("p", { class: "muted small" }, t("ap_term_hint")), h("h4", {}, t("ap_subject_marks")), h("p", { class: "muted small" }, t("ap_subject_marks_hint")), subjBox,
        h("div", { class: "row", style: "margin-top:1rem" }, h("button", { class: "btn primary", onClick: save }, t("save")), d.custom ? h("button", { class: "btn ghost", onClick: reset }, t("ap_marks_reset")) : null));
    } catch (e) { fail(marks, e); }
  }

  // ---------------------------------------------------------- the log
  let target = "";
  async function loadLog() {
    try {
      const d = await api.get(`/api/admin/audit?limit=200${target ? `&target=${encodeURIComponent(target)}` : ""}`);
      const pick = h("select", { "aria-label": t("ap_log_filter"), style: "max-width:16rem", onChange: () => { target = pick.value; loadLog(); } }, ["", ...TARGETS].map((k) => h("option", { value: k, selected: k === target ? true : null }, k ? targetName(k) : t("ap_all"))));
      const un = await api.get("/api/admin/unseen").catch(() => ({ n: 0 }));
      document.dispatchEvent(new CustomEvent("ap-unseen", { detail: un.n }));
      const seenBar = un.n ? h("div", { class: "banner warn" }, icon("warn"), h("div", { class: "grow" }, t("ap_unseen", { n: un.n })),
        h("button", { class: "btn small", onClick: () => guarded(async () => { await api.post("/api/admin/seen", {}); document.dispatchEvent(new CustomEvent("ap-unseen", { detail: 0 })); loadLog(); }) }, icon("check"), t("ap_unseen_ok"))) : null;
      const entry = (r) => {
        const lines = changes(r);
        return h("li", { class: "ap-ev" + (r.sensitive ? " ap-sensitive" : "") },
          h("div", { class: "ap-ev-top" }, h("b", {}, sentence(r, roleName)), h("span", { class: "muted small ap-ev-when" }, auditWhen(r.at))),
          r.sensitive ? h("div", { class: "ap-ev-flag" }, icon("warn"), t("au_sensitive")) : null,
          lines.length ? h("ul", { class: "ap-ev-changes" }, lines.map((x) => h("li", {}, x))) : null,
          h("details", { class: "small muted" }, h("summary", {}, t("au_tech")), h("code", { dir: "ltr" }, `${r.action} · ${r.target} · ${r.key} · ${JSON.stringify(r.detail)}`)));
      };
      log.replaceChildren(seenBar, bar(pick), h("p", { class: "muted small ap-note" }, t("ap_log_note")), d.rows.length ? h("ul", { class: "ap-events" }, d.rows.map(entry)) : h("p", { class: "muted ap-note" }, t("ap_none")));
    } catch (e) { fail(log, e); }
  }

  document.addEventListener("ap-refresh-log", () => { if (log.isConnected) loadLog(); });
  loadPeople(); loadClasses(); loadSubjects(); loadGrades(); loadLog();
}
