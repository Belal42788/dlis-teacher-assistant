import { h, icon, toast, confirmBox } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";

// «طلبات التقديم»: what families and teachers sent from the school's public page. The administration reads them here, marks one done (or new again) and deletes one it no longer needs.
// The little number on the menu is how many are still new.
export async function renderApplications(root) {
  let data = { items: [], new: 0 }, show = "all";
  const body = h("div", {}), tabs = h("div", { class: "row bk-tabs", role: "tablist" });
  async function load() {
    try { data = await api.get("/api/apply/all"); }
    catch (e) {
      const msg = e.code === "cloud_admin_only" ? t("ctt_admin_only") : e.code === "cloud_signed_out" ? t("an_not_connected") : e.code === "cloud_offline" ? t("an_offline") : e.friendly || t("err_internal");
      root.replaceChildren(h("div", { class: "page" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_applications")))), h("div", { class: "banner warn" }, icon("warn"), h("div", {}, msg)),
        h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))));
      return false;
    }
    document.dispatchEvent(new CustomEvent("apply-pending", { detail: data.new }));
    return true;
  }
  const mark = (r, status) => async () => { if (await guarded(() => api.post("/api/apply/mark", { id: r.id, status }))) { await load(); draw(); } };
  const remove = (r) => async () => {
    if (!(await confirmBox(t("apy_del_q", { name: r.name }), { okLabel: t("apy_del") }))) return;
    if (await guarded(() => api.post("/api/apply/delete", { id: r.id }))) { toast(t("apy_deleted")); await load(); draw(); }
  };
  const when = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }); };
  const line = (label, value, ltr) => (value ? h("div", { class: "small" }, h("span", { class: "muted" }, `${label} `), ltr ? h("span", { class: "dir-ltr" }, value) : value) : null);

  function draw() {
    const items = data.items.filter((r) => show === "all" || r.kind === show);
    tabs.replaceChildren(...[["all", t("apy_all")], ["student", t("apy_students")], ["teacher", t("apy_teachers")]].map(([id, label]) => {
      const n = data.items.filter((r) => r.status === "new" && (id === "all" || r.kind === id)).length;
      return h("button", { type: "button", role: "tab", class: "btn small" + (show === id ? " primary" : ""), "aria-selected": show === id ? "true" : "false", onClick: () => { show = id; draw(); } }, n ? `${label} (${n})` : label);
    }));
    if (data.no_table) { body.replaceChildren(h("div", { class: "banner warn" }, icon("warn"), h("div", {}, t("apy_no_table")))); return; }
    if (!items.length) { body.replaceChildren(h("p", { class: "muted" }, t("apy_none"))); return; }
    body.replaceChildren(h("div", { class: "grid-gap" }, items.map((r) => {
      const student = r.kind === "student";
      return h("div", { class: "card" },
        h("div", { class: "row" }, h("b", {}, r.name), h("span", { class: "tag" }, student ? t("apy_kind_student") : t("apy_kind_teacher")), r.status === "new" ? h("span", { class: "tag warn" }, t("apy_new")) : h("span", { class: "tag ok" }, t("apy_done")),
          h("span", { class: "grow" }), h("span", { class: "small muted" }, when(r.at))),
        line(student ? t("apy_grade") : t("apy_subject"), r.want),
        student ? line(t("apy_guardian"), r.guardian) : null,
        student && r.support ? line(t("apy_support"), t("apy_support_" + r.support)) : null,
        line(t("apy_phone"), r.phone, true), line(t("apy_email"), r.email, true), r.notes ? h("p", { class: "small", dir: "auto" }, r.notes) : null,
        h("div", { class: "row" },
          h("a", { class: "btn small", href: `tel:${r.phone}` }, icon("phone"), t("apy_call")),
          r.status === "new" ? h("button", { class: "btn primary small", type: "button", onClick: mark(r, "done") }, icon("check"), t("apy_mark_done")) : h("button", { class: "btn small", type: "button", onClick: mark(r, "new") }, t("apy_mark_new")),
          h("button", { class: "btn small ghost", type: "button", onClick: remove(r) }, icon("trash"), t("apy_del"))));
    })));
  }
  if (!(await load())) return;
  draw();
  root.replaceChildren(h("div", { class: "page full" }, h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_applications")), h("p", {}, t("apy_lead")))), tabs, body));
}
