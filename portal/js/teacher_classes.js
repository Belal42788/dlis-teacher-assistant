"use strict";
// A teacher's classes on the phone: the classes his name has in the class timetables (and the ones the school already linked to him), and for each class and subject what he shares
// with the families: files, links and notes. Adding (a file, a link, a note), showing or hiding for the families, deleting. The teacher program on the computer stays where content is MADE.
import { h, clear, icon, t, api, me, newId, fmtDay, say, toast, errText, uploadFile, removeFile } from "./core.js";
import { classLabel } from "./data.js";
import { T } from "./teacher.js";
import { marksSection } from "./teacher_marks.js";
import { planSection } from "./teacher_plan.js";

const q = encodeURIComponent;
const tf = (k, o) => Object.entries(o).reduce((s, [a, b]) => s.replace(`{${a}}`, b), t(k));
const MAX_BYTES = 15 * 1024 * 1024;
const SHARE_EXT = /\.(docx|pptx|xlsx|pdf|doc|ppt|xls|txt|csv|png|jpe?g)$/i;          // what families may open (the server refuses the rest)
const KINDS = ["presentation", "revision", "other"];

// the classes and subjects he teaches, one card each: from the timetable lessons and the links the school server already has
export async function myClasses(week) {
  const seen = new Map(), put = (c, s) => { if (c && s) seen.set(`${c}|${s}`, { class_id: c, subject: s }); };
  week.lessons.forEach((l) => put(l.class_id, l.subject));
  try { (await api("GET", "/rest/v1/teacher_classes?select=class_id,subject&limit=300")).forEach((r) => put(r.class_id, r.subject)); } catch (e) { if (e.status !== 404) throw e; }   // an old server: the timetable alone
  return [...seen.values()].sort((a, b) => a.class_id.localeCompare(b.class_id, undefined, { numeric: true }) || a.subject.localeCompare(b.subject));
}

// The server lets a teacher write for a class only when it is linked to him (teacher_classes); the administration's timetable is what makes the link allowed. Said once per class and subject.
const linked = new Set();
export async function ensureLink(c, name) {
  const key = `${c.class_id}|${c.subject}`; if (linked.has(key)) return;
  await api("POST", "/rest/v1/teacher_classes?on_conflict=teacher_id,class_id,subject", { class_id: c.class_id, subject: c.subject, teacher_name: name || "" }, { Prefer: "resolution=ignore-duplicates,return=minimal" });
  linked.add(key);
}

export async function classesView(box, week) {
  if (T.cls) return classPage(box, week);
  clear(box, h("div", { class: "boot inline" }, h("i", {})));
  let list; try { list = await myClasses(week); } catch (e) { return clear(box, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: () => T.repaint() }, t("retry"))); }
  if (!list.length) return clear(box, h("div", { class: "empty" }, icon("timetable"), h("b", {}, t("tNoClasses")), h("span", {}, t("tNoneHint"))));
  clear(box, h("p", { class: "muted small" }, t("tClassesLead")),
    h("div", { class: "pick full" }, list.map((c) => h("button", { class: "row", onclick: () => { T.cls = c; T.sec = "files"; T.repaint(); } },
      h("span", { class: "avatar" }, classLabel(c.class_id).slice(-1)), h("div", { class: "tx" }, h("b", {}, classLabel(c.class_id)), h("small", {}, c.subject))))));
}

function classPage(box, week) {
  const c = T.cls, body = h("div", {});
  clear(box, h("div", { class: "row" }, h("button", { class: "btn small", onclick: () => { T.cls = null; T.repaint(); } }, t("back")), h("div", { style: "margin:0 .6rem" }, h("h2", { style: "margin:0" }, classLabel(c.class_id)), h("small", { class: "muted" }, c.subject))),
    h("div", { class: "seg", role: "group" }, [["files", "tSecFiles"], ["plan", "tSecPlan"], ["marks", "tSecMarks"]].map(([id, k]) => h("button", { "aria-pressed": String(T.sec === id), onclick: () => { T.sec = id; T.repaint(); } }, t(k)))),
    body);
  if (T.sec === "marks") marksSection(body, c, week); else if (T.sec === "plan") planSection(body, c, week); else filesSection(body, c, week);
}

