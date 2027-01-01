import { h, icon, toast, confirmBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { state } from "../state.js";
import { dayName, fmt12, todayIso } from "../labels.js";
import { rangeText, statusTag } from "../components/leave_dialog.js";

// «البديل»: the administration says which teacher is absent on a day, sees that teacher's lessons of the day with the teachers who are FREE at each lesson's time,
// picks one per lesson and saves. The substitute then has the lesson on his Today page, and the class's families see it in the timetable.
// The second tab shows one teacher's own weekly timetable (read from the class timetables).
export async function renderCover(root) {
  let ov;
  try { ov = await api.get("/api/cover"); }
  catch (e) {
    const msg = e.code === "cloud_admin_only" ? t("ctt_admin_only") : e.code === "cloud_signed_out" ? t("an_not_connected") : e.code === "cloud_offline" ? t("an_offline") : e.friendly || t("err_internal");
    root.replaceChildren(h("div", { class: "page" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_cover")))), h("div", { class: "banner warn" }, icon("warn"), h("div", {}, msg)),
      h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))));
    return;
  }
  let tab = "cover", dirty = false;
  // the leave requests (a server that has not had the leave part of schema.sql yet simply shows none); the number is also the little number on the menu
  let leave = { items: [], pending: 0 };
  async function loadLeave() {
    try { leave = await api.get("/api/leave/all"); } catch { leave = { items: [], pending: 0 }; }
    document.dispatchEvent(new CustomEvent("lv-pending", { detail: leave.pending }));
  }
  await loadLeave();
  state.isDirty = () => dirty;
  const teacherOptions = () => [h("option", { value: "" }, t("cv_choose_teacher")), ov.teachers.map((n) => h("option", { value: n }, n))];

  // ---------- tab 1: cover for an absent teacher
  const date = h("input", { type: "date", value: todayIso(), min: todayIso(), "aria-label": t("cv_date") });
  const absent = h("select", { "aria-label": t("cv_absent") }, teacherOptions());
  const area = h("div", {});
  const status = h("span", { class: "saved" });
  const picks = new Map();          // "class|period" -> the <select>

  let shown = { date: date.value, teacher: "" };
  async function load() {
    if (dirty && !(await confirmBox(t("ctt_discard"), { okLabel: t("ctt_discard_ok") }))) { date.value = shown.date; absent.value = shown.teacher; return; }
    shown = { date: date.value, teacher: absent.value };
    dirty = false; picks.clear(); status.textContent = "";
    if (!date.value || !absent.value) { area.replaceChildren(h("p", { class: "muted" }, t("cv_pick_first"))); return; }
    area.replaceChildren(h("p", { class: "muted" }, t("ctt_loading")));
    const d = await guarded(() => api.get(`/api/cover?date=${encodeURIComponent(date.value)}&teacher=${encodeURIComponent(absent.value)}`));
    if (!d) { area.replaceChildren(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("ctt_load_failed"))), h("button", { class: "btn", onClick: load }, t("retry"))); return; }
    draw(d);
  }

  function draw(d) {
    if (!d.lessons.length) { area.replaceChildren(h("p", { class: "muted" }, t("cv_none", { name: absent.value }))); return; }
    const rows = d.lessons.map((l) => {
      const sel = h("select", { "aria-label": `${l.class_name} - ${t("period_n", { n: l.period })}`, onChange: () => { dirty = true; save.disabled = false; status.textContent = ""; } },
        h("option", { value: "" }, t("cv_nobody")), l.free.map((p) => h("option", { value: p.id }, p.name)));
      sel.value = l.sub_id || "";
      picks.set(`${l.class_id}|${l.period}`, sel);
      return h("tr", {}, h("td", {}, h("b", {}, t("period_n", { n: l.period })), l.start ? h("div", { class: "small muted dir-ltr" }, `${fmt12(l.start)} – ${fmt12(l.end)}`) : null),
        h("td", {}, h("b", {}, l.class_name), h("div", { class: "small muted" }, l.subject)), h("td", {}, sel));
    });
    area.replaceChildren(h("div", { class: "tt-wrap" }, h("table", { class: "grid cv" }, h("thead", {}, h("tr", {}, h("th", {}, t("cv_period")), h("th", {}, t("cv_class")), h("th", {}, t("cv_sub")))), h("tbody", {}, rows))),
      h("p", { class: "muted small" }, icon("info"), " ", t("cv_note")));
  }

  async function saveAll() {
    save.disabled = true;
    const items = [...picks].map(([k, sel]) => { const [class_id, period] = k.split("|"); return { class_id, period, sub_id: sel.value }; });
    const r = await guarded(() => api.post("/api/cover", { date: date.value, teacher: absent.value, items }));
    if (!r) { save.disabled = false; return; }
    dirty = false; toast(t("cv_saved", { n: r.saved }));
    await load();
  }
  const save = h("button", { class: "btn primary", disabled: true, onClick: saveAll }, t("save"));
  date.addEventListener("change", load); absent.addEventListener("change", load);
  const coverPane = h("div", {}, h("div", { class: "row ctt-bar" }, h("label", { class: "field" }, h("span", { class: "label" }, t("cv_date")), date), h("label", { class: "field" }, h("span", { class: "label" }, t("cv_absent")), absent), status, save), area);
  area.replaceChildren(h("p", { class: "muted" }, t("cv_pick_first")));

  // ---------- tab 2: one teacher's own timetable
  const who = h("select", { "aria-label": t("cv_teacher_tt") }, teacherOptions());
  const ttArea = h("div", {});
  who.addEventListener("change", async () => {
    if (!who.value) { ttArea.replaceChildren(); return; }
    const d = await guarded(() => api.get(`/api/cover/timetable?teacher=${encodeURIComponent(who.value)}`));
    if (!d) return;
    const days = Object.entries(d.days);
    if (!days.some(([, rows]) => rows.length)) { ttArea.replaceChildren(h("p", { class: "muted" }, t("cv_tt_none", { name: who.value }))); return; }
    ttArea.replaceChildren(h("div", { class: "tt-wrap" }, h("table", { class: "grid cv" }, h("thead", {}, h("tr", {}, h("th", {}, t("day")), h("th", {}, t("cv_lessons")))),
      h("tbody", {}, days.map(([day, rows]) => h("tr", {}, h("th", { class: "d", scope: "row" }, dayName(day)),
        h("td", {}, rows.length ? rows.map((r) => h("div", { class: "cv-l" }, h("b", {}, t("period_n", { n: r.period })), r.start ? h("span", { class: "small muted dir-ltr" }, ` ${fmt12(r.start)} `) : null, " · ", r.class_name, " · ", r.subject)) : h("span", { class: "muted" }, "—"))))))));
  });
  const ttPane = h("div", {}, h("div", { class: "row ctt-bar" }, h("label", { class: "field" }, h("span", { class: "label" }, t("cv_teacher_tt")), who)), ttArea);

  const body = h("div", { class: "panel" });
  const tabs = h("div", { class: "row bk-tabs", role: "tablist" });
  // ---------- tab 3: leave requests: answer each one (the teacher reads the answer), or go straight to arranging the cover for those days
  function leavePane() {
    if (!leave.items.length) return h("p", { class: "muted" }, t("lv_none"));
    return h("div", { class: "grid-gap" }, leave.items.map((r) => {
      const answer = h("input", { type: "text", maxlength: 200, value: r.answer, placeholder: t("lv_answer_ph"), "aria-label": t("lv_answer_ph") });
      const decide = (status) => async () => {
        if (!(await guarded(() => api.post("/api/leave/decide", { id: r.id, status, answer: answer.value })))) return;
        toast(t("lv_saved")); await loadLeave(); show();
      };
      const arrange = () => {
        date.value = r.from_day < todayIso() ? todayIso() : r.from_day;
        absent.value = ov.teachers.includes(r.teacher_name) ? r.teacher_name : "";
        tab = "cover"; show(); load();
      };
      return h("div", { class: "card" },
        h("div", { class: "row" }, h("b", {}, r.teacher_name), statusTag(r.status), h("span", { class: "grow" }), h("span", { class: "small muted" }, rangeText(r))),
        r.reason ? h("p", {}, r.reason) : null,
        h("div", { class: "row" }, answer,
          h("button", { class: "btn primary small", type: "button", disabled: r.status === "approved" ? true : null, onClick: decide("approved") }, t("lv_approve")),
          h("button", { class: "btn small", type: "button", disabled: r.status === "rejected" ? true : null, onClick: decide("rejected") }, t("lv_reject")),
          r.to_day >= todayIso() ? h("button", { class: "btn small ghost", type: "button", onClick: arrange }, t("lv_arrange")) : null));
    }));
  }

  function show() {
    tabs.replaceChildren(...[["cover", t("cv_tab_cover")], ["tt", t("cv_tab_tt")], ["leave", leave.pending ? `${t("cv_tab_leave")} (${leave.pending})` : t("cv_tab_leave")]].map(([id, label]) => h("button", { type: "button", role: "tab", class: `chip${tab === id ? " on" : ""}`, "aria-selected": String(tab === id), onClick: () => { tab = id; show(); } }, label)));
    body.replaceChildren(tab === "cover" ? coverPane : tab === "tt" ? ttPane : leavePane());
  }
  show();
  root.replaceChildren(h("div", { class: "page full" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_cover")), h("p", {}, t("cv_lead")))), tabs, body));
}
