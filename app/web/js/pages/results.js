import { h, icon, toast, confirmBox } from "../dom.js";
import { needBanner } from "../components/needs.js";
import { api, guarded } from "../api.js";
import { t, getLang } from "../i18n.js";
import { asciiDigits, markBox } from "../numerals.js";
import { hubTabs } from "../components/hubtabs.js";
import { roomLabel, triName } from "../labels.js";
import { partLabel } from "../components/grade_parts_editor.js";

const memo = { room: "", tri: null };
const show = (v) => (v === null || v === undefined ? "—" : String(v));

// The final result of one class in the teacher's subject: the weekly marks are averaged part by part (out of 85) and the teacher writes the last 15 marks.
// Nothing reaches the families until the administration publishes the class.
export async function renderResults(root) {
  const [structure, ov] = await Promise.all([api.get("/api/structure"), api.get("/api/overview")]);
  const rooms = structure.rooms, tris = ov.trimesters.filter((x) => x.weeks.length), pos = ov.position;
  const tabs = hubTabs("classes", "results");
  if (!rooms.length || !tris.length) {
    root.replaceChildren(h("div", { class: "page" }, tabs, needBanner(rooms.length > 0)));
    return;
  }
  if (!rooms.some((r) => r.id === memo.room)) memo.room = rooms[0].id;
  if (memo.tri === null || !tris.some((x) => x.index === memo.tri)) memo.tri = pos.state === "in_term" ? pos.trimester : tris[0].index;
  const roomSel = h("select", { "aria-label": t("d_class"), onChange: () => { memo.room = roomSel.value; load(); } }, rooms.map((r) => h("option", { value: r.id }, roomLabel(r, structure))));
  const triSel = h("select", { "aria-label": t("d_trimester"), onChange: () => { memo.tri = +triSel.value; load(); } }, tris.map((x) => h("option", { value: x.index }, triName(x.name))));
  roomSel.value = memo.room; triSel.value = memo.tri;
  const box = h("div", {}), status = h("span", { class: "muted small" });
  let data = null, finals = new Map(), timer = null, seq = 0;

  const collect = () => ({ room_id: data.room_id, trimester: data.trimester, finals: Object.fromEntries([...finals].map(([n, el]) => [n, asciiDigits(el.value)])) });
  const bad = () => { let n = 0; finals.forEach((el) => { const v = asciiDigits(el.value).replace(",", "."), isBad = v !== "" && (isNaN(+v) || +v < 0 || +v > data.final_of); el.setAttribute("aria-invalid", String(isBad)); if (isBad) n++; }); return n; };
  let saving = Promise.resolve(true);
  const save = () => {
    clearTimeout(timer); timer = null;
    saving = saving.then(async () => {
      if (!data) return true;
      if (bad()) { status.textContent = t("gr_out_of_range"); return false; }
      const r = await guarded(() => api.put("/api/results", collect()));
      if (!r) { status.textContent = t("gr_not_saved"); return false; }
      if (r.room_id === data.room_id && r.trimester === data.trimester) { data = r; status.textContent = t("gr_saved"); paintTotals(); }
      return true;
    });
    return saving;
  };
  const later = () => { status.textContent = "…"; clearTimeout(timer); timer = setTimeout(save, 700); };
  const cells = new Map();     // name -> { total, label } cells, refreshed after each save
  const paintTotals = () => data.students.forEach((s) => { const c = cells.get(s.name); if (c) { c.out.textContent = show(s.term); c.total.textContent = show(s.total); c.label.textContent = s.label ? s.label[getLang()] : "—"; } });

  async function load() {
    clearTimeout(timer); await saving;
    const mine = ++seq;
    const r = await guarded(() => api.get(`/api/results?room=${encodeURIComponent(memo.room)}&tri=${memo.tri}`));
    if (!r || mine !== seq) return;
    data = r; finals = new Map(); cells.clear();
    if (!r.students.length) { box.replaceChildren(h("p", { class: "muted" }, t("rs_no_students"))); return; }
    const parts = r.parts;
    const rows = r.students.map((s) => {
      const fin = markBox(h, { value: s.final === null ? "" : String(s.final), "aria-label": `${s.name} — ${t("rs_final_short")}`, style: { width: "5rem" }, onInput: later });
      finals.set(s.name, fin);
      const c = { out: h("td", { dir: "ltr" }), total: h("td", { dir: "ltr" }), label: h("td", {}) };
      cells.set(s.name, c);
      return h("tr", {}, h("td", {}, s.name), parts.map((p) => h("td", { dir: "ltr" }, show(s.parts[p.key] === null ? null : Math.round(s.parts[p.key] * 100) / 100))), c.out, h("td", {}, fin), c.total, c.label);
    });
    box.replaceChildren(
      r.role === "admin" ? h("div", { class: "row", style: { marginBottom: ".6rem" } }, h("a", { class: "btn", href: "#/resultsadmin" }, icon("settings"), t("ra_open"))) : null,
      h("p", { class: "muted small" }, t("rs_how", { n: r.weeks, a: r.term_of, b: r.final_of })),
      !parts.length ? h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("rs_no_marks"))) : null,
      h("div", { class: "tbl" }, h("table", { class: "tasks-table gr-table" },
        h("thead", {}, h("tr", {}, h("th", {}, t("students")), parts.map((p) => h("th", {}, partLabel(p))), h("th", {}, t("rs_out", { a: r.term_of })), h("th", {}, t("rs_final_of", { b: r.final_of })), h("th", {}, t("rs_total", { c: r.total_of })), h("th", {}, t("rs_label")))),
        h("tbody", {}, rows))),
      h("div", { class: "row", style: { marginTop: ".6rem" } }, status),
      r.role === "teacher" || r.role === "admin"
        ? h("div", {}, h("p", { class: "muted small" }, t("rs_upload_lead", { subject: r.subject })),
          h("button", { class: "btn primary", onClick: () => guarded(async () => {
            if (!(await save())) { toast(t("gr_fix_first"), "error"); return; }
            const o = await api.post("/api/results/upload", { room_id: memo.room, trimester: memo.tri });
            toast(t("rs_sent", { n: o.sent }));
            const note = (...kids) => { const b = h("div", { class: "banner warn" }, icon("warn"), h("div", {}, ...kids)); box.prepend(b); return b; };
            const removeBtn = (label, ask, body, banner) => h("button", { class: "btn small", style: { marginInlineStart: ".5rem" }, onClick: () => guarded(async () => {
              if (!(await confirmBox(ask, { danger: true }))) return;
              await api.post("/api/results/remove", { room_id: memo.room, trimester: memo.tri, ...body }); toast(t("rs_removed")); banner().remove();
            }) }, label);
            if (o.refused?.length) note(t("gr_refused", { n: o.refused.length }), ": ", o.refused.slice(0, 8).join("، "));
            if (o.missing.length) note(t("gr_missing", { n: o.missing.length }), ": ", o.missing.slice(0, 8).join("، "));
            if (o.ambiguous.length) note(t("gr_ambiguous", { n: o.ambiguous.length }), ": ", o.ambiguous.slice(0, 8).join("، "));
            if (o.no_average.length) note(t("rs_no_average", { n: o.no_average.length }), ": ", o.no_average.slice(0, 8).join("، "));
            for (const old of o.also_sent_as) { let b; b = note(t("rs_also_sent", { list: old, subject: o.subject }), removeBtn(t("rs_remove_old"), t("rs_remove_old_confirm", { subject: old }), { subject: old }, () => b)); }
            if (o.orphans.length) { let b; b = note(t("rs_orphans", { n: o.orphans.length }), ": ", o.orphans.slice(0, 8).map((x) => x.name).join("، "),
              removeBtn(t("rs_orphans_remove"), t("rs_orphans_confirm"), { subject: o.subject, codes: o.orphans.map((x) => x.code) }, () => b)); }
            data.uploaded = new Date().toISOString().slice(0, 10);
          }) }, icon("send"), t("rs_upload")),
          r.uploaded ? h("span", { class: "muted small", style: { marginInlineStart: ".6rem" } }, t("gr_uploaded_on", { d: r.uploaded })) : null)
        : h("p", { class: "muted small" }, t("gr_need_login"), " ", h("a", { href: "#/settings" }, t("nav_settings"))));
    paintTotals();
  }
  root.replaceChildren(h("div", { class: "page" }, tabs,
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("rs_title")), h("p", {}, t("rs_lead")))),
    h("div", { class: "row" }, h("label", { class: "field" }, h("span", { class: "label" }, t("d_class")), roomSel), h("label", { class: "field" }, h("span", { class: "label" }, t("d_trimester")), triSel)), box));
  await load();
}
