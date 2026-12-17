import { h, icon, confirmBox, readFileB64, newId } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { announceCard, announceFull } from "../components/announce_list.js";
import { todayIso } from "../labels.js";
import { dateField } from "../components/date3.js";
import { showProblems } from "../components/validate.js";

// Announcements from the administration (principal, HR). Everyone signed in to the school server reads them; only admins write.
// Three views on one page: the list (#/announcements), one announcement alone (?id=...) and the form (?new=1 / ?edit=...).
export async function renderAnnouncements(root) {
  const q = new URLSearchParams((location.hash.split("?")[1]) || "");
  const go = (query) => { location.hash = `#/announcements${query ? "?" + query : ""}`; };
  const d = await api.get("/api/announcements");
  const admin = d.role === "admin";
  const head = (...extra) => h("div", { class: "page-head" }, h("div", {}, h("h1", {}, t("nav_announcements")), h("p", {}, t("an_lead"))), ...extra);
  const show = (...kids) => root.replaceChildren(h("div", { class: "page" }, ...kids));

  if (!d.connected && !(admin && q.get("new") && d.problem)) {      // an administrator can still open the new-post form when only the LIST failed to load (posting says clearly if the server is really unreachable)
    return show(head(), h("div", { class: "panel" }, h("p", {}, d.problem === "cloud_offline" ? t("an_offline") : t("an_not_connected")), h("a", { class: "btn", href: "#/settings" }, icon("settings"), t("nav_settings"))));
  }
  const del = admin ? (a) => guarded(async () => { if (await confirmBox(t("an_del_confirm"))) { await api.post(`/api/announcements/${a.id}/delete`, {}); go(""); } }) : null;
  const edit = admin ? (a) => go(`edit=${a.id}`) : null;

  // one announcement alone
  if (q.get("id")) {
    const a = d.items.find((x) => x.id === q.get("id"));
    return show(head(), h("div", { class: "row", style: { marginBottom: ".8rem" } }, h("a", { class: "btn", href: "#/announcements" }, icon("back"), t("an_all"))),
      a ? [announceFull(a), edit || del ? h("div", { class: "row" },
        edit ? h("button", { class: "btn", onClick: () => edit(a) }, icon("edit"), t("an_edit")) : null,
        del ? h("button", { class: "btn ghost", onClick: () => del(a) }, icon("trash"), t("remove")) : null) : null] : h("p", { class: "muted" }, t("an_gone")));
  }

  // the form (new or edit): the Arabic box and the English box side by side, one of them is enough
  if (admin && (q.get("new") || q.get("edit"))) {
    const editing = q.get("edit") ? d.items.find((x) => x.id === q.get("edit")) : null;
    if (q.get("edit") && !editing) return go("");
    const side = (lang, title, body) => {
      const ti = h("input", { type: "text", maxlength: 120, dir: lang === "ar" ? "rtl" : "ltr", lang, placeholder: t("an_title") });
      const bo = h("textarea", { rows: 6, maxlength: 2000, dir: lang === "ar" ? "rtl" : "ltr", lang, placeholder: t("an_body") });
      const pic = h("input", { type: "file", accept: "image/*" }), drop = h("input", { type: "checkbox" });
      ti.value = title || ""; bo.value = body || "";
      const has = editing && editing[lang === "ar" ? "image_url" : "image_url_en"];
      return { ti, bo, pic, drop, el: h("div", { class: "panel" }, h("h3", {}, t(lang === "ar" ? "an_side_ar" : "an_side_en")),
        h("label", { class: "field" }, h("span", { class: "label" }, t("an_title")), ti),
        h("label", { class: "field" }, h("span", { class: "label" }, t("an_body")), bo),
        h("label", { class: "field" }, h("span", { class: "label" }, t("an_pic")), pic, h("span", { class: "hint" }, t("an_pic_public"))),
        has ? h("label", { class: "row" }, drop, t("an_drop_pic")) : null) };
    };
    const ar = side("ar", editing?.title, editing?.body), en = side("en", editing?.title_en, editing?.body_en);
    const aud = h("select", {}, ["staff", "parents", "all"].map((a) => h("option", { value: a }, t(`an_aud_${a}`))));
    const clientId = newId();      // one id for this form: pressing «post» again after a bad connection finds the same announcement, never a second one
    const from = dateField({ value: editing ? editing.starts_on || "" : todayIso(), label: t("an_from") }), to = dateField({ value: editing?.ends_on || "", label: t("an_to") });
    if (editing) aud.value = editing.audience;
    // the website tick belongs only to announcements for everyone: any other audience unticks it and locks it
    const site = h("input", { type: "checkbox" }); site.checked = !!(editing && editing.on_website && editing.audience === "all");
    const siteRow = h("label", { class: "field" }, h("span", { class: "row" }, site, t("an_site")), h("span", { class: "hint" }, t("an_site_hint")));
    const syncSite = () => { const all = aud.value === "all"; if (!all) site.checked = false; site.disabled = !all; siteRow.style.opacity = all ? "" : ".5"; };
    aud.addEventListener("change", syncSite); syncSite();
    return show(head(), h("div", { class: "row", style: { marginBottom: ".8rem" } }, h("a", { class: "btn", href: "#/announcements" }, icon("back"), t("an_all"))),
      h("div", { id: "an-form" }, h("h2", {}, editing ? t("an_editing") : t("an_new")), h("p", { class: "muted small" }, t("an_one_side")),
        h("div", { class: "grid2" }, ar.el, en.el),
        h("div", { class: "panel" }, h("div", { class: "grid2" },
          h("label", { class: "field" }, h("span", { class: "label" }, t("an_for")), aud),
          h("div", { class: "field" }, h("span", { class: "label" }, t("an_from")), from),
          h("div", { class: "field" }, h("span", { class: "label" }, t("an_to")), to)), siteRow),
        h("div", { class: "row" },
          h("button", { class: "btn primary", onClick: () => guarded(async () => {
            if (!ar.ti.value.trim() && !en.ti.value.trim()) { showProblems(document.getElementById("an-form"), [{ el: ar.ti, label: t("an_title"), reason: t("an_need_title") }]); return; }
            if (from.value && to.value && to.value < from.value) { showProblems(document.getElementById("an-form"), [{ el: to, label: t("an_to"), reason: t("v_date_order") }]); return; }
            const pic = async (s) => (s.pic.files[0] ? { data_b64: await readFileB64(s.pic.files[0]) } : undefined);
            const data = { title: ar.ti.value, body: ar.bo.value, title_en: en.ti.value, body_en: en.bo.value, audience: aud.value, on_website: aud.value === "all" && site.checked, starts_on: from.value, ends_on: to.value, image: await pic(ar), image_en: await pic(en) };
            if (editing) await api.post(`/api/announcements/${editing.id}/update`, { ...data, remove_image: ar.drop.checked, remove_image_en: en.drop.checked });
            else await api.post("/api/announcements", { ...data, client_id: clientId });
            go("");
          }) }, icon(editing ? "check" : "send"), editing ? t("an_save") : t("an_post")),
          h("a", { class: "btn ghost", href: "#/announcements" }, t("cancel")))));
  }

  // the list
  show(head(admin ? h("a", { class: "btn primary", href: "#/announcements?new=1" }, icon("plus"), t("an_new")) : null),
    d.items.length ? h("div", { class: "ann-list" }, d.items.map((a) => announceCard(a, del, edit))) : h("p", { class: "muted" }, t("an_none")));
}
