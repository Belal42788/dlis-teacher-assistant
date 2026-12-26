import { getFontSize, setFontSize, getDensity, setDensity } from "../fontsize.js";
import { getMotion, setMotion } from "../motion.js";
import { h, icon, toast, modal } from "../dom.js";
import { api, guarded } from "../api.js";
import { t, setLang, getLang } from "../i18n.js";
import { state } from "../state.js";
import { DAYS, dayName, subjectLabel } from "../labels.js";
import { pickFolder } from "../components/folder_picker.js";
import { segTabs } from "../components/seg.js";
import { choiceRow } from "../components/choice_row.js";
import { aiPanel } from "../components/ai_panel.js";
import { promptEditor } from "../components/prompt_editor.js";
import { cloudPanel } from "../components/cloud_panel.js";
import { reminderPanel } from "../components/reminder_panel.js";
import { openWhatsNew } from "../components/whatsnew.js";
import { healthPanel } from "../components/health_panel.js";
import { yearEndPanel } from "../components/yearend_panel.js";

// Shared with the first-run guide.
export async function importOldDialog(done) {
  const folder = await pickFolder({ title: t("import_pick_folder"), confirmLabel: t("check_this_folder"), allowNew: false });
  if (!folder) return;
  const preview = await guarded(() => api.post("/api/import/legacy", { path: folder, dry_run: true }));
  if (!preview) return;
  modal({
    title: t("import_old_title"),
    body: h("div", {}, h("p", {}, t("import_found")),
      h("ul", {}, [`import_stat_rooms|${preview.rooms}`, `import_stat_grades|${preview.grades}`, `import_stat_students|${preview.students}`, `import_stat_dups|${preview.duplicates_removed}`]
        .map((s) => { const [k, n] = s.split("|"); return h("li", {}, t(k, { n })); })),
      h("p", { class: "muted small" }, t("import_safe"))),
    actions: [{ label: t("cancel") }, { label: t("import_now"), kind: "primary", onClick: async () => {
      const r = await guarded(() => api.post("/api/import/legacy", { path: folder }));
      if (!r) return false;
      toast(t("import_done")); done && done();
    } }],
  });
}

