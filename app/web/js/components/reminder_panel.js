import { dateField } from "./date3.js";
import { h, icon, toast, readFileB64 } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { todayIso, fmt12 } from "../labels.js";
import { timeInput12 } from "./time12.js";
import { testReminder, previewSound, mySounds, SOUND_IDS } from "../reminders.js";

// Settings > Reminders
export function reminderPanel() {
  const box = h("div", { class: "panel" });
  let cfg = null, bg = null, mine = [];
  const save = async (change) => { const r = await guarded(() => api.put("/api/reminders", change)); if (r) { cfg = r; draw(); toast(t("saved")); } };
  const check = (label, key) => h("label", { class: "row", style: { marginBottom: ".5rem" } },
    h("input", { type: "checkbox", checked: cfg[key], onChange: (e) => save({ [key]: e.target.checked }) }), label);

  function draw() {
    const mutedToday = cfg.muted_date === todayIso();
    const evTime = timeInput12(cfg.events_time || "13:00");
    evTime.addEventListener("change", () => save({ events_time: evTime.value }));
    const tmTime = timeInput12(cfg.tomorrow_time || "19:00");
    tmTime.addEventListener("change", () => save({ tomorrow_time: tmTime.value }));
    box.replaceChildren(
      h("h3", {}, t("rem_title")), h("p", { class: "muted" }, t("rem_lead")),
      check(t("rem_on"), "enabled"),
      h("label", { class: "row", style: { marginBottom: ".5rem" } }, t("rem_before"),
        h("select", { style: { width: "auto" }, onChange: (e) => save({ minutes: +e.target.value }) },
          [5, 10, 15, 20, 30].map((m) => h("option", { value: m, selected: m === cfg.minutes }, t("rem_min", { n: m }))))),
      check(t("rem_skip_b2b"), "skip_back_to_back"),
      check(t("rem_sound"), "sound"),
      h("label", { class: "row", style: { marginBottom: ".5rem" } }, t("rem_tone"),
        h("select", { style: { width: "auto" }, onChange: async (e) => { await save({ sound_kind: e.target.value }); previewSound(e.target.value); } },
          SOUND_IDS.map((id) => h("option", { value: id, selected: id === (cfg.sound_kind || "bell") }, t(`snd_${id}`))),
          mine.map((m) => h("option", { value: m.id, selected: m.id === cfg.sound_kind }, "♪ " + m.name))),
        h("button", { class: "btn small", type: "button", "aria-label": t("rem_tone_play"), title: t("rem_tone_play"), onClick: () => previewSound(cfg.sound_kind || "bell") }, icon("clock"), t("rem_tone_play"))),
      h("div", { class: "row", style: { marginBottom: ".5rem" } },
        h("label", { class: "btn small" }, icon("download"), t("rem_tone_add"), h("input", { type: "file", accept: ".wav,.mp3,audio/wav,audio/mpeg", hidden: true, onChange: async (e) => {
          const f = e.target.files[0]; e.target.value = ""; if (!f) return;
          const r = await guarded(async () => api.post("/api/reminders/sounds", { filename: f.name, data_b64: await readFileB64(f) }));
          if (r) { mine = r.mine; await save({ sound_kind: r.added }); previewSound(r.added); }
        } })),
        (cfg.sound_kind || "").startsWith("my:") ? h("button", { class: "btn small", type: "button", onClick: async () => {
          const r = await guarded(() => api.post("/api/reminders/sounds/remove", { id: cfg.sound_kind }));
          if (r) { mine = r.mine; cfg = await api.get("/api/reminders"); draw(); toast(t("rem_tone_removed")); }
        } }, icon("trash"), t("rem_tone_remove")) : null,
        h("span", { class: "muted small" }, t("rem_tone_hint"))),
      check(t("rem_prayer_on"), "prayer"),
      check(t("rem_tomorrow_on"), "tomorrow"),
      h("label", { class: "row", style: { marginBottom: ".5rem" } }, t("rem_tomorrow_at"), tmTime),
      check(t("rem_events"), "events_eve"),
      h("label", { class: "row", style: { marginBottom: ".5rem" } }, t("rem_events_at"), evTime),
      h("label", { class: "row", style: { marginBottom: ".5rem" } }, t("rem_ring"),
        h("select", { style: { width: "auto" }, onChange: (e) => save({ ring_seconds: +e.target.value }) },
          [15, 30, 60, 120, 300, 0].map((n) => h("option", { value: n, selected: n === (cfg.ring_seconds ?? 60) }, n === 0 ? t("rem_ring_until") : n < 60 ? t("rem_ring_s", { n }) : t("rem_min", { n: n / 60 }))))),
      mutedToday ? h("div", { class: "banner warn" }, icon("info"), h("div", { class: "grow" }, t("rem_muted_today")),
        h("button", { class: "btn small", onClick: () => save({ muted_date: "" }) }, t("rem_unmute"))) : null,
      h("div", { class: "row" }, h("button", { class: "btn", onClick: () => testReminder(cfg.sound) }, icon("clock"), t("rem_test"))),
      bg && (bg.support.tray)
        ? h("div", { class: "bg-box" }, h("b", {}, t("bg_title")),
            h("label", { class: "row" }, h("input", { type: "checkbox", checked: bg.keep_running, onChange: (e) => saveBg({ keep_running: e.target.checked }) }), t("bg_keep")),
            bg.support.autostart ? h("label", { class: "row" }, h("input", { type: "checkbox", checked: bg.autostart, onChange: (e) => saveBg({ autostart: e.target.checked }) }), t("bg_autostart")) : null,
            h("p", { class: "muted small" }, t("bg_note")))
        : h("p", { class: "muted small" }, t("rem_only_open")));
  }
  const saveBg = async (change) => { const r = await guarded(() => api.put("/api/background", change)); if (r) { bg = r; draw(); toast(t("saved")); } };
  Promise.all([guarded(() => api.get("/api/reminders")), guarded(() => api.get("/api/background"))]).then(async ([r, b]) => { if (r) { cfg = r; bg = b; mine = await mySounds().catch(() => []); draw(); } });
  return box;
}

