"use strict";
// What the portal reads from the school server, with a short cache so switching tabs does not ask again.
import { api, apiAll, me, NetErr, state, lsGet, lsSet, t } from "./core.js";

export const S = { role: "", kids: [], cur: 0, unread: 0, flash: "" };
export const kid = () => S.kids[S.cur];
// the child's name in the language of the page (the English spelling comes from the school's list; without one the Arabic is shown)
export const kidName = (k) => (!k ? "" : (state.lang === "en" && k.display_name_en) || k.display_name || k.code || "");
// small places show the first two names, or three when they are short; "Abd / Abu / Bin ..." stay with the name after them
const JOIN = /^(عبد|عبدال|أبو|ابو|أم|ام|بن|ابن|abd|abdel|abdul|abu|bin|ibn|um)$/i;
export function shortName(full) {
  const w = String(full || "").trim().split(/\s+/).filter(Boolean), units = [];
  for (let i = 0; i < w.length; i++) { let u = w[i]; while (JOIN.test(w[i]) && i + 1 < w.length) u += " " + w[++i]; units.push(u); }
  let out = units.slice(0, 2).join(" ");
  if (units[2] && out.length < 11) out += " " + units[2];
  return out;
}
export const kidShort = (k) => shortName(kidName(k));
// g4-a -> «Grade 4 A», kg1-b -> «KG1 B»; anything else is shown as written
export function classLabel(id) {
  const m = /^(kg|g)(\d{1,2})-(.+)$/i.exec(String(id || ""));
  if (!m) return String(id || "");
  return (m[1].toLowerCase() === "kg" ? `KG${m[2]}` : `${t("classGrade")} ${m[2]}`) + " " + m[3].toUpperCase();
}
const q = encodeURIComponent;

const cache = new Map();
export const forget = () => cache.clear();
async function cached(key, make, ms = 45000) {
  const hit = cache.get(key); if (hit && Date.now() - hit.at < ms) return hit.v;
  const v = await make(); cache.set(key, { at: Date.now(), v }); return v;
}

export async function loadAccount() {
  const prof = await api("GET", "/rest/v1/profiles?select=role&limit=1");
  S.role = (prof[0] && prof[0].role) || "parent";
  if (S.role !== "parent" && S.role !== "student") return;
  const links = await api("GET", S.role === "student" ? "/rest/v1/student_accounts?select=student_code" : "/rest/v1/parent_students?select=student_code");
  S.kids = links.length ? await api("GET", "/rest/v1/students?select=*&code=in.(" + links.map((l) => q(l.student_code)).join(",") + ")") : [];
  S.cur = Math.min(S.cur, Math.max(0, S.kids.length - 1));
  S.unread = +lsGet("unread") || 0;       // the number on the Messages tab is there from the first second; the real one follows
}

