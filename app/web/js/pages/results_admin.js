import { h, icon, toast, confirmBox } from "../dom.js";
import { needBanner } from "../components/needs.js";
import { api, guarded } from "../api.js";
import { t, getLang } from "../i18n.js";
import { hubTabs } from "../components/hubtabs.js";
import { roomLabel, triName } from "../labels.js";
import { markBox } from "../numerals.js";

const memo = { cls: "", tri: null };

// The administration: who has sent their results, publish a class to the families (or take it back), the grade labels, and the printed certificates.
export async function renderResultsAdmin(root) {
  const [structure, ov, me] = await Promise.all([api.get("/api/structure"), api.get("/api/overview"), api.get("/api/cloud")]);
  const cl = me.role === "admin" ? await api.get("/api/results/admin/classes").catch(() => null) : null;
  const tabs = hubTabs("classes", "results");
  const page = (...kids) => root.replaceChildren(h("div", { class: "page" }, tabs, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("ra_title")), h("p", {}, t("ra_lead")))), ...kids));
  if (!cl) return page(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("ra_admin_only"))));
  const tris = ov.trimesters.filter((x) => x.weeks.length);
  if (!cl.classes.length) return page(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("ra_none"))));
  if (!tris.length) return page(needBanner(true));
  if (!cl.classes.includes(memo.cls)) memo.cls = cl.classes[0];
  if (memo.tri === null || !tris.some((x) => x.index === memo.tri)) memo.tri = ov.position.state === "in_term" ? ov.position.trimester : tris[0].index;
  const name = (id) => { const r = structure.rooms.find((x) => x.id === id); return r ? roomLabel(r, structure) : id; };
  const clsSel = h("select", { "aria-label": t("d_class"), onChange: () => { memo.cls = clsSel.value; load(); } }, cl.classes.map((id) => h("option", { value: id }, name(id))));
  const triSel = h("select", { "aria-label": t("d_trimester"), onChange: () => { memo.tri = +triSel.value; load(); } }, tris.map((x) => h("option", { value: x.index }, triName(x.name))));
  clsSel.value = memo.cls; triSel.value = memo.tri;
  const box = h("div", {});
  let seq = 0;

  const draw = (d) => {
    const scaleRows = d.scale.map((r) => ({ ...r }));
    const scaleBox = h("div", {});
    const drawScale = () => scaleBox.replaceChildren(...scaleRows.map((r, i) => h("div", { class: "row", style: { alignItems: "end", marginBottom: ".4rem" } },
      h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, t("ra_from_pct")), markBox(h, { value: r.min, style: { width: "5.5rem" }, onInput: (e) => { r.min = e.target.value; } })),
      h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, "العربية"), h("input", { type: "text", maxlength: 30, value: r.ar, dir: "rtl", onInput: (e) => { r.ar = e.target.value; } })),
      h("label", { class: "field", style: { margin: 0 } }, h("span", { class: "label" }, "English"), h("input", { type: "text", maxlength: 30, value: r.en, dir: "ltr", onInput: (e) => { r.en = e.target.value; } })),
      scaleRows.length > 1 ? h("button", { class: "btn small ghost", "aria-label": t("remove"), onClick: () => { scaleRows.splice(i, 1); drawScale(); } }, icon("trash"), t("remove")) : null)),
      h("button", { class: "btn small", onClick: () => { if (scaleRows.length >= 10) return toast(t("ra_scale_max"), "error"); scaleRows.push({ min: "", ar: "", en: "" }); drawScale(); } }, icon("plus"), t("ra_scale_add")));
    drawScale();
    box.replaceChildren(
      h("div", { class: "panel" }, h("h3", {}, t("ra_status")),
        h("p", {}, t("ra_students", { n: d.students })),
        d.subjects.length ? h("div", { class: "tbl" }, h("table", { class: "tasks-table" },
          h("thead", {}, h("tr", {}, h("th", {}, t("ra_subject")), h("th", {}, t("ra_got")), h("th", {}, t("ra_complete")), h("th", {}))),
          h("tbody", {}, d.subjects.map((s) => h("tr", {}, h("td", {}, s.subject), h("td", { dir: "ltr" }, `${s.students} / ${d.students}`), h("td", { dir: "ltr" }, `${s.complete} / ${d.students}`),
            h("td", {}, d.released ? null : h("button", { class: "btn small", "aria-label": `${t("ra_remove_subject")} ${s.subject}`, onClick: () => guarded(async () => {
              if (!(await confirmBox(t("ra_remove_confirm", { subject: s.subject }), { danger: true }))) return;
              await api.post("/api/results/remove", { room_id: memo.cls, trimester: memo.tri, subject: s.subject }); toast(t("ra_removed")); load();
            }) }, icon("trash"), t("ra_remove_subject")))))))) : h("p", { class: "muted" }, t("ra_no_subjects")),
        d.missing.length ? h("div", { class: "banner warn", style: { marginTop: ".6rem" } }, icon("warn"), h("div", {}, t("ra_missing", { list: d.missing.join("، ") }))) : null,
        h("div", { class: `banner ${d.released ? "ok" : "info"}`, style: { marginTop: ".8rem" } }, icon(d.released ? "check" : "info"), h("div", {}, d.released ? t("ra_published") : t("ra_hidden"))),
        d.scale_differs ? h("div", { class: "banner warn", style: { marginTop: ".5rem" } }, icon("warn"), h("div", {}, t("ra_scale_kept", { labels: d.published_scale.map((r) => (getLang() === "en" ? r.en : r.ar)).join(" / ") }))) : null,
        h("div", { class: "row", style: { marginTop: ".6rem" } },
          d.released
            ? h("button", { class: "btn", onClick: () => guarded(async () => { if (await confirmBox(t("ra_unpublish_confirm"), { okLabel: t("ra_unpublish") })) { box.dataset.stale = "1"; draw(await api.post("/api/results/release", { class_id: memo.cls, trimester: memo.tri, release: false })); toast(t("ra_taken_back")); } }) }, icon("close"), t("ra_unpublish"))
            : h("button", { class: "btn primary", disabled: !d.subjects.length, onClick: () => guarded(async () => {
              const what = [d.missing.length ? t("ra_missing", { list: d.missing.join("، ") }) : "", ...d.short.map((x) => t("ra_short_one", x))].filter(Boolean).join("\n");
              const incomplete = !!what;
              if (!(await confirmBox(incomplete ? t("ra_incomplete_confirm", { what }) : t("ra_publish_confirm", { n: d.subjects.length }), incomplete ? { okLabel: t("ra_publish_anyway"), danger: true } : { okLabel: t("ra_publish") }))) return;
              draw(await api.post("/api/results/release", { class_id: memo.cls, trimester: memo.tri, release: true, confirm_incomplete: incomplete })); toast(t("ra_published_toast"));
            }) }, icon("send"), t("ra_publish")),
          h("button", { class: "btn", disabled: !d.subjects.length, onClick: () => guarded(async () => {
            const r = await api.post("/api/results/certificates", { class_id: memo.cls, trimester: memo.tri, lang: getLang() });
            await api.post("/api/open", { path: r.path });
            toast(t("ra_certs_done", { n: r.students }));
          }) }, icon("file"), t("ra_certs"))),
        h("p", { class: "muted small" }, t("ra_certs_hint"))),
      h("div", { class: "panel" }, h("h3", {}, t("ra_scale")), h("p", { class: "muted small" }, t("ra_scale_hint")), scaleBox,
        h("button", { class: "btn", onClick: () => guarded(async () => { const r = await api.put("/api/results/scale", { scale: scaleRows }); toast(t("saved")); scaleRows.splice(0, scaleRows.length, ...r.scale.map((x) => ({ ...x }))); drawScale(); }) }, icon("check"), t("save"))));
  };

  async function load() {
    const mine = ++seq;
    const d = await guarded(() => api.get(`/api/results/admin?class=${encodeURIComponent(memo.cls)}&tri=${memo.tri}`));
    if (d && mine === seq) draw(d);
  }
  page(h("div", { class: "panel" }, h("a", { class: "btn small", href: "#/results" }, icon("back"), t("ra_back")),
    h("div", { class: "row", style: { marginTop: ".6rem" } }, h("label", { class: "field" }, h("span", { class: "label" }, t("d_class")), clsSel), h("label", { class: "field" }, h("span", { class: "label" }, t("d_trimester")), triSel))), box);
  await load();
}
