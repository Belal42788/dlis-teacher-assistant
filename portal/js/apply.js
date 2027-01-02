// The two forms of the school's public page: a family asks for a place for a child, a teacher asks for a job. Nobody is signed in here, so the only thing this file does is ADD one row to the
// table applications (the server lets a visitor add and nothing else; the administration reads it on the desktop program). No file, no account.
import { h, t, raw, NetErr } from "./core.js";

const GRADES = ["KG1", "KG2", ...Array.from({ length: 11 }, (_, i) => `Grade ${i + 1}`)];      // kept in English on purpose: the administration reads the same words in either language
const clean = (v, n) => String(v || "").replace(/\s+/g, " ").trim().slice(0, n);

export function applyForm(kind, { onClose }) {
  const student = kind === "student";
  const f = (id, label, node) => h("label", { class: "lp_fld", for: id }, h("span", {}, label), node);
  const name = h("input", { id: "ap_name", type: "text", maxlength: 80, autocomplete: "name", required: true });
  const guardian = h("input", { id: "ap_guardian", type: "text", maxlength: 80, autocomplete: "name" });
  const grade = h("select", { id: "ap_want" }, h("option", { value: "" }, t("applPickGrade")), GRADES.map((g) => h("option", { value: g }, g)));
  const support = h("select", { id: "ap_support" }, h("option", { value: "" }, t("applPickSupport")), ["none", "inclusion", "special_class"].map((v) => h("option", { value: v }, t("applSupport_" + v))));
  const subject = h("input", { id: "ap_want", type: "text", maxlength: 80, required: true });
  const phone = h("input", { id: "ap_phone", type: "tel", maxlength: 30, inputmode: "tel", autocomplete: "tel", dir: "ltr", required: true });
  const email = h("input", { id: "ap_email", type: "email", maxlength: 100, autocomplete: "email", dir: "ltr" });
  const notes = h("textarea", { id: "ap_notes", maxlength: 600, rows: 3 });
  const trap = h("input", { type: "text", name: "website", tabindex: "-1", autocomplete: "off", "aria-hidden": "true", class: "lp_trap" });       // a person never sees it; a robot fills it
  const note = h("div", { class: "lp_apnote", role: "status" });
  const send = h("button", { type: "submit", class: "lp_btn lp_pri" }, t("applSend"));
  const form = h("form", { class: "lp_apform", novalidate: true },
    h("h3", {}, student ? t("applStudent") : t("applTeacher")),
    f("ap_name", student ? t("applName") : t("applNameT"), name),
    student ? f("ap_guardian", t("applGuardian"), guardian) : null,
    f("ap_want", student ? t("applGrade") : t("applSubject"), student ? grade : subject),
    student ? f("ap_support", t("applSupport"), support) : null,
    f("ap_phone", t("applPhone"), phone), f("ap_email", t("applEmail"), email), f("ap_notes", student ? t("applNotesS") : t("applNotesT"), notes),
    trap, note,
    h("div", { class: "lp_apacts" }, send, h("button", { type: "button", class: "lp_btn", onClick: onClose }, t("applClose"))));
  const thanks = () => form.replaceChildren(h("h3", {}, t("applThanks")), h("p", {}, t("applThanksText")), h("div", { class: "lp_apacts" }, h("button", { type: "button", class: "lp_btn lp_pri", onClick: onClose }, t("applClose"))));
  form.addEventListener("input", () => { note.textContent = ""; note.classList.remove("bad"); });        // the old complaint goes as soon as he types
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const row = { kind, name: clean(name.value, 80), guardian: student ? clean(guardian.value, 80) : "", phone: clean(phone.value, 30), email: clean(email.value, 100), want: clean(student ? grade.value : subject.value, 80), notes: clean(notes.value, 600) };
    if (student) row.support = support.value;
    if (row.name.length < 2 || row.phone.replace(/\D/g, "").length < 6) { note.textContent = t("applBad"); note.classList.add("bad"); (row.name.length < 2 ? name : phone).focus(); return; }
    if (student && !row.support) { note.textContent = t("applNeedSupport"); note.classList.add("bad"); support.focus(); return; }
    if (trap.value) { thanks(); return; }                                                                                                        // a robot: it is told thank you and nothing is sent
    send.disabled = true; note.classList.remove("bad"); note.textContent = "";
    try {
      try { await raw("POST", "/rest/v1/applications", row, null, { Prefer: "return=minimal" }); }
      catch (e) {
        if (!row.support || e.status !== 400) throw e;                                       // a school server that has not had schema.sql part 38 yet: the answer goes into the notes instead
        const { support: v, ...rest } = row; rest.notes = clean(`[${t("applSupport")} ${t("applSupport_" + v)}] ${row.notes}`, 600);
        await raw("POST", "/rest/v1/applications", rest, null, { Prefer: "return=minimal" });
      }
      thanks();
    }
    catch (e) {
      send.disabled = false; note.classList.add("bad");
      note.textContent = e instanceof NetErr || e.message === "notSet" ? t("applFailed") : e.status === 429 || e.code === "54000" ? t("applBusy") : t("applFailed");
    }
  });
  return form;
}
