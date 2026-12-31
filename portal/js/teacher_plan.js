"use strict";
// A teacher's plan of the week for one class: the homework, extra links and the alerts (a quiz, a date to remember). The families see it only once it is PUBLISHED (approved);
// a draft stays his. The same table and the same shapes as the teacher program writes, so whichever way it was written the family sees one plan.
import { h, clear, icon, t, api, toast, errText } from "./core.js";
import { termWeeks } from "./calendar.js";
import { ensureLink } from "./teacher_classes.js";
import { picked, weekBar } from "./teacher_weeks.js";
import { T } from "./teacher.js";

const q = encodeURIComponent;
const LIMIT = 12;                                           // lines of each kind, like the teacher program
const clean = (s, n) => String(s || "").split(/\s+/).join(" ").trim().slice(0, n);

export async function planSection(box, c, week) {
  clear(box, h("div", { class: "boot inline" }, h("i", {})));
  let cal;
  try { cal = await termWeeks(); } catch (e) { return clear(box, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: () => T.repaint() }, t("retry"))); }
  if (!cal.list.length) return clear(box, h("div", { class: "empty" }, icon("week"), h("b", {}, t("tMarksNoCal"))));
  const stage = h("div", {});
  async function draw() {
    const pick = picked(cal);
    clear(stage, h("div", { class: "boot inline" }, h("i", {})));
    let row;
    try { row = (await api("GET", `/rest/v1/week_plans?select=homework,material,quiz_alerts,approved&class_id=eq.${q(c.class_id)}&trimester=eq.${pick.ti}&week=eq.${pick.n}&subject=eq.${q(c.subject)}&limit=1`))[0]; }
    catch (e) { return clear(stage, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: draw }, t("retry"))); }
    const hw = h("textarea", { rows: "4", maxlength: String(LIMIT * 201), placeholder: t("tPlanHwPh"), "aria-label": t("homework") }, ((row && row.homework) || []).join("\n"));
    const alerts = ((row && row.quiz_alerts) || []).map((a) => ({ a: a.title || a.text || "", b: a.date || "" })), links = ((row && row.material) || []).map((m) => ({ a: m.title || "", b: m.url || "" }));
    const msg = h("div", { role: "alert" });
    // a list of small rows (a title and a second box), added and removed with buttons; the boxes write straight into the list
    const repeater = (list, kind) => {
      const wrap = h("div", { class: "stack" });
      const paint = () => {
        clear(wrap, list.map((it, i) => h("div", { class: "pl-row" },
          h("input", { type: "text", maxlength: "120", value: it.a, placeholder: t(kind === "alert" ? "tPlanAlertPh" : "tPlanLinkTitle"), "aria-label": t(kind === "alert" ? "tPlanAlertPh" : "tPlanLinkTitle"), oninput: (ev) => { it.a = ev.target.value; } }),
          kind === "alert" ? h("input", { type: "date", value: it.b, "aria-label": t("tPlanDate"), onchange: (ev) => { it.b = ev.target.value; } })
            : h("input", { type: "url", dir: "ltr", maxlength: "300", value: it.b, placeholder: "https", "aria-label": t("tPlanLinkUrl"), oninput: (ev) => { it.b = ev.target.value; } }),
          h("button", { class: "btn small ghost", "aria-label": t("tPlanRemove"), onclick: () => { list.splice(i, 1); paint(); } }, icon("trash")))),
        list.length < LIMIT ? h("button", { class: "btn small", onclick: () => { list.push({ a: "", b: "" }); paint(); } }, icon("plus"), t(kind === "alert" ? "tPlanAddAlert" : "tPlanAddLink")) : null);
      };
      paint(); return wrap;
    };
    const save = async (publish) => {
      const homework = hw.value.split("\n").map((x) => clean(x, 200)).filter(Boolean).slice(0, LIMIT);
      const quiz_alerts = [], material = [];
      for (const it of alerts) {
        const title = clean(it.a, 120); if (!title && !it.b) continue;
        if (!title) return clear(msg, h("div", { class: "note bad" }, t("tPlanNoTitle")));
        quiz_alerts.push({ title, text: it.b ? `${title} · ${it.b}` : title, date: it.b || "" });
      }
      for (const it of links) {
        const url = String(it.b || "").trim(); if (!clean(it.a, 120) && !url) continue;
        if (!/^https?:\/\/\S{3,300}$/.test(url)) return clear(msg, h("div", { class: "note bad" }, t("tPlanBadUrl")));
        material.push({ title: clean(it.a, 120) || url, url });
      }
      busy.forEach((b) => { b.disabled = true; });
      try {
        await ensureLink(c, week.name);
        await api("POST", "/rest/v1/week_plans?on_conflict=class_id,trimester,week,subject", [{ class_id: c.class_id, trimester: pick.ti, week: pick.n, subject: c.subject, homework, material, quiz_alerts, approved: publish, updated_at: new Date().toISOString() }], { Prefer: "resolution=merge-duplicates,return=minimal" });
        toast(t(publish ? "tPlanSaved" : "tPlanSavedDraft")); draw();
      } catch (e) { busy.forEach((b) => { b.disabled = false; }); clear(msg, h("div", { class: "note bad" }, e.status === 403 ? t("tTalkRefused") : errText(e))); }
    };
    const busy = [h("button", { class: "btn primary", onclick: () => save(true) }, icon("check"), t("tPlanPublish")), h("button", { class: "btn", onclick: () => save(false) }, t("tPlanDraft"))];
    const state = !row ? ["", t("tPlanNone")] : row.approved ? ["green", t("tPlanLive")] : ["", t("tPlanIsDraft")];
    clear(stage, h("div", { class: "row" }, h("span", { class: "chip " + state[0] }, state[1])), h("p", { class: "muted small" }, t("tPlanLead")),
      h("div", { class: "card" }, h("h3", {}, t("homework")), hw), h("div", { class: "card" }, h("h3", {}, t("tPlanAlerts")), repeater(alerts, "alert")), h("div", { class: "card" }, h("h3", {}, t("tPlanLinks")), repeater(links, "link")),
      msg, h("div", { class: "row" }, busy));
  }
  clear(box, weekBar(cal, draw), stage); draw();
}