async function filesSection(box, c, week) {
  const uid = me().uid, list = h("div", { class: "stack" }), msg = h("div", { role: "alert" });
  const load = async () => {
    clear(list, h("div", { class: "boot inline" }, h("i", {})));
    let rows; try { rows = await api("GET", `/rest/v1/publications?select=id,kind,title,url,file_path,approved,created_at,body&class_id=eq.${q(c.class_id)}&teacher_id=eq.${q(uid)}&order=created_at.desc,id&limit=200`); }
    catch (e) { return clear(list, h("div", { class: "note bad" }, errText(e)), h("button", { class: "btn", onclick: load }, t("retry"))); }
    clear(list, rows.length ? rows.map(item) : h("div", { class: "empty" }, icon("folder"), h("b", {}, t("tFilesNone"))));
  };
  const item = (r) => {
    const shown = h("button", { class: "chip " + (r.approved ? "green" : "amber"), "aria-pressed": String(r.approved), title: t("tToggle"), onclick: async () => {
      try { await api("PATCH", `/rest/v1/publications?id=eq.${q(r.id)}`, { approved: !r.approved }, { Prefer: "return=minimal" }); load(); } catch (e) { toast(errText(e), true); } } }, r.approved ? t("tShown") : t("tHidden"));
    const del = h("button", { class: "btn small", onclick: async () => {
      if (!window.confirm(tf("tDeleteSure", { title: r.title }))) return;
      try { await api("DELETE", `/rest/v1/publications?id=eq.${q(r.id)}`, undefined, { Prefer: "return=minimal" }); if (r.file_path) await removeFile("files", r.file_path); load(); } catch (e) { toast(errText(e), true); } } }, icon("trash"), t("tDelete"));
    return h("div", { class: "card" }, h("b", {}, r.title), h("div", { class: "muted small" }, `${(t("kind") || {})[r.kind] || r.kind} · ${fmtDay(r.created_at)}`),
      r.kind === "message" && r.body ? h("p", { class: "small" }, r.body) : null, r.url ? h("p", { class: "small", dir: "ltr" }, r.url) : null, h("div", { class: "row" }, shown, del));
  };
  box.append(addForm(c, week, msg, load), msg, list); load();
}

function addForm(c, week, msg, reload) {
  const st = { type: "file" }, seg = h("div", { class: "seg", role: "group", "aria-label": t("tAdd") });
  const title = h("input", { type: "text", maxlength: 120, placeholder: t("tTitle"), "aria-label": t("tTitle") });
  const url = h("input", { type: "url", dir: "ltr", maxlength: 500, placeholder: "https://", "aria-label": t("tUrl") });
  const note = h("textarea", { maxlength: 600, rows: 3, placeholder: t("tNoteBody"), "aria-label": t("tNoteBody") });
  const file = h("input", { type: "file", accept: ".docx,.pptx,.xlsx,.pdf,.doc,.ppt,.xls,.txt,.csv,.png,.jpg,.jpeg", "aria-label": t("tPickFile") });
  const kind = h("select", { "aria-label": t("tKind") }, KINDS.map((k) => h("option", { value: k }, (t("kind") || {})[k])));
  const shown = h("input", { type: "checkbox", checked: true }), save = h("button", { class: "btn primary", type: "button" }, icon("check"), t("tSave"));
  const fields = h("div", { class: "stack" });
  const draw = () => {
    for (const b of seg.children) b.setAttribute("aria-pressed", String(b.dataset.k === st.type));
    clear(fields, title, st.type === "file" ? [file, kind] : st.type === "link" ? [url, kind] : note);
  };
  [["file", "tTypeFile"], ["link", "tTypeLink"], ["note", "tTypeNote"]].forEach(([k, l]) => { const b = h("button", { type: "button", onclick: () => { st.type = k; draw(); } }, t(l)); b.dataset.k = k; seg.append(b); });
  const id = { v: newId() };                                                         // one id for one form: a second try after a lost answer meets the row it already made
  save.addEventListener("click", async () => {
    const name = title.value.replace(/\s+/g, " ").trim().slice(0, 120); if (!name) return say(msg, t("tNeedTitle"), true);
    const row = { id: id.v, class_id: c.class_id, kind: st.type === "note" ? "message" : kind.value, title: name, approved: shown.checked };
    let path = "";
    if (st.type === "link") { if (!/^https?:\/\/\S{3,500}$/i.test(url.value.trim())) return say(msg, t("tBadUrl"), true); row.url = url.value.trim(); }
    else if (st.type === "note") { const b = note.value.split("\n").map((x) => x.replace(/\s+/g, " ").trim()).join("\n").trim().slice(0, 600); if (!b) return say(msg, t("tNeedNote"), true); row.body = b; }
    else {
      const f = file.files[0]; if (!f) return say(msg, t("tNeedFile"), true);
      if (!SHARE_EXT.test(f.name)) return say(msg, t("tBadType"), true);
      if (f.size > MAX_BYTES) return say(msg, t("tTooBig"), true);
      path = `${c.class_id}/${newId().slice(0, 10)}-${f.name.replace(/[^A-Za-z0-9._-]/g, "_").slice(-60)}`; row.file_path = path;
    }
    save.disabled = true; say(msg, t("tSaving"));
    try {
      await ensureLink(c, week.name);
      if (path) await uploadFile("files", path, file.files[0]);
      try { await api("POST", "/rest/v1/publications", row, { Prefer: "resolution=ignore-duplicates,return=minimal" }); }
      catch (e) { if (path) await removeFile("files", path); throw e; }                       // no file is left behind without its row
      title.value = ""; url.value = ""; note.value = ""; file.value = ""; id.v = newId(); say(msg, t("tAdded")); reload();
    } catch (e) { say(msg, e.status === 403 || e.status === 400 ? t("tRefused") : errText(e), true); }
    save.disabled = false;
  });
  draw();
  return h("details", { class: "card" }, h("summary", {}, icon("plus"), t("tAdd")), seg, fields, h("label", { class: "row small" }, shown, " ", t("tShowNow")), save);
}
