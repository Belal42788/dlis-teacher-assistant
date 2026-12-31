import { h, icon, toast, readFileB64, confirmBox } from "../dom.js";
import { needBanner } from "../components/needs.js";
import { api, guarded } from "../api.js";
import { t, getLang } from "../i18n.js";
import { asciiDigits, markBox } from "../numerals.js";
import { hubTabs } from "../components/hubtabs.js";
import { roomLabel, triName, fmtShort } from "../labels.js";
import { partLabel, partName, openPartsEditor } from "../components/grade_parts_editor.js";
import { printRegister } from "../components/paper_register.js";

// Whether the "cells still empty" counter also counts the empty boxes of absent students. Their marks are optional, so the default counts only the cells that need filling; set true to count every box.
const COUNT_ABSENT_EMPTY = false;
const memo = { room: "", tri: null, week: null, fullParts: {} };
// which parts the "full mark" button fills: what the teacher ticked, and until then every part (the quiz too)
const wantFull = (p) => (p.key in memo.fullParts ? memo.fullParts[p.key] : true);

// Weekly marks of one class: typed here (every change is saved), filled with the full mark for everyone except the absent,
// or taken from an LMS file; then sent to the parents' portal.
export async function renderGrades(root) {
  const [structure, ov] = await Promise.all([api.get("/api/structure"), api.get("/api/overview")]);
  const rooms = structure.rooms, tris = ov.trimesters.filter((x) => x.weeks.length), pos = ov.position;
  const tabs = hubTabs("classes", "grades");
  if (!rooms.length || !tris.length) {
    root.replaceChildren(h("div", { class: "page" }, tabs, needBanner(rooms.length > 0)));
    return;
  }
  if (!rooms.some((r) => r.id === memo.room)) memo.room = rooms[0].id;
  if (memo.tri === null || !tris.some((x) => x.index === memo.tri)) memo.tri = pos.state === "in_term" ? pos.trimester : tris[0].index;
  if (memo.week === null) memo.week = pos.state === "in_term" ? pos.week : 1;
  const triObj = () => tris.find((x) => x.index === memo.tri) || tris[0];

  const roomSel = h("select", { "aria-label": t("d_class"), onChange: () => switchTo(() => { memo.room = roomSel.value; }) }, rooms.map((r) => h("option", { value: r.id }, roomLabel(r, structure))));
  const triSel = h("select", { "aria-label": t("d_trimester"), onChange: () => switchTo(() => { memo.tri = +triSel.value; memo.week = 1; drawWeeks(); }) }, tris.map((x) => h("option", { value: x.index }, triName(x.name))));
  const weekSel = h("select", { "aria-label": t("d_week"), onChange: () => switchTo(() => { memo.week = +weekSel.value; }) });
  function drawWeeks() {
    weekSel.replaceChildren(triObj().weeks.map((w) => h("option", { value: w.number }, `${t("week_n", { n: w.label || w.number })} · ${fmtShort(w.start)} → ${fmtShort(w.end)}`)));
    if (!triObj().weeks.some((w) => w.number === memo.week)) memo.week = 1;
    weekSel.value = memo.week;
  }
  roomSel.value = memo.room; triSel.value = memo.tri; drawWeeks();

  const plabel = partLabel;   // e.g. "Behavior (10)" / "السلوك (10)": the number is the part's own mark
  const box = h("div", {}), badBanner = h("div", { class: "banner bad", role: "alert", hidden: true }), status = h("span", { class: "muted small" }), uploaded = h("span", { class: "muted small" });
  // «not sent yet»: stays on screen after a failed send (no internet, server said no) and goes only when a send of this very sheet lands
  const unsent = h("div", { class: "banner warn", role: "alert", hidden: true }, icon("warn"), h("div", {}, t("gr_not_sent")));
  let unsentFor = "";
  const sheetKey = () => `${memo.room}|${memo.tri}|${memo.week}`;
  let data = null, inputs = [];

  const num = (v) => { v = asciiDigits(v).replace(",", "."); return v === "" || isNaN(+v) ? null : +v; };
  const valid = (el) => (el.getAttribute("aria-invalid") === "true" ? "" : asciiDigits(el.value));      // a wrong mark is not sent; everything else is
  const collect = () => ({ room_id: data.room_id, trimester: data.trimester, week: data.week, lms_max: num(lmsMax.value) || 0,
    rows: inputs.map((r) => ({ name: r.name, absent: r.abs.checked, marks: Object.fromEntries([...Object.entries(r.parts).map(([k, el]) => [k, valid(el)]), ["lms", r.lms ? valid(r.lms) : ""]].filter(([, v]) => v !== "")) })) });
  let timer = null, loadSeq = 0, saving = Promise.resolve(true);
  const later = () => { outOfRange(); recompute(); status.textContent = "…"; clearTimeout(timer); timer = setTimeout(save, 700); };      // a wrong mark is flagged the moment it is typed
  // A mark outside its range is marked in red and nothing is sent until it is fixed (the server refuses the whole sheet for one bad mark).
  function outOfRange() {
    let bad = 0;
    inputs.forEach((r) => {
      const all = [...Object.entries(r.parts).map(([k, el]) => [el, data.parts.find((p) => p.key === k).max]), ...(r.lms ? [[r.lms, +lmsMax.value || 100]] : [])];
      all.forEach(([el, max]) => { const v = num(el.value), isBad = el.value !== "" && (v === null || v < 0 || v > max); el.setAttribute("aria-invalid", String(isBad)); el.title = isBad ? t("gr_max_is", { n: max }) : ""; if (isBad) bad++; });
    });
    badBanner.hidden = !bad;
    if (bad) badBanner.replaceChildren(icon("warn"), h("div", {}, t("gr_bad_banner", { n: bad })));
    return bad;
  }
  // Saves what is on the screen for the sheet it was loaded for; true when it is saved (or there is nothing to save).
  function save() {
    clearTimeout(timer); timer = null;
    saving = saving.then(async () => {
      if (!data) return true;
      const bad = outOfRange();                              // the wrong marks stay on the screen in red; the rest of the sheet is saved
      const r = await guarded(() => api.put("/api/grades", collect()));
      if (!r) { status.textContent = t("gr_not_saved"); return false; }
      if (r.room_id === data.room_id && r.trimester === data.trimester && r.week === data.week) { data = r; status.textContent = bad ? t("gr_out_of_range") : t("gr_saved"); recompute(); }
      return !bad;
    });
    return saving;
  }
  // Changing class / trimester / week first saves the old one; a sheet that cannot be saved stays on the screen (nothing typed is lost).
  async function switchTo(change) {
    if (timer || data) { if (!(await save())) { roomSel.value = memo.room; triSel.value = memo.tri; weekSel.value = memo.week; toast(t("gr_fix_first"), "error"); return; } }
    change(); load();
  }
  const lmsMax = markBox(h, { style: { width: "5em" }, "aria-label": t("gr_lms_max"), onChange: later });

  // The side panel and the totals. An absent student's marks are kept and counted like everybody else's.
  function recompute() {
    const full = data.parts.reduce((a, p) => a + p.max, 0);
    let sum = 0, n = 0, empty = 0, cells = 0, absent = 0, hi = null, lo = null;
    inputs.forEach((r) => {
      const boxes = Object.values(r.parts), okBox = (el) => el.getAttribute("aria-invalid") !== "true";
      const typed = boxes.some((el) => el.value !== "" && okBox(el));
      const tot = Math.round(boxes.reduce((a, el) => a + (okBox(el) ? num(el.value) || 0 : 0), 0) * 100) / 100;      // a wrong mark is not in the total
      r.total.textContent = typed ? String(tot) : "—";        // nothing marked yet is a dash, not a zero score (the Results page does the same)
      r.row.classList.toggle("abs", r.abs.checked);
      r.tag.hidden = !r.abs.checked;
      if (r.abs.checked) absent++;
      if (typed) { sum += tot; n++; if (!hi || tot > hi.v) hi = { v: tot, who: r.shown }; if (!lo || tot < lo.v) lo = { v: tot, who: r.shown }; }
      if (!r.abs.checked || COUNT_ABSENT_EMPTY) { cells += boxes.length; empty += boxes.filter((el) => el.value === "").length; }
    });
    const mean = n ? Math.round((sum / n) * 10) / 10 : null;
    side.avg.textContent = mean === null ? "—" : String(mean);
    side.avgOf.textContent = t("gr_of", { n: full });
    side.avgBar.style.width = mean === null || !full ? "0" : `${Math.min(100, (mean / full) * 100)}%`;
    side.hi.textContent = hi ? String(hi.v) : "—"; side.hiWho.textContent = hi ? hi.who : "";
    side.lo.textContent = lo ? String(lo.v) : "—"; side.loWho.textContent = lo ? lo.who : "";
    side.abs.textContent = String(absent); side.absOf.textContent = t("gr_of", { n: inputs.length });
    side.absNote.hidden = !absent;
    side.empty.textContent = String(cells - empty); side.emptyOf.textContent = t("gr_of", { n: cells });
    side.emptyBar.style.width = cells ? `${((cells - empty) / cells) * 100}%` : "0";
    side.emptyCard.classList.toggle("done", cells > 0 && empty === 0);
    side.emptyLabel.textContent = cells > 0 && empty === 0 ? t("gr_all_filled") : t("gr_filled_cells");
  }
  const stat = (cls) => h("b", { class: cls });
  const side = { avg: stat("gr-big"), avgOf: h("span", { class: "muted small" }), avgBar: h("i", {}), hi: stat("gr-big"), hiWho: h("span", { class: "muted small gr-who" }),
    lo: stat("gr-big"), loWho: h("span", { class: "muted small gr-who" }), abs: stat("gr-big"), absOf: h("span", { class: "muted small" }), absNote: h("p", { class: "gr-ok small" }, icon("check"), " ", t("gr_absent_kept")),
    empty: stat("gr-big"), emptyOf: h("span", { class: "muted small" }), emptyBar: h("i", {}), emptyLabel: h("span", { class: "muted small" }) };
  side.emptyCard = h("div", { class: "gr-card gr-empty" }, side.emptyLabel, h("div", { class: "gr-num" }, side.empty, side.emptyOf), h("div", { class: "gr-bar" }, side.emptyBar));

  function draw() {
    const hasLms = data.students.some((s) => s.marks.lms !== undefined) || data.lms_max;
    lmsMax.value = data.lms_max || "";
    inputs = data.students.map((s) => {
      const shown = getLang() === "en" && s.en ? s.en : s.name;
      const parts = Object.fromEntries(data.parts.map((p) => [p.key, markBox(h, { value: s.marks[p.key] ?? "", class: "gr-in", "aria-label": plabel(p), onInput: later })]));
      const abs = h("input", { type: "checkbox", checked: s.absent, tabindex: "-1", "aria-label": t("gr_absent"), onChange: () => { later(); recompute(); } });      // out of the Tab order: Tab moves from mark to mark
      const lms = hasLms ? markBox(h, { value: s.marks.lms ?? "", class: "gr-in", "aria-label": t("gr_lms"), onInput: later }) : null;
      const total = h("b", {});
      const tag = h("span", { class: "gr-tag", hidden: true }, t("gr_absent"));
      const row = h("tr", {}, h("td", { class: "c-chk" }, abs), h("td", { class: "gr-name" }, shown, " ", tag), ...data.parts.map((p) => h("td", {}, parts[p.key])), lms ? h("td", {}, lms) : null, h("td", { class: "gr-tot" }, total));
      return { name: s.name, shown, abs, parts, lms, total, tag, row };
    });
    // Enter and the up/down arrows go along the same column, the left/right arrows go across (Tab does too); a box is selected when it is entered, so typing replaces what was there
    const keys = [...data.parts.map((p) => p.key), ...(hasLms ? ["lms"] : [])];
    inputs.forEach((r, i) => keys.forEach((k) => {
      const el = k === "lms" ? r.lms : r.parts[k];
      el.addEventListener("focus", () => el.select());
      el.addEventListener("keydown", (e) => {
        const cell = (row, key) => { const r2 = inputs[row]; return r2 && (key === "lms" ? r2.lms : r2.parts[key]); };
        const rtl = getComputedStyle(document.documentElement).direction === "rtl";
        let to = null;
        if (e.key === "Enter" || e.key === "ArrowDown") to = cell(i + (e.shiftKey ? -1 : 1), k);
        else if (e.key === "ArrowUp") to = cell(i - 1, k);
        else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && el.selectionStart === 0 && el.selectionEnd === el.value.length) {     // sideways only while the whole value is selected, so the caret still moves inside a number
          const step = (e.key === "ArrowLeft") === rtl ? 1 : -1, j = keys.indexOf(k) + step;
          to = j >= 0 && j < keys.length ? cell(i, keys[j]) : null;
        } else return;
        e.preventDefault();
        if (to) to.focus();
      });
    }));
    const partBoxes = Object.fromEntries(data.parts.map((p) => [p.key, h("input", { type: "checkbox", checked: wantFull(p), onChange: (e) => { memo.fullParts[p.key] = e.target.checked; } })]));
    box.replaceChildren(
      h("div", { class: "panel" },
        h("details", { class: "fold", open: true }, h("summary", {}, t("gr_tools")),
          h("div", { class: "row small", style: { flexWrap: "wrap", margin: ".4rem 0" } }, h("span", {}, t("gr_full_parts")), data.parts.map((p) => h("label", { class: "row" }, partBoxes[p.key], plabel(p)))),
          h("div", { class: "row", style: { flexWrap: "wrap" } },
            h("button", { class: "btn primary", onClick: () => { inputs.forEach((r) => { if (r.abs.checked) return; data.parts.forEach((p) => { if (wantFull(p)) r.parts[p.key].value = p.max; }); }); later(); recompute();
              const left = data.parts.filter((p) => !wantFull(p)).map(partName);
              toast(left.length ? t("gr_filled_left", { parts: left.join("، ") }) : t("gr_filled")); } }, icon("check"), t("gr_full")),
            h("button", { class: "btn", onClick: async () => { if (!(await confirmBox(t("gr_clear_confirm"), { okLabel: t("gr_clear") }))) return; inputs.forEach((r) => { Object.values(r.parts).forEach((el) => { el.value = ""; }); if (r.lms) r.lms.value = ""; }); later(); recompute(); } }, icon("trash"), t("gr_clear")),
            h("button", { class: "btn", onClick: async () => {      // the paper register of this class and week, to fill by hand
              const settings = await guarded(() => api.get("/api/settings")); if (!settings) return;
              printRegister({ data, room: roomLabel(rooms.find((r) => r.id === memo.room), structure), settings, term: triName(triObj().name), week: triObj().weeks.find((w) => w.number === memo.week) });
            } }, icon("file"), t("gr_paper")),
            h("label", { class: "btn" }, icon("download"), t("gr_import"), h("input", { type: "file", accept: ".xlsx,.csv,.txt", hidden: true, onChange: async (e) => {
              const f = e.target.files[0]; if (!f) return; e.target.value = "";
              if (!(await save())) { toast(t("gr_fix_first"), "error"); return; }       // the import redraws the sheet: what was typed must be saved first
              const r = await guarded(async () => api.post("/api/grades/import", { room_id: memo.room, trimester: memo.tri, week: memo.week, filename: f.name, data_b64: await readFileB64(f), max: num(lmsMax.value) || 0 }));
              if (r) { data = r; draw(); toast(t("gr_imported", { n: r.imported })); if (r.unmatched.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_unmatched", { n: r.unmatched.length }), ": ", r.unmatched.slice(0, 8).join("، ")))); if (r.ambiguous?.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_ambiguous", { n: r.ambiguous.length }), ": ", r.ambiguous.slice(0, 8).join("، ")))); if (r.invalid?.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_invalid", { n: r.invalid.length }), ": ", r.invalid.slice(0, 8).join("، ")))); }
            } })),
            h("label", { class: "row small" }, t("gr_lms_max"), lmsMax)),
          h("p", { class: "muted small" }, t("gr_lms_hint")))),
      badBanner, unsent,
      h("div", { class: "panel" },
        h("div", { class: "gr-layout" },
          h("div", { class: "gr-gridwrap" },
            h("table", { class: "tasks-table gr-table" },
              h("thead", {}, h("tr", {}, h("th", { class: "c-chk" }, t("gr_absent")), h("th", {}, t("students")),
                ...data.parts.map((p) => h("th", { class: "gr-h" }, partName(p), h("small", {}, t("gr_of", { n: p.max })))),
                hasLms ? h("th", { class: "gr-h" }, t("gr_lms")) : null,
                h("th", { class: "gr-h gr-tot" }, t("gr_total"), h("small", {}, t("gr_of", { n: data.parts.reduce((a, p) => a + p.max, 0) }))))),
              h("tbody", {}, inputs.map((r) => r.row)))),
          h("aside", { class: "gr-side", "aria-label": t("gr_summary") },
            h("div", { class: "row" }, h("h3", { class: "grow" }, t("gr_summary")), h("span", { class: "muted small" }, t("gr_n_students", { n: inputs.length }))),
            h("div", { class: "gr-card" }, h("span", { class: "muted small" }, t("gr_avg_class")), h("div", { class: "gr-num" }, side.avg, side.avgOf), h("div", { class: "gr-bar" }, side.avgBar)),
            h("div", { class: "gr-two" },
              h("div", { class: "gr-card" }, h("span", { class: "muted small" }, t("gr_highest")), side.hi, side.hiWho),
              h("div", { class: "gr-card" }, h("span", { class: "muted small" }, t("gr_lowest")), side.lo, side.loWho)),
            h("div", { class: "gr-card" }, h("span", { class: "muted small" }, t("gr_absences")), h("div", { class: "gr-num" }, side.abs, side.absOf), side.absNote),
            side.emptyCard,
            h("p", { class: "muted small gr-keys" }, h("kbd", {}, "Tab"), " ", t("gr_next_box"), " · ", h("kbd", {}, "Enter"), " ", t("gr_box_below")),
            data.role === "teacher" || data.role === "admin"
              ? h("button", { class: "btn primary gr-send", onClick: () => guarded(async () => {
                if (!(await save())) { toast(t("gr_fix_first"), "error"); return; }      // never send older marks than the ones on the screen
                let r;
                try { r = await api.post("/api/grades/upload", { room_id: memo.room, trimester: memo.tri, week: memo.week }); }
                catch (e) { unsentFor = sheetKey(); unsent.hidden = false; throw e; }      // guarded shows the reason; the banner stays until a send lands
                unsentFor = ""; unsent.hidden = true;
                toast(t("gr_sent", { n: r.sent })); if (r.refused?.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_refused", { n: r.refused.length }), ": ", r.refused.slice(0, 8).join("، ")))); if (r.missing.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_missing", { n: r.missing.length }), ": ", r.missing.slice(0, 8).join("، ")))); if (r.ambiguous?.length) box.prepend(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("gr_ambiguous", { n: r.ambiguous.length }), ": ", r.ambiguous.slice(0, 8).join("، ")))); data.uploaded = new Date().toISOString().slice(0, 10); uploaded.textContent = t("gr_uploaded_on", { d: data.uploaded });
              }) }, icon("send"), t("gr_upload"))
              : h("p", { class: "muted small" }, t("gr_need_login"), " ", h("a", { href: "#/settings" }, t("nav_settings"))))),
        h("div", { class: "row", style: { marginTop: ".6rem" } }, status, h("span", { class: "grow" }), uploaded)));
    uploaded.textContent = data.uploaded ? t("gr_uploaded_on", { d: data.uploaded }) : "";
    unsent.hidden = unsentFor !== sheetKey();
    recompute();
  }
  async function load() {
    const mine = ++loadSeq;                                   // answers can arrive in another order than they were asked: only the last one counts
    const r = await guarded(() => api.get(`/api/grades?room=${memo.room}&tri=${memo.tri}&week=${memo.week}`));
    if (r && mine === loadSeq) { data = r; status.textContent = ""; draw(); }
  }
  root.replaceChildren(h("div", { class: "page wide" }, tabs,
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("gr_title")), h("p", {}, t("gr_lead"))),
      h("button", { class: "btn", onClick: async () => { await save(); openPartsEditor(() => load()); } }, icon("edit"), t("gp_open"))),
    h("div", { class: "panel sticky-pick" }, h("div", { class: "pick-row" }, h("label", {}, h("span", { class: "label" }, t("d_class")), roomSel),
      h("label", {}, h("span", { class: "label" }, t("d_trimester")), triSel), h("label", {}, h("span", { class: "label" }, t("d_week")), weekSel))),
    box));
  await load();
}