export async function renderSettings(root, { reloadApp }) {
  const [settings, boot] = await Promise.all([api.get("/api/settings"), api.get("/api/bootstrap")]);
  state.settings = settings; state.boot = boot;
  const subjects = boot.subjects;
  const known = subjects.some((x) => x.en === settings.subject);

  const locked = !!settings.identity_locked;       // connected to a school: the name is the account's (the administration wrote it), there is no Ms/Mr to pick
  const name = h("input", { type: "text", value: settings.teacher_name, required: true, "data-label": t("your_name"), disabled: locked });
  const schoolLocked = !!settings.school_locked;     // connected to a school: its name and working days are the school's
  const school = h("input", { type: "text", value: settings.school_name, disabled: schoolLocked });
  const titlePick = choiceRow(t("title_label"), [["mr", "title_mr"], ["ms", "title_ms"]], settings.title);
  const summerPick = choiceRow(t("sm_title"), [["auto", "sm_auto"], ["off", "sm_off"], ["on", "sm_on"]], settings.summer_time || "auto");
  const subjSel = h("select", { required: true, "data-label": t("your_subject") }, h("option", { value: "" }, t("choose_subject")),
    subjects.map((x) => h("option", { value: x.en }, subjectLabel(x.en, subjects))), h("option", { value: "__other" }, t("other_subject")));
  subjSel.value = settings.subject ? (known ? settings.subject : "__other") : "";
  const other = h("input", { type: "text", value: known ? "" : settings.subject, placeholder: t("type_subject"), required: true, "data-label": t("your_subject"), style: { marginTop: ".5rem", display: subjSel.value === "__other" ? "" : "none" } });
  subjSel.addEventListener("change", () => { other.style.display = subjSel.value === "__other" ? "" : "none"; });
  const days = new Set(settings.working_days);
  const dayBox = h("div", { class: "row" });
  const drawDays = () => dayBox.replaceChildren(...DAYS.map((d) => h("button", { class: `chip${days.has(d) ? " on" : ""}`, "aria-pressed": String(days.has(d)), disabled: schoolLocked || null, onClick: () => { days.has(d) ? days.delete(d) : days.add(d); drawDays(); } }, dayName(d))));
  drawDays();

  const backupOut = h("div", { class: "small", style: { marginTop: ".6rem" } });

  root.replaceChildren(h("div", { class: "page" },
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_settings")))),

    ...segTabs("settings", [
    ["me", t("about_you"), h("div", {}, h("div", { class: "panel" }, h("h3", {}, t("about_you")),
      h("div", { class: "grid2" },
        h("label", { class: "field" }, h("span", { class: "label" }, t("your_name")), name),
        h("label", { class: "field" }, h("span", { class: "label" }, t("your_subject")), subjSel, other)),
      locked ? h("p", { class: "hint" }, icon("info"), " ", t("id_locked")) : h("div", { class: "field" }, h("span", { class: "label" }, t("title_label")), titlePick.el, h("span", { class: "hint" }, t("title_hint"))),
      h("label", { class: "field" }, h("span", { class: "label" }, t("school_name")), school),
      h("div", { style: { marginBottom: "1rem" } }, h("span", { class: "label" }, t("working_days")), dayBox),
      schoolLocked ? h("p", { class: "hint" }, icon("info"), " ", t("school_locked")) : null,
      h("div", { class: "field" }, h("span", { class: "label" }, t("sm_title")), summerPick.el, h("span", { class: "hint" }, t("sm_hint"))),
      h("button", { class: "btn primary", onClick: async () => {
        const subject = subjSel.value === "__other" ? other.value.trim() : subjSel.value;
        if (!days.size) return toast(t("err_need_days"), "error");
        const r = await guarded(() => api.put("/api/settings", { ...(locked ? {} : { teacher_name: name.value.trim(), title: titlePick.value }), summer_time: summerPick.value, ...(schoolLocked ? {} : { school_name: school.value.trim(), working_days: [...days] }), subject }));
        if (r) { state.settings = r; toast(r.school_pushed === false ? t("st_not_pushed") : t("saved"), r.school_pushed === false ? "error" : "ok"); reloadApp(false); }
      } }, t("save"))),

    h("div", { class: "panel" }, h("h3", {}, t("language")),
      h("div", { class: "row" }, [["ar", "العربية"], ["en", "English"]].map(([code, label]) =>
        h("button", { class: `chip${getLang() === code ? " on" : ""}`, "aria-pressed": String(getLang() === code), lang: code, onClick: async () => {
          await api.put("/api/prefs", { language: code }); await setLang(code); state.boot.language = code; reloadApp(false);
        } }, label)))),
    h("div", { class: "panel" }, h("h3", {}, t("fs_title")), h("p", { class: "muted small" }, t("fs_hint")),
      (() => { const row = h("div", { class: "row" }); const draw = () => row.replaceChildren(...[["s", "fs_s"], ["m", "fs_m"], ["l", "fs_l"]].map(([v, k]) =>
        h("button", { class: `chip${getFontSize() === v ? " on" : ""}`, "aria-pressed": String(getFontSize() === v), onClick: () => { setFontSize(v); draw(); } }, t(k)))); draw(); return row; })()),
    h("div", { class: "panel" }, h("h3", {}, t("dn_title")), h("p", { class: "muted small" }, t("dn_hint")),
      (() => { const row = h("div", { class: "row" }); const draw = () => row.replaceChildren(...[["comfortable", "dn_comfortable"], ["compact", "dn_compact"]].map(([v, k]) =>
        h("button", { class: `chip${getDensity() === v ? " on" : ""}`, "aria-pressed": String(getDensity() === v), onClick: () => { setDensity(v); draw(); } }, t(k)))); draw(); return row; })()),
    h("div", { class: "panel" }, h("h3", {}, t("mo_title")), h("p", { class: "muted small" }, t("mo_hint")),
      (() => { const row = h("div", { class: "row" }); const draw = () => row.replaceChildren(...[["on", "mo_on"], ["off", "mo_off"]].map(([v, k]) =>
        h("button", { class: `chip${getMotion() === v ? " on" : ""}`, "aria-pressed": String(getMotion() === v), onClick: () => { setMotion(v); draw(); } }, t(k)))); draw(); return row; })()),
    h("div", { class: "panel" }, h("h3", {}, t("upd_set_title")), h("p", { class: "muted small" }, t("upd_set_hint")),
      (() => { const row = h("div", { class: "row" }); const draw = (on) => row.replaceChildren(...[[true, "upd_on"], [false, "upd_off"]].map(([v, k]) =>
        h("button", { class: `chip${on === v ? " on" : ""}`, "aria-pressed": String(on === v), onClick: async () => { const r = await guarded(() => api.post("/api/update/setting", { enabled: v })); if (r) draw(r.enabled); } }, t(k))));
        api.get("/api/update").then((u) => draw(u.enabled)).catch(() => draw(true)); return row; })(),
      h("div", { class: "row", style: { marginTop: ".6rem" } }, h("button", { class: "btn small", onClick: () => guarded(() => openWhatsNew()) }, icon("spark"), t("wn_open")))))],

    ["data", t("data_folder"), h("div", { class: "panel" }, h("h3", {}, t("data_folder")),
      h("p", { class: "muted" }, t("data_folder_hint")),
      h("div", { class: "folder-box", style: { marginBottom: ".9rem" } }, boot.data_folder),
      boot.conflicts.length ? h("div", { class: "banner warn" }, icon("warn"), h("div", {}, h("b", {}, t("conflicts_found", { n: boot.conflicts.length })), h("div", { class: "small" }, t("conflicts_help")),
        h("ul", { class: "small dir-ltr" }, boot.conflicts.slice(0, 5).map((c) => h("li", {}, c))))) : null,
      h("div", { class: "row" },
        h("button", { class: "btn", onClick: async () => {
          const p = await pickFolder({ title: t("choose_folder"), start: boot.data_folder });
          if (!p || p === boot.data_folder) return;
          const r = await guarded(() => api.post("/api/data-folder", { path: p }));
          if (r) { state.boot = r; toast(t("folder_changed")); reloadApp(true); }
        } }, icon("folder"), t("change_folder")),
        h("button", { class: "btn", onClick: async () => {
          const r = await guarded(() => api.post("/api/backup"));
          if (r) backupOut.replaceChildren(h("div", { class: "banner ok" }, icon("check"), h("div", {}, t("backup_done"), h("div", { class: "dir-ltr small" }, `Exports/${r.name}`), h("div", { class: "small muted" }, t("backup_checked", { n: r.files, size: Math.max(1, Math.round(r.bytes / 1024)) })))));
        } }, icon("download"), t("backup_now")),
        h("button", { class: "btn", onClick: () => importOldDialog(() => reloadApp(false)) }, icon("upload"), t("import_old_link"))),
      backupOut,
      h("h3", { style: { marginTop: "1.4rem" } }, t("df_title")), h("p", { class: "muted" }, t("df_lead")),
      h("ul", { class: "df-list" }, ["docs", "slides", "sheets", "students", "data", "backup"].map((k) => h("li", {}, h("b", {}, t(`df_${k}_h`)), h("div", { class: "small muted" }, t(`df_${k}`))))),
      h("p", { class: "small" }, t("df_benefit")))],

    ["health", t("hl_title"), healthPanel({ reloadApp })],

    ["year", t("ye_title"), yearEndPanel({ reloadApp })],

    ["rem", t("rem_title"), reminderPanel()],

    ["ai", t("ai_title"), h("div", {}, aiPanel(), await promptEditor())],
    ["cloud", t("cl_title"), cloudPanel()]]),

    h("div", { class: "about" }, h("img", { src: "/resources/logo.png", alt: "DLIS" }), h("p", { class: "muted small" }, `${t("app_name")} · v${boot.version}`))));
}
