import { h, icon, confirmBox, passBox } from "./dom.js";
import { api, guarded, ApiError } from "./api.js";
import { t, setLang } from "./i18n.js";
import { state } from "./state.js";
import { DAYS, dayName, subjectLabel } from "./labels.js";
import { pickFolder } from "./components/folder_picker.js";
import { classPicker } from "./components/class_picker.js";
import { pullButton } from "./components/school_classes.js";
import { timetableEditor } from "./components/timetable_editor.js";
import { calendarEditor } from "./components/calendar_editor.js";
import { choiceRow } from "./components/choice_row.js";
import { importOldDialog } from "./pages/settings.js";

// First-run guide: language -> folder -> about you -> classes -> timetable -> calendar -> done.
const ORDER = ["language", "folder", "account", "about", "classes", "timetable", "calendar", "done"];

export function startWizard(root, onFinished, startAt) {
  let idx = Math.max(0, ORDER.indexOf(startAt || "language"));
  const view = { collect: null, next: null, nextLabel: null, hideBack: false, skippable: false };

  async function show(step) {
    document.getElementById("toasts").replaceChildren();
    idx = ORDER.indexOf(step);
    Object.assign(view, { collect: null, next: null, nextLabel: null, hideBack: false, skippable: false });
    const body = await STEPS[step](view);
    draw(step, body);
  }

  function draw(step, body) {
    const shown = ORDER.slice(1, -1); // steps users see numbered
    root.replaceChildren(h("div", { class: "wiz" },
      h("div", { class: "wiz-top" },
        h("span", { class: "mark" }, h("img", { src: "/resources/logo-mark.png", alt: "" })), h("b", {}, t("app_name")),
        step !== "language" && step !== "done" ? h("ol", { class: "steps", "aria-label": t("steps") },
          shown.map((s, i) => h("li", { class: i + 1 === ORDER.indexOf(step) ? "now" : i + 1 < ORDER.indexOf(step) ? "done" : "", "aria-current": s === step ? "step" : null },
            h("b", {}, i + 1 < ORDER.indexOf(step) ? "✓" : i + 1), t(`step_${s}`)))) : null),
      h("div", { class: "wiz-body" }, h("div", { class: "wiz-card" }, body)),
      step === "language" ? h("div", {}) : h("div", { class: "wiz-foot" },
        view.hideBack ? h("span") : h("button", { class: "btn", onClick: () => show(ORDER[Math.max(1, idx - 1)]) }, icon("back"), t("back")),
        h("div", { class: "row" },
          view.skippable ? h("button", { class: "btn ghost", onClick: () => show(ORDER[idx + 1]) }, t("skip_for_now")) : null,
          view.next ? h("button", { class: "btn primary big", onClick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            const res = await guarded(async () => ({ r: await view.next() }));
            if (!res || res.r === "stay") btn.disabled = false;
            else if (res.r !== "stop") show(ORDER[idx + 1]);
          } }, view.nextLabel || t("next")) : null))));
    window.scrollTo(0, 0);
  }

  const STEPS = {
    async language() {
      const choose = async (lang) => { await api.put("/api/prefs", { language: lang }); await setLang(lang); state.boot.language = lang; show("folder"); };
      return h("div", {},
        h("img", { class: "hero-logo", src: "/resources/logo.png", alt: "DLIS" }),
        h("h1", {}, "مرحبًا · Welcome"),
        h("p", { class: "lead" }, "اختر اللغة · Choose your language"),
        h("div", { class: "lang-pick" },
          h("button", { lang: "ar", onClick: () => choose("ar") }, "العربية"),
          h("button", { lang: "en", onClick: () => choose("en") }, "English")));
    },

    async folder(v) {
      v.hideBack = true;
      let chosen = state.boot.data_folder || state.boot.suggested_folder;
      const box = h("div", { class: "folder-box" }, chosen);
      v.nextLabel = t("use_this_folder");
      v.next = async () => {
        const before = state.boot.data_folder || state.boot.suggested_folder;
        state.boot = await api.post("/api/data-folder", { path: chosen });
        if (state.boot.has_data && state.boot.setup_done) {
          // a folder that already holds a teacher's data opens THAT teacher's classes, marks and messages: on a shared computer say whose they are before going on
          const who = state.boot.settings?.teacher_name || "—";
          if (!(await confirmBox(t("folder_has_data", { name: who }), { okLabel: t("folder_open_it"), danger: false }))) {
            state.boot = await api.post("/api/data-folder", { path: before });
            return "stay";
          }
          onFinished(); return "stop";
        }
      };
      return h("div", {},
        h("h1", {}, t("folder_title")),
        h("p", { class: "lead" }, t("folder_lead")),
        box,
        h("div", { class: "row", style: { margin: "1rem 0" } },
          h("button", { class: "btn", onClick: async () => {
            const p = await pickFolder({ title: t("choose_folder"), start: chosen });
            if (p) { chosen = p; box.textContent = p; }
          } }, icon("folder"), t("choose_other_folder"))));         // the lead above already says everything; the second banner repeated it
    },

    // Work with the school server (sign in) or on this computer only (offline). Asked once; it can be changed in Settings.
    async account(v) {
      const c = await api.get("/api/cloud");
      const form = h("div", { class: "panel", hidden: true });
      const email = h("input", { type: "email", dir: "ltr", value: c.email, autocomplete: "username", required: true, "data-label": t("cl_email") }), pass = h("input", { type: "password", dir: "ltr", autocomplete: "current-password", required: true, "data-label": t("cl_pass") });
      const code = h("input", { type: "text", dir: "ltr", placeholder: "DLIS-…", required: true, "data-label": t("cl_code") });
      const known = c.configured;
      const status = h("p", { class: "muted small", role: "status" }), signBtn = h("button", { class: "btn primary", type: "button" }, t("cl_login"));
      form.append(...(known ? [c.school ? h("p", {}, h("b", {}, c.school)) : null] : [h("label", { class: "field" }, h("span", { class: "label" }, t("cl_code")), code), h("p", { class: "muted small" }, t("cl_code_ask"))]),
        h("label", { class: "field" }, h("span", { class: "label" }, t("cl_email")), email), h("label", { class: "field" }, h("span", { class: "label" }, t("cl_pass")), passBox(pass)), h("p", { class: "muted small" }, t("cl_forgot")),
        status, signBtn);
      // Enter works like the button (it is not a <form>), and the teacher SEES that something is happening: a bad connection takes up to 12 seconds to answer
      async function signIn() {
        if (signBtn.disabled) return;
        signBtn.disabled = true; signBtn.textContent = t("cl_testing"); status.textContent = t("wiz_connecting");
        const r = await guarded(async () => {
          if (!known) await api.post("/api/cloud/join", { code: code.value });
          await api.post("/api/cloud/login", { email: email.value, password: pass.value });
          show("about"); return true;
        });
        if (!r) { signBtn.disabled = false; signBtn.textContent = t("cl_login"); status.textContent = ""; }
      }
      signBtn.addEventListener("click", signIn);
      for (const inp of [email, pass, code]) inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); signIn(); } });
      return h("div", {},
        h("h1", {}, t("ac_title")), h("p", { class: "lead" }, t("ac_lead")),
        h("div", { class: "row" },
          h("button", { class: "btn primary big", onClick: () => { form.hidden = false; } }, icon("user"), t("ac_online")),
          h("button", { class: "btn big", onClick: () => guarded(async () => { await api.put("/api/cloud", { mode: "offline" }); show("about"); }) }, icon("folder"), t("ac_offline"))),
        h("p", { class: "muted small" }, t("ac_note")), form);
    },

    async about(v) {
      const s = await api.get("/api/settings");
      const locked = !!s.identity_locked;       // connected to a school: the name is the account's, there is no Ms/Mr to pick
      const subjects = state.boot.subjects;
      const known = subjects.some((x) => x.en === s.subject);
      const name = h("input", { type: "text", value: s.teacher_name, autocomplete: "name", "aria-required": "true", required: true, "data-label": t("your_name"), disabled: locked });
      const school = h("input", { type: "text", value: s.school_name });
      const titlePick = choiceRow(t("title_label"), [["mr", "title_mr"], ["ms", "title_ms"]], s.title);
      const subjSel = h("select", { required: true, "data-label": t("your_subject") }, h("option", { value: "" }, t("choose_subject")),
        subjects.map((x) => h("option", { value: x.en }, subjectLabel(x.en, subjects))), h("option", { value: "__other" }, t("other_subject")));
      subjSel.value = s.subject ? (known ? s.subject : "__other") : "";
      const other = h("input", { type: "text", value: known ? "" : s.subject, placeholder: t("type_subject"), required: true, "data-label": t("your_subject"), style: { marginTop: ".5rem", display: subjSel.value === "__other" ? "" : "none" } });
      subjSel.addEventListener("change", () => { other.style.display = subjSel.value === "__other" ? "" : "none"; });
      const days = new Set(s.working_days);
      const dayBox = h("div", { class: "row", role: "group", "aria-label": t("working_days") });
      const drawDays = () => dayBox.replaceChildren(...DAYS.map((d) => h("button", { class: `chip${days.has(d) ? " on" : ""}`, "aria-pressed": String(days.has(d)),
        onClick: () => { days.has(d) ? days.delete(d) : days.add(d); drawDays(); } }, dayName(d))));
      drawDays();
      v.next = async () => {
        const subject = subjSel.value === "__other" ? other.value.trim() : subjSel.value;
        if (!locked && !name.value.trim()) { name.focus(); throw new ApiError({ error: "need_name" }, 400); }
        if (!subject) { subjSel.focus(); throw new ApiError({ error: "need_subject" }, 400); }
        if (!days.size) throw new ApiError({ error: "need_days" }, 400);
        if (!locked && !titlePick.value) throw new ApiError({ error: "need_title" }, 400);
        state.settings = await api.put("/api/settings", { ...(locked ? {} : { teacher_name: name.value.trim(), title: titlePick.value }), school_name: school.value.trim(), subject, working_days: [...days] });
        state.boot.settings = state.settings;
      };
      return h("div", {},
        h("h1", {}, t("about_title")), h("p", { class: "lead" }, t("about_lead")),
        h("div", { class: "panel" },
          h("div", { class: "grid2" },
            h("label", { class: "field" }, h("span", { class: "label" }, t("your_name")), name),
            h("label", { class: "field" }, h("span", { class: "label" }, t("your_subject")), subjSel, other)),
          locked ? h("p", { class: "hint" }, icon("info"), " ", t("id_locked")) : h("div", { class: "field" }, h("span", { class: "label" }, t("title_label")), titlePick.el, h("span", { class: "hint" }, t("title_hint"))),
          h("label", { class: "field" }, h("span", { class: "label" }, t("school_name")), school),
          h("div", {}, h("span", { class: "label" }, t("working_days")), dayBox, h("span", { class: "hint" }, t("working_days_hint")))));
    },

    async classes(v) {
      state.structure = await api.get("/api/structure");
      const cl = await api.get("/api/cloud");
      if (cl.managed || (cl.signed_in && cl.role === "admin" && cl.mode === "online")) {        // connected to a school (the administration too): the classes come from the school, nothing is picked by hand
        v.skippable = true;
        return h("div", {}, h("h1", {}, t("classes_title")), h("p", { class: "lead" }, t("sc_wiz_lead")),
          h("div", { class: "panel" }, state.structure.rooms.length ? h("p", {}, t("sc_have", { n: state.structure.rooms.length })) : null, pullButton(async () => { state.structure = await api.get("/api/structure"); show("classes"); }, state.structure)));
      }
      const picker = classPicker({ presets: state.structure.presets, existing: state.structure.rooms });
      v.next = async () => {
        if (!picker.count()) throw new ApiError({ error: "need_class" }, 400);
        state.structure = await api.post("/api/structure/build", { selection: picker.value() });
      };
      const importLink = h("button", { class: "btn ghost", onClick: () => importOldDialog(async () => show("classes")) }, icon("upload"), t("import_old_link"));
      return h("div", {},
        h("h1", {}, t("classes_title")), h("p", { class: "lead" }, t("classes_lead")),
        h("div", { class: "panel" }, picker.el), h("div", { style: { marginTop: "1rem" } }, importLink));
    },

    async timetable(v) {
      if ((await api.get("/api/cloud")).managed) {        // connected to a school: the administration sets the timetable; it is taken from the school (Timetable page), not typed here
        v.skippable = true;
        return h("div", {}, h("h1", {}, t("timetable_title")), h("div", { class: "banner info" }, icon("info"), h("div", {}, h("b", {}, t("sm_note")), " · ", t("sm_note_lead"))));
      }
      state.structure = await api.get("/api/structure");
      const [tt, settings] = [await api.get("/api/timetable"), await api.get("/api/settings")];
      const ed = timetableEditor({ timetable: tt, structure: state.structure, workingDays: settings.working_days });
      v.skippable = true;
      v.next = async () => { await api.put("/api/timetable", ed.value()); };
      return h("div", {}, h("h1", {}, t("timetable_title")), h("p", { class: "lead" }, t("timetable_lead")), h("div", { class: "panel" }, ed.el));
    },

    async calendar(v) {
      if ((await api.get("/api/cloud")).managed) {
        v.skippable = true;
        return h("div", {}, h("h1", {}, t("calendar_title")), h("div", { class: "banner info" }, icon("info"), h("div", {}, h("b", {}, t("sm_note")), " · ", t("sm_note_lead"))));
      }
      let cal = await api.get("/api/calendar");
      const fresh = !cal.trimesters.some((x) => x.start);
      if (fresh) cal = await api.get("/api/school-calendar"); // everyone at DLIS uses the same official calendar
      const ed = calendarEditor({ calendar: cal });
      v.skippable = true;
      v.next = async () => { await api.put("/api/calendar", ed.value()); };
      return h("div", {}, h("h1", {}, t("calendar_title")), h("p", { class: "lead" }, t("calendar_lead")),
        fresh ? h("div", { class: "banner ok" }, icon("check"), h("div", {}, t("school_cal_loaded"))) : null, h("div", { class: "panel" }, ed.el));
    },

    async done(v) {
      await api.post("/api/setup/finish");
      v.hideBack = true;
      return h("div", {},
        h("h1", {}, t("done_title")), h("p", { class: "lead" }, t("done_lead")),
        h("div", { class: "row" },
          h("button", { class: "btn primary big", onClick: () => { location.hash = "#/today"; onFinished(); } }, t("go_to_today")),
          h("button", { class: "btn big", onClick: () => { location.hash = "#/classes"; onFinished(); } }, t("add_students_now"))));
    },
  };

  show(ORDER[idx]);
}
