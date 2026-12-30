"use strict";
// A teacher's weekly marks on the phone: one class, one week. The parts and their maximums are the school's (the administration's setup on the server), the same names the teacher
// program sends, so the families see one table whichever way a mark arrived. Only the boxes he CHANGED are sent (a mark typed on the computer, or the «Total» column, is never touched).
import { h, clear, icon, t, api, toast, errText, state } from "./core.js";
import { shortName } from "./data.js";
import { termWeeks } from "./calendar.js";
import { ensureLink } from "./teacher_classes.js";
import { T } from "./teacher.js";

const q = encodeURIComponent;
const tf = (k, o) => Object.entries(o).reduce((s, [a, b]) => s.replace(`{${a}}`, b), t(k));
// what a school that never wrote its own setup uses: the same five parts as the teacher program (app/core/school_config.py)
const DEFAULT_PARTS = [{ key: "behavior", en: "Behavior", ar: "السلوك", max: 10 }, { key: "attendance", en: "Attendance", ar: "الحضور", max: 10 }, { key: "classwork", en: "Classwork", ar: "أعمال الصف", max: 15 },
  { key: "homework", en: "Homework", ar: "الواجب", max: 15 }, { key: "quiz", en: "Quiz", ar: "اختبار قصير", max: 20 }];
const num = (v) => { const s = String(v ?? "").replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace(",", ".").replace("٫", ".").trim(); if (s === "") return null; const x = Number(s); return Number.isFinite(x) ? Math.round(x * 2) / 2 : NaN; };   // whole or half marks, like the teacher program

let pick = null;                                              // the week he is on, kept while he moves between classes
export async function marksSection(box, c, week) {
  clear(box, h("div", { class: "boot inline" }, h("i", {})));
  let cal, parts = DEFAULT_PARTS, kids;
  try {
    cal = await termWeeks();
    if (!cal.list.length) return clear(box, h("div", { class: "empty" }, icon("grades"), h("b", {}, t("tMarksNoCal"))));
    try { const r = await api("GET", "/rest/v1/school_settings?select=value&key=eq.grade_setup"); const p = r[0] && r[0].value && r[0].value.parts; if (Array.isArray(p) && p.length) parts = p; } catch (e) { if (e.status !== 404) throw e; }
    kids = await api("GET", `/rest/v1/students?select=code,display_name&class_id=eq.${q(c.class_id)}&archived_at=is.null&order=display_name&limit=300`);
  } catch (e) { return clear(box, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: () => T.repaint() }, t("retry"))); }
  if (!kids.length) return clear(box, h("div", { class: "empty" }, icon("user"), h("b", {}, t("tNoStudents"))));
  if (!pick || !cal.list.some((w) => w.ti === pick.ti && w.n === pick.n)) pick = cal.now || cal.list[0];
  const word = (p) => (state.lang === "ar" ? p.ar : p.en) || p.en;
  const codes = kids.map((k) => k.code).join(",");
  const stage = h("div", {});
  const idx = () => cal.list.findIndex((w) => w.ti === pick.ti && w.n === pick.n);
  const go = (d) => { const i = idx() + d; if (i >= 0 && i < cal.list.length) { pick = cal.list[i]; draw(); } };
  const bar = h("div", { class: "row wkbar" });
  async function draw() {
    clear(bar, h("button", { class: "btn small", onclick: () => go(-1), disabled: idx() === 0 }, t("tMarksPrev")), h("b", { class: "grow", style: "text-align:center" }, `${t("term")} ${pick.ti + 1} · ${t("wk")} ${pick.no}`),
      h("button", { class: "btn small", onclick: () => go(1), disabled: idx() === cal.list.length - 1 }, t("tMarksNext")));
    clear(stage, h("div", { class: "boot inline" }, h("i", {})));
    let rows;
    try { rows = await api("GET", `/rest/v1/grades?select=student_code,subject,item,score&student_code=in.(${codes})&trimester=eq.${pick.ti}&week=eq.${pick.n}&order=updated_at.desc&limit=2000`); }
    catch (e) { return clear(stage, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: draw }, t("retry"))); }
    const mine = rows.filter((r) => r.subject === c.subject), have = {};
    mine.forEach((r) => { (have[r.student_code] ||= {})[r.item] = r.score; });
    const inputs = {}, msg = h("div", { role: "alert" });
    const card = (k) => h("div", { class: "card mk" }, h("b", {}, shortName(k.display_name || k.code)),
      h("div", { class: "mk-grid" }, parts.map((p) => {
        const box = h("input", { type: "text", inputmode: "decimal", dir: "ltr", autocomplete: "off", "aria-label": `${k.display_name || k.code} · ${word(p)}`, value: have[k.code] && have[k.code][p.en] != null ? String(have[k.code][p.en]) : "" });
        inputs[`${k.code}|${p.en}`] = box;
        return h("label", { class: "mk-cell" }, h("span", {}, word(p), h("small", {}, ` / ${p.max}`)), box);
      })));
    const save = h("button", { class: "btn primary", onclick: async () => {
      const up = [], del = [];
      for (const k of kids) for (const p of parts) {
        const box = inputs[`${k.code}|${p.en}`], was = have[k.code] && have[k.code][p.en] != null ? have[k.code][p.en] : null, now = num(box.value);
        if (Number.isNaN(now) || (now !== null && (now < 0 || now > p.max))) { box.focus(); return clear(msg, h("div", { class: "note bad" }, tf("tMarksBad", { name: shortName(k.display_name || k.code), part: word(p), max: p.max }))); }
        if (now === was) continue;
        if (now === null) del.push([k.code, p.en]); else up.push({ student_code: k.code, trimester: pick.ti, week: pick.n, subject: c.subject, item: p.en, score: now, max_score: p.max });
      }
      if (!up.length && !del.length) return clear(msg, h("div", { class: "note" }, t("tMarksSame")));
      save.disabled = true;
      try {
        await ensureLink(c, week.name);
        if (up.length) await api("POST", "/rest/v1/grades?on_conflict=student_code,trimester,week,subject,item", up, { Prefer: "resolution=merge-duplicates,return=minimal" });
        for (const [code, item] of del) await api("DELETE", `/rest/v1/grades?student_code=eq.${q(code)}&trimester=eq.${pick.ti}&week=eq.${pick.n}&subject=eq.${q(c.subject)}&item=eq.${q(item)}`, undefined, { Prefer: "return=minimal" });
        toast(tf("tMarksSaved", { n: up.length + del.length })); draw();
      } catch (e) { save.disabled = false; clear(msg, h("div", { class: "note bad" }, e.status === 403 ? t("tTalkRefused") : errText(e))); }
    } }, icon("check"), t("tMarksSave"));
    clear(stage, h("p", { class: "muted small" }, t("tMarksLead")), h("div", { class: "stack" }, kids.map(card)), msg, h("div", { class: "row" }, save));
  }
  clear(box, bar, stage); draw();
}