const cls = (k) => q(k.class_id);
export const pubs = (k) => cached("pubs" + k.code, () => apiAll(`/rest/v1/publications?select=id,kind,title,url,file_path,created_at,note,trimester,week,body&class_id=eq.${cls(k)}&order=created_at.desc,id`));
export const plans = (k) => cached("plans" + k.code, () => apiAll(`/rest/v1/week_plans?select=trimester,week,subject,homework,material,quiz_alerts&class_id=eq.${cls(k)}&order=trimester.desc,week.desc,subject`));
export const grades = (k) => cached("grades" + k.code, () => apiAll(`/rest/v1/grades?select=trimester,week,subject,item,score,max_score&student_code=eq.${q(k.code)}&order=trimester,subject,week.desc,item`));
// The final results: only what the administration has published for the child's class (the server hides the rest).
export const results = (k) => cached("res" + k.code, async () => {
  const get = (cols) => api("GET", `/rest/v1/results?select=${cols}&student_code=eq.${q(k.code)}&order=trimester,subject&limit=300`);
  try { return await get("trimester,subject,avg_score,final_score,avg_max,final_max,released_scale"); }
  catch (e) {
    if (e.status === 404) return [];                                                    // the school has not set the results up yet
    if (e.status !== 400) throw e;
    try { return await get("trimester,subject,avg_score,final_score,avg_max,final_max"); }          // a server that does not keep the labels with the results yet
    catch (e1) { if (e1.status !== 400) throw e1; }
    try { return await get("trimester,subject,avg_score,final_score"); }               // a server that has not been updated for per-subject marks: they were out of 85 and 15
    catch (e2) { if (e2.status === 404 || e2.status === 400) return []; throw e2; }
  }
});
// The published results of the years that were closed (the school server keeps them in its archive and gives each family only its own child's).
export const pastResults = (k) => cached("past" + k.code, async () => {
  try { const r = await api("POST", "/rest/v1/rpc/my_past_results", { p_student: k.code }); return Array.isArray(r) ? r : []; }
  catch (e) { if (e.status === 404 || e.status === 400) return []; throw e; }          // a server that has not been updated yet: nothing to show
});
const SCALE = [{ min: 85, ar: "ممتاز", en: "Excellent" }, { min: 75, ar: "جيد جدًا", en: "Very good" }, { min: 65, ar: "جيد", en: "Good" }, { min: 50, ar: "مقبول", en: "Pass" }, { min: 0, ar: "ضعيف", en: "Needs work" }];
// a scale from the server, made safe: bad rows dropped, highest first, and one that starts at 0 (null when nothing usable)
export const cleanScale = (raw) => {
  const ok = (Array.isArray(raw) ? raw : []).filter((r) => r && Number.isFinite(+r.min) && +r.min >= 0 && +r.min <= 100 && (r.ar || r.en)).map((r) => ({ min: +r.min, ar: r.ar || r.en, en: r.en || r.ar })).sort((a, b) => b.min - a.min);
  return ok.length && ok[ok.length - 1].min === 0 ? ok : null;
};
export const gradeScale = () => cached("scale", async () => {
  try { return cleanScale((await api("GET", "/rest/v1/school_settings?select=value&key=eq.grade_scale"))[0]?.value) || SCALE; } catch { return SCALE; }
}, 300000);
// the labels a published result keeps (the ones it was published under); the school's scale of today when it has none of its own
export const scaleOf = (rows, now) => cleanScale(rows.find((r) => Array.isArray(r.released_scale) && r.released_scale.length)?.released_scale) || now;
export const labelFor = (total, scale) => { const r = total === null ? null : scale.find((x) => total >= x.min); return r ? (state.lang === "en" ? r.en : r.ar) : "—"; };
// the class timetable (written by the administration); a school that has not set up the table yet simply has none
export const classTimetable = (k) => cached("tt" + k.code, async () => {
  try { return await api("GET", `/rest/v1/class_timetable?select=day,period,subject,teacher,start_time,end_time&class_id=eq.${cls(k)}&limit=500`); }
  catch (e) { if (e.status === 404) return []; throw e; }
}, 120000);
// what teachers changed for one day (cancelled, moved, covered) and the cover the administration gave for an absent teacher, for the days of this week; a school that has not set up
// a table yet simply has none of it. The administration's cover wins over a teacher's own change of the same lesson.
export const lessonChanges = (k) => cached("lc" + k.code, async () => {
  const from = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
  const read = async (path) => { try { return await api("GET", path); } catch (e) { if (e.status === 404) return []; throw e; } };
  const [own, cover] = await Promise.all([
    read(`/rest/v1/lesson_changes?select=day,period,kind,from_period,subject,teacher_name,note&class_id=eq.${cls(k)}&day=gte.${from}&limit=200`),
    read(`/rest/v1/substitutions?select=day,period,subject,sub_name&class_id=eq.${cls(k)}&day=gte.${from}&limit=200`).catch(() => []),
  ]);
  const given = cover.map((c) => ({ day: c.day, period: c.period, kind: "cover", from_period: "", subject: c.subject || "", teacher_name: c.sub_name || "", note: "" }));
  return [...own.filter((c) => !given.some((g) => g.day === c.day && g.period === c.period)), ...given];
}, 60000);
const NEWS_Q = "&order=starts_on.desc,created_at.desc&limit=40";
export const news = () => cached("news", async () => {
  try { return await api("GET", `/rest/v1/announcements?select=id,title,body,title_en,body_en,starts_on,image_path,image_path_en,created_at${NEWS_Q}`); }
  catch (e) { if (e.status === 400) return api("GET", `/rest/v1/announcements?select=id,title,body,starts_on,image_path,created_at${NEWS_Q}`); throw e; }   // the server has not got the English columns yet
});
// An announcement has an Arabic side and an English side: the reader sees their own language, and the other one when theirs is empty.
export const annText = (a, f) => { const ar = a[f] || "", en = a[f + "_en"] || ""; return (state.lang === "en" ? en || ar : ar || en); };
export const annImage = (a) => (state.lang === "en" ? a.image_path_en || a.image_path : a.image_path || a.image_path_en) || "";
export const teachersCopy = (k) => lsGet("tch_" + k.code);
export const teachers = (k) => cached("teachers" + k.code, async () => {
  const rows = await api("GET", `/rest/v1/teacher_classes?select=teacher_id,subject,teacher_name&class_id=eq.${cls(k)}`);
  const by = new Map();
  rows.forEach((r) => { const x = by.get(r.teacher_id) || by.set(r.teacher_id, { id: r.teacher_id, name: "", subjects: [] }).get(r.teacher_id); if (r.teacher_name) x.name = r.teacher_name; if (r.subject && !x.subjects.includes(r.subject)) x.subjects.push(r.subject); });
  const list = [...by.values()].sort((a, b) => a.name.localeCompare(b.name)); lsSet("tch_" + k.code, list); return list;
}, 120000);

