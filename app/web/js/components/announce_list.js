import { h, icon } from "../dom.js";
import { t, getLang } from "../i18n.js";
import { fmtDate } from "../labels.js";

// An announcement has an Arabic side and an English side. Each reader sees the side in their own language; when that side is empty they see the other one.
const SIDE = { title: ["title", "title_en"], body: ["body", "body_en"], image: ["image_url", "image_url_en"] };
export function annPick(a, field) {
  const [ar, en] = SIDE[field];
  const order = getLang() === "en" ? [a[en], a[ar]] : [a[ar], a[en]];
  return order[0] || order[1] || "";
}

const dates = (a) => [fmtDate(a.starts_on, { day: "numeric", month: "long" }), a.ends_on ? ` → ${fmtDate(a.ends_on, { day: "numeric", month: "long" })}` : "", a.active ? "" : ` · ${t("an_ended")}`].join("");
const preview = (s) => (s.length > 160 ? s.slice(0, 160).trimEnd() + "…" : s);

// One announcement in the list: the title opens it alone. `onDelete` / `onEdit` are given only to the administration.
export function announceCard(a, onDelete, onEdit) {
  const pic = annPick(a, "image"), body = annPick(a, "body");
  return h("div", { class: `ann${a.active ? "" : " old"}` },
    h("a", { class: "ann-open", href: `#/announcements?id=${a.id}` }, h("b", {}, annPick(a, "title"))),
    body ? h("p", { class: "pre" }, preview(body)) : null,
    pic ? h("img", { class: "ann-img", src: pic, alt: "", loading: "lazy" }) : null,
    h("div", { class: "muted small" }, dates(a), a.on_website ? ` · ${t("an_on_site")}` : ""),
    h("div", { class: "row" },
      h("a", { class: "btn small", href: `#/announcements?id=${a.id}` }, icon("file"), t("an_open")),
      onEdit ? h("button", { class: "btn small", onClick: () => onEdit(a) }, icon("edit"), t("an_edit")) : null,
      onDelete ? h("button", { class: "btn small ghost", onClick: () => onDelete(a) }, icon("trash"), t("remove")) : null));
}

// One announcement on its own, in full.
export function announceFull(a) {
  const pic = annPick(a, "image"), body = annPick(a, "body");
  return h("div", { class: `panel ann-full${a.active ? "" : " old"}` },
    h("h2", {}, annPick(a, "title")),
    h("div", { class: "muted small" }, dates(a), a.on_website ? ` · ${t("an_on_site")}` : ""),
    pic ? h("a", { href: pic, target: "_blank", rel: "noopener noreferrer", class: "ann-pic" }, h("img", { class: "ann-img", src: pic, alt: "" })) : null,
    body ? h("p", { class: "pre" }, body) : null);
}
