// «الإدارة غيّرت حاجة»: a connected teacher sees one notice under the top bar when the administration changed the timetable, the calendar, the student lists or closed a year.
// Nothing is taken by itself: «حدّث دلوقتي» takes the timetable and the calendar, «بعدين» hides the notice until something newer happens.
// A teacher who is not working with a school gets nothing (the server answers active:false and this stays empty).
import { h, icon, toast } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";

const EVERY = 3 * 60 * 1000;
let timer = null, hiddenUpto = 0, onApplied = () => {}, busy = false;

export const hostEl = () => h("div", { id: "school-notice", class: "school-notice", role: "status" })      // always there (the page grid counts it), empty = no height;

function paint(d) {
  const host = document.getElementById("school-notice");
  if (!host) return;
  if (!d.active || !d.kinds.length || d.upto <= hiddenUpto) { host.replaceChildren(); return; }
  const take = d.kinds.some((k) => k === "timetable" || k === "calendar" || k === "year_end" || k === "grades" || k === "school");
  const list = d.kinds.map((k) => t(`sn_k_${k}`)).join(t("sn_and"));
  host.replaceChildren(h("div", { class: "banner info" }, icon("info"),
    h("div", { class: "grow" }, h("b", {}, t("sn_title")), " ", list, d.changes > 3 && !d.first ? ` (${t("sn_many", { n: d.changes })})` : "", " ", take ? t("sn_take_hint") : ""),
    h("div", { class: "row" },
      h("button", { class: "btn small", type: "button", disabled: busy || null, onClick: () => (take ? apply(d) : seen(d)) }, icon(take ? "refresh" : "check"), take ? t("sn_update") : t("sn_ok")),
      take ? h("button", { class: "btn small ghost", type: "button", onClick: () => { hiddenUpto = d.upto; host.replaceChildren(); } }, t("sn_later")) : null)));
}

export function checkNow() {
  return api.get("/api/school-changes").then(paint).catch(() => {});
}

async function apply(d) {
  busy = true; paint(d);
  try {
    const r = await api.post("/api/school-changes/apply", { upto: d.upto });
    toast(r.timetable && r.timetable.applied === false && !r.timetable.lessons ? t("sn_none_for_me") : t("sn_done"));
    await onApplied();
  } catch (e) {
    await guarded(() => Promise.reject(e));
  } finally { busy = false; await checkNow(); }
}

async function seen(d) {
  await guarded(() => api.post("/api/school-changes/seen", { upto: d.upto }));
  hiddenUpto = d.upto;
  await checkNow();
}

// Starts watching: once now, whenever the window comes back to the front, and every few minutes. Safe to call again.
export function watchSchoolChanges(afterApply) {
  if (afterApply) onApplied = afterApply;
  if (timer) return;
  checkNow();
  timer = setInterval(checkNow, EVERY);
  window.addEventListener("focus", checkNow);
}