// the weeks that have anything in them: key "term|week" -> { tri, wk, files, plans }, newest first
export function weekIndex(files, planRows) {
  const m = new Map();
  const slot = (tri, wk) => { const key = `${tri}|${wk}`; return m.get(key) || m.set(key, { key, tri, wk, files: [], plans: [] }).get(key); };
  files.filter((p) => p.week).forEach((p) => slot(p.trimester ?? 0, p.week).files.push(p));
  planRows.forEach((p) => slot(p.trimester, p.week).plans.push(p));
  return [...m.values()].sort((a, b) => b.tri - a.tri || b.wk - a.wk);
}

// ---------------------------------------------------------------- conversations
export const MY_KIND = () => (S.role === "student" ? "student_teacher" : "parent_teacher");
const emptyThreads = () => ({ threads: [], last: {}, unread: {}, unreadN: {}, readAt: {}, count: 0 });
export const threadsCopy = (k) => lsGet("thr_" + k.code);
export async function threadsFor(k) {
  const threads = await api("GET", `/rest/v1/threads?select=id,kind,teacher_id,last_at&student_code=eq.${q(k.code)}&order=last_at.desc`);
  const out = { ...emptyThreads(), threads };
  if (!threads.length) { lsSet("thr_" + k.code, out); return out; }
  const ids = threads.map((x) => x.id).join(",");
  const [reads, msgs] = await Promise.all([
    api("GET", `/rest/v1/thread_reads?select=thread_id,read_at&thread_id=in.(${ids})`),
    api("GET", `/rest/v1/messages?select=id,thread_id,sender_id,sender_role,sender_name,body,created_at&thread_id=in.(${ids})&order=created_at.desc&limit=120`)]);
  out.readAt = Object.fromEntries(reads.map((r) => [r.thread_id, r.read_at]));
  const uid = me().uid;
  msgs.forEach((m) => {
    if (!out.last[m.thread_id]) out.last[m.thread_id] = m;
    if (m.sender_id !== uid && (!out.readAt[m.thread_id] || new Date(out.readAt[m.thread_id]) < new Date(m.created_at))) out.unreadN[m.thread_id] = (out.unreadN[m.thread_id] || 0) + 1;   // messages, not conversations
  });
  threads.forEach((th) => { out.unread[th.id] = !!out.unreadN[th.id]; out.count += out.unreadN[th.id] || 0; });
  lsSet("thr_" + k.code, out);
  return out;
}
export async function refreshUnread() {
  if (!S.kids.length) { S.unread = 0; return 0; }
  try { const all = await Promise.all(S.kids.map((k) => threadsFor(k))); const n = all.reduce((a, d) => a + d.count, 0); S.unread = n; lsSet("unread", n); } catch (e) { if (!(e instanceof NetErr)) throw e; }
  return S.unread;
}
export const markRead = (threadId) => api("POST", "/rest/v1/thread_reads?on_conflict=thread_id,user_id", { thread_id: threadId, read_at: new Date().toISOString() }, { Prefer: "resolution=merge-duplicates,return=minimal" });