// Settings > My reminders: things the teacher wants to be reminded of, once or every week.
// How long until it rings (ms), or null if it never will (a one-time reminder whose time has passed).
export function msUntilRing(a, now = new Date()) {
  const [hh, mm] = a.time.split(":").map(Number);
  const at = (d) => { const x = new Date(d); x.setHours(hh, mm, 0, 0); return x; };
  if (!a.days.length) { const [y, mo, d] = a.date.split("-").map(Number); const x = at(new Date(y, mo - 1, d)); return x > now ? x - now : null; }
  for (let i = 0; i < 8; i++) { const d = new Date(now); d.setDate(now.getDate() + i); const x = at(d); if (a.days.includes(WEEK[d.getDay()]) && x > now) return x - now; }
  return null;
}
export function howLong(ms) {
  const min = Math.floor(ms / 60000), d = Math.floor(min / 1440), hr = Math.floor((min % 1440) / 60), m = min % 60;
  const parts = [d ? t("al_d", { n: d }) : "", hr ? t("al_h", { n: hr }) : "", m && !d ? t("al_m", { n: m }) : ""].filter(Boolean);
  return parts.length ? parts.join(t("al_and")) : t("al_lt1");
}
const WEEK = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export function alarmsPanel() {
  const box = h("div", { class: "panel" });
  let data = null;
  const text = h("input", { type: "text", maxlength: 160, placeholder: t("alarm_text_ph"), "aria-label": t("alarm_text_ph"), onInput: () => text.classList.remove("bad") });
  const time = timeInput12("08:00");
  const date = dateField({ label: t("alarm_date"), value: todayIso() });
  const days = new Set();
  const dayBtns = WEEK.slice(0, 5).map((d) => h("button", { type: "button", class: "chip", "aria-pressed": "false", onClick: (e) => {
    days.has(d) ? days.delete(d) : days.add(d); e.currentTarget.classList.toggle("on", days.has(d)); e.currentTarget.setAttribute("aria-pressed", String(days.has(d)));
    date.style.display = days.size ? "none" : "";
  } }, t(`day_${d}`)));
  let editing = null;   // the reminder being changed (the same form is used)
  const reset = () => { editing = null; text.value = ""; text.classList.remove("bad"); days.clear(); dayBtns.forEach((b) => { b.classList.remove("on"); b.setAttribute("aria-pressed", "false"); }); date.style.display = ""; };
  const reload = async () => { const r = await guarded(() => api.get("/api/alarms")); if (r) data = r; };
  const add = async () => {
    if (!text.value.trim()) { text.classList.add("bad"); text.focus(); toast(t("alarm_need_text"), "warn"); return; }
    const body = { text: text.value, time: time.value, days: [...days], date: date.value };
    const wasEditing = editing;
    const r = await guarded(() => (wasEditing ? api.post(`/api/alarms/${wasEditing}/update`, body) : api.post("/api/alarms", body)));
    if (!r) {   // e.g. the reminder was deleted while it was open: close the form and show what is really there
      if (wasEditing) { await reload(); reset(); draw(); }
      return;
    }
    const a = wasEditing ? r.items.find((x) => x.id === wasEditing) : r.items.find((x) => x.text === body.text.replace(/\s+/g, " ").trim() && x.time === body.time);
    data = r; reset(); draw();
    const ms = a && !a.done ? msUntilRing(a) : null;
    toast(ms === null ? t("alarm_rings_past") : t("alarm_rings_in", { when: howLong(ms) }), ms === null ? "warn" : "ok");
  };
  const edit = (a) => {
    editing = a.id; text.value = a.text; text.classList.remove("bad"); time.value = a.time; days.clear(); a.days.forEach((d) => days.add(d));
    date.value = a.done || !a.date ? todayIso() : a.date;   // a finished one gets today's date, so saving it brings it back
    dayBtns.forEach((b, i) => { const on = days.has(WEEK[i]); b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on)); }); date.style.display = days.size ? "none" : "";
    draw(); text.focus();
  };
  const act = async (fn, id) => {
    const r = await guarded(fn);
    if (!r) return;
    data = r;
    if (id && editing === id && !r.items.some((x) => x.id === id)) reset();   // the one being edited was just deleted
    draw();
  };
  const when = (a) => a.days.length ? t("alarm_every", { days: a.days.map((d) => t(`day_${d}`)).join("، ") }) : t("alarm_on", { date: a.date });

  function row(a) {
    const state = a.done ? "done" : a.enabled ? "on" : "off";
    const ms = state === "on" ? msUntilRing(a) : null;
    return h("tr", { class: `alarm-row ${state}${editing === a.id ? " now-editing" : ""}` },
      h("td", { class: "c-chk" }, h("input", { type: "checkbox", checked: state === "on", disabled: state === "done", "aria-label": t("alarm_on_off"),
        onChange: (e) => act(() => api.post(`/api/alarms/${a.id}/update`, { enabled: e.target.checked })) })),
      h("td", {}, h("b", {}, a.text), h("div", { class: "small muted" }, when(a), ms !== null ? h("span", { class: "alarm-next" }, ` · ${t("alarm_rings_in", { when: howLong(ms) })}`) : null)),
      h("td", {}, h("span", { class: `alarm-tag ${state}` }, t(state === "on" ? "alarm_live" : state === "done" ? "alarm_done" : "alarm_off"))),
      h("td", { dir: "ltr", style: { fontWeight: 700 } }, fmt12(a.time)),
      h("td", { class: "c-act" }, h("button", { class: "btn icon ghost", "aria-label": t("alarm_edit"), title: t("alarm_edit"), onClick: () => edit(a) }, icon("edit")),
        h("button", { class: "btn icon ghost", "aria-label": t("remove"), onClick: () => act(() => api.post(`/api/alarms/${a.id}/delete`, {}), a.id) }, icon("trash"))));
  }
  const table = (list) => h("div", { class: "paper" }, h("table", { class: "tasks-table" }, h("tbody", {}, list.map(row))));

  function draw() {
    const live = data.items.filter((a) => a.enabled && !a.done).sort((a, b) => (msUntilRing(a) ?? 9e15) - (msUntilRing(b) ?? 9e15));
    const rest = data.items.filter((a) => !(a.enabled && !a.done)).sort((a, b) => a.time.localeCompare(b.time));
    const editedText = editing ? data.items.find((x) => x.id === editing)?.text || "" : "";
    box.replaceChildren(h("h3", {}, t("alarm_title")), h("p", { class: "muted" }, t("alarm_lead")),
      h("h4", { class: "alarm-sec" }, t("alarm_sec_on"), h("span", { class: "alarm-count" }, String(live.length))),
      live.length ? table(live) : h("p", { class: "muted small" }, t("alarm_none")),
      rest.length ? h("div", { class: "alarm-rest" },
        h("h4", { class: "alarm-sec" }, t("alarm_sec_rest"), h("span", { class: "alarm-count" }, String(rest.length)), h("span", { class: "grow" }),
          rest.some((a) => a.done) ? h("button", { class: "btn small ghost", onClick: () => act(() => api.post("/api/alarms/clear-done", {})) }, icon("trash"), t("alarm_clear_done")) : null),
        table(rest)) : null,
      h("div", { class: `alarm-form${editing ? " editing" : ""}` },
        editing ? h("div", { class: "alarm-edit-head" }, icon("edit"), h("b", {}, t("alarm_editing", { what: editedText }))) : h("h4", { class: "alarm-sec" }, t("alarm_new")),
        h("div", { class: "alarm-add" }, text, time),
        h("div", { class: "alarm-days" }, h("span", { class: "muted small" }, t("alarm_repeat")), h("div", { class: "row" }, dayBtns, date)),
        h("div", { class: "row" }, h("button", { class: "btn primary", onClick: add }, icon(editing ? "check" : "plus"), editing ? t("alarm_save") : t("t_add")),
          editing ? h("button", { class: "btn ghost", onClick: () => { reset(); draw(); } }, t("cancel")) : null)));
  }
  reload().then(() => { if (data) draw(); });
  return box;
}
