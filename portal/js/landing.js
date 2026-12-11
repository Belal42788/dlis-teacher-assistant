"use strict";
// The school's public page: what a visitor sees before signing in. Everything on it is public school information. The only thing it asks the server for is the
// news block, from the view public_news (anonymous, read only: see the end of server_setup/schema.sql); no data.js, no api(), no auth(), no store().
// Every word comes from t() (keys lp_ in i18n.js); the pictures are in portal/assets/.
// landing({ switchLang, openFamily }) returns the page as one DOM node. main.js puts it in #app and calls node.lpDispose() when the page is replaced.
import { h, t, state, raw, CFG, fmtDay } from "./core.js";

const NS = "http://www.w3.org/2000/svg";
const svg = (inner, cls = "lp_i") => { const s = document.createElementNS(NS, "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", cls); s.setAttribute("aria-hidden", "true"); s.innerHTML = inner; return s; };

// the drawings, one path set each
const P = {
  signin: '<path d="M15 4h4a2 2 0 012 2v12a2 2 0 01-2 2h-4M10 17l5-5-5-5M15 12H3"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  sensory: '<path d="M12 3v18M3 12h18M5.6 5.6c4 3 9 3 12.8 0M5.6 18.4c4-3 9-3 12.8 0"/>',
  montessori: '<circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M19.1 4.9l-2.8 2.8M7.7 16.3l-2.8 2.8"/>',
  gym: '<path d="M4 9h16M6 9V6h12v3M5 9l1.4 11h11.2L19 9"/><path d="M9.5 13h5"/>',
  water: '<path d="M12 3s6 6.6 6 10.5A6 6 0 016 13.5C6 9.6 12 3 12 3z"/>',
  person: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0116 0"/>',
  people: '<circle cx="9" cy="8" r="3.2"/><path d="M3 20a6 6 0 0112 0"/><circle cx="17" cy="9" r="2.4"/><path d="M15.5 20a5 5 0 016-3.4"/>',
  book: '<path d="M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2z"/><path d="M4 21V5M9 7h6"/>',
  heart: '<path d="M12 20s-8-5-8-11a4.5 4.5 0 018-2.5A4.5 4.5 0 0120 9c0 6-8 11-8 11z"/>',
  speech: '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 10h8"/>',
  hand: '<path d="M8 12V6a1.6 1.6 0 013.2 0v5M11.2 11V4.6a1.6 1.6 0 013.2 0V11M14.4 11V6.6a1.6 1.6 0 013.2 0V14a6 6 0 01-6 6h-1a6 6 0 01-5.2-3L4 13.4a1.6 1.6 0 012.6-1.8L8 13"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
  grid: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  apple: '<path d="M12 8c4 0 7 3 7 7a7 7 0 01-14 0c0-4 3-7 7-7z"/><path d="M12 8c0-3 2-5 5-5 0 3-2 5-5 5z"/>',
  screen: '<path d="M3 5h18v11H3z"/><path d="M8 20h8"/>',
  pin: '<path d="M12 21s7-6 7-12a7 7 0 10-14 0c0 6 7 12 7 12z"/><circle cx="12" cy="9" r="2.5"/>',
  phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 005 5L15 13l5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
  teacher: '<path d="M4 5h16v11H4z"/><path d="M9 20h6M12 16v4M8 9h5"/>',
  family: '<path d="M12 4l9 4-9 4-9-4z"/><path d="M6 10v5c0 1.7 2.7 3 6 3s6-1.3 6-3v-5"/>',
};

// where the school is: the address in the form Google Maps asks for
const QUERY = encodeURIComponent("DLIS Dar Lokman International School, 9 Hassan Adel Ghonaim St, Mokattam, Cairo");
const MAP_LINK = "https://www.google.com/maps/search/?api=1&query=" + QUERY;
const MAP_EMBED = "https://www.google.com/maps?q=" + QUERY + "&output=embed";
const PHONE = "01274741436", PHONE_TEL = "tel:+201274741436", EMAIL = "education.d.l.i.s@gmail.com", SITE = "https://dlis-education.com";

const SECTIONS = [["about", "lp_n_about"], ["stages", "lp_n_stages"], ["subjects", "lp_n_support"], ["staff", "lp_n_how"], ["news", "lp_n_news"], ["contact", "lp_n_contact"]];

// The news the school ticked "show on the website" for. One request per visit (a language switch redraws the page, not the request).
// Anything wrong (no network, no view yet on the server, nothing ticked) gives [], and the page keeps its written-in news.
let newsRequest = null;
const publicNews = () => newsRequest || (newsRequest = raw("GET", "/rest/v1/public_news?select=id,title,body,title_en,body_en,image_path,image_path_en,starts_on,created_at&order=starts_on.desc,created_at.desc&limit=3")
  .then((rows) => (Array.isArray(rows) ? rows : [])).catch(() => { newsRequest = null; return []; }));
const side = (a, f) => { const ar = a[f] || "", en = a[f + "_en"] || ""; return state.lang === "en" ? en || ar : ar || en; };
const picture = (a) => (state.lang === "en" ? a.image_path_en || a.image_path : a.image_path || a.image_path_en) || "";

export function landing({ switchLang, openFamily }) {
  const ac = new AbortController(), on = { signal: ac.signal };
  const reduce = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const text = (tag, key, cls) => h(tag, { class: cls }, t(key));
  const rv = (tag, attrs, ...kids) => h(tag, { ...attrs, class: ((attrs && attrs.class) || "") + " lp_rv" }, ...kids);

  // ------------------------------------------------------------ the chooser (one for every sign-in button)
  let opener = null, dlg, card;
  const page = [];                                                    // the parts of the page that stop answering while the chooser is open
  const focusables = () => [...card.querySelectorAll("button, [href]")].filter((e) => !e.disabled);
  const closeChooser = () => {
    if (dlg.hidden) return;
    dlg.hidden = true; document.documentElement.classList.remove("lp_lock");
    page.forEach((e) => { e.inert = false; });
    if (opener && opener.isConnected) opener.focus();
  };
  const openChooser = (from) => {
    opener = from || document.activeElement;
    dlg.hidden = false; document.documentElement.classList.add("lp_lock");
    page.forEach((e) => { e.inert = true; });
    const first = card.querySelector(".lp_opt"); if (first) first.focus();
  };
  const signin = (cls, withLabel = true) => h("button", { type: "button", class: "lp_btn " + cls, "aria-haspopup": "dialog", "aria-label": t("lp_signin"), onclick: (ev) => openChooser(ev.currentTarget) },
    svg(P.signin), withLabel ? h("span", {}, t("lp_signin")) : null);

  // ------------------------------------------------------------ header
  const nav = h("nav", { class: "lp_nav", id: "lp_nav", "aria-label": t("lp_nav") },
    SECTIONS.map(([id, key]) => h("a", { href: "#" + id, "data-go": id }, t(key))),
    h("button", { type: "button", class: "lp_btn lp_pri lp_navsign", "aria-haspopup": "dialog", onclick: () => { setMenu(false, false); openChooser(menuBtn); } }, svg(P.signin), h("span", {}, t("lp_signin"))));
  const menuBtn = h("button", { type: "button", class: "lp_menubtn", "aria-expanded": "false", "aria-controls": "lp_nav", "aria-label": t("lp_menu"), onclick: () => setMenu(!nav.hasAttribute("data-open")) }, svg(P.menu));
  function setMenu(open, refocus = true) {
    if (open) { nav.setAttribute("data-open", "true"); const f = nav.querySelector("a"); if (f) f.focus(); } else { nav.removeAttribute("data-open"); }
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open && refocus && nav.contains(document.activeElement)) menuBtn.focus();
  }
  const other = state.lang === "ar" ? "en" : "ar";
  const langBtn = h("button", { type: "button", class: "lp_pill lp_lang", onclick: () => switchLang(other) }, h("span", { lang: other }, t("lp_lang")));
  const header = h("header", { class: "lp_hd" }, h("div", { class: "lp_wrap" },
    h("div", { class: "lp_brand" }, h("img", { class: "lp_logo", src: "assets/logo.png", alt: t("lp_logo"), width: "320", height: "94" })),
    nav, menuBtn,
    h("div", { class: "lp_acts" }, signin("lp_pri lp_hdsign"), langBtn)));

  // ------------------------------------------------------------ sections
  const hero = h("section", { class: "lp_hero" }, h("div", { class: "lp_wrap lp_herogrid" },
    h("div", {},
      h("span", { class: "lp_eyebrow" }, h("i", { "aria-hidden": "true" }), h("span", {}, t("lp_eyebrow"))),
      h("h1", {}, text("span", "lp_h1a", "lp_h1a"), h("em", {}, t("lp_h1b"))),
      text("p", "lp_lead", "lp_lead"),
      h("div", { class: "lp_heroacts" }, signin("lp_pri"), h("a", { class: "lp_btn", href: "#about", "data-go": "about" }, t("lp_about_btn"))),
      h("div", { class: "lp_mini" },
        h("div", {}, h("b", {}, "2"), h("span", {}, t("lp_m1"))), h("div", {}, h("b", {}, "7"), h("span", {}, t("lp_m2"))), h("div", {}, h("b", {}, "4"), h("span", {}, t("lp_m3"))))),
    h("div", {}, h("figure", { class: "lp_shot" }, h("img", { src: "assets/hero.jpg", alt: t("lp_hero_alt"), width: "827", height: "620" })))));

  const fac = [["sensory", "lp_f1"], ["montessori", "lp_f2"], ["gym", "lp_f3"], ["water", "lp_f4"]];
  const about = h("section", { id: "about", class: "lp_about" }, h("div", { class: "lp_wrap lp_twocol" },
    rv("div", {}, text("span", "lp_k_about", "lp_kick"), text("h2", "lp_about_h"), text("p", "lp_about_p")),
    rv("div", { class: "lp_vis" }, fac.map(([ic, k]) => h("div", {}, h("span", { class: "lp_ico" }, svg(P[ic])), h("div", {}, h("b", {}, t(k)), h("span", {}, t(k + "d"))))))));

  const stages = h("section", { id: "stages", class: "lp_stages" }, h("div", { class: "lp_wrap" },
    text("span", "lp_k_stages", "lp_kick"), text("h2", "lp_stages_h"),
    h("div", { class: "lp_sg" }, [1, 2, 3, 4].map((n) => rv("article", {}, h("span", { class: "lp_en", lang: "en" }, t("lp_e" + n)),
      h("h3", {}, t("lp_s" + n)), h("p", {}, t("lp_s" + n + "d")), h("p", { class: "lp_range" }, t(n === 1 ? "lp_s1r" : "lp_s" + n + "r")))))));

  const rows = [["person", "lp_r1"], ["people", "lp_r2"], ["book", "lp_r3"], ["heart", "lp_r4"], ["speech", "lp_r5"], ["hand", "lp_r6"], ["clock", "lp_r7"], ["grid", "lp_r8"], ["apple", "lp_r9"], ["screen", "lp_r10"]];
  const subjects = h("section", { id: "subjects", class: "lp_subjects" }, h("div", { class: "lp_wrap" },
    text("span", "lp_k_support", "lp_kick"), text("h2", "lp_support_h"),
    rv("div", { class: "lp_subj" }, rows.map(([ic, k]) => h("div", {}, svg(P[ic]), h("b", {}, t(k)))))));

  const how = [["person", "lp_h1c"], ["book", "lp_h2c"], ["heart", "lp_h3c"]];
  const staff = h("section", { id: "staff", class: "lp_staff" }, h("div", { class: "lp_wrap" },
    text("span", "lp_k_how", "lp_kick"), text("h2", "lp_k_how"), text("p", "lp_how_p", "lp_howp"),
    h("div", { class: "lp_cards" }, how.map(([ic, k]) => rv("div", { class: "lp_card3" }, h("span", { class: "lp_ico" }, svg(P[ic])), h("div", {}, h("b", {}, t(k)), h("span", {}, t(k + "d"))))))));

  // the written-in news stays until the server answers with something; if it never does, it is what the visitor sees
  const fallbackNews = () => [1, 2].map((n) => rv("div", { class: "lp_nw" }, text("div", "lp_tag", "lp_tag"), h("div", {}, h("b", {}, t("lp_a" + n)), h("span", {}, t("lp_a" + n + "d")))));
  const newsList = h("div", { class: "lp_newslist" }, fallbackNews());
  publicNews().then((rows) => {
    const shown = rows.filter((a) => side(a, "title"));
    if (!shown.length || ac.signal.aborted) return;
    newsList.replaceChildren(...shown.map((a) => h("div", { class: "lp_nw lp_rv lp_in" },
      h("div", { class: "lp_tag" }, fmtDay(a.starts_on)),
      h("div", {}, h("b", {}, side(a, "title")), side(a, "body") ? h("span", { class: "lp_nwbody" }, side(a, "body")) : null,
        picture(a) ? h("img", { class: "lp_nwimg", src: `${CFG.url}/storage/v1/object/public/announce/${String(picture(a)).split("/").map(encodeURIComponent).join("/")}`, alt: "", loading: "lazy" }) : null))));
  });

  const news = h("section", { id: "news", class: "lp_news" }, h("div", { class: "lp_wrap lp_twocol" },
    h("div", {}, text("span", "lp_k_news", "lp_kick"), text("h2", "lp_news_h"),
      newsList),
    h("div", {}, text("span", "lp_k_mission", "lp_kick"), text("h2", "lp_vision_h"),
      h("div", { class: "lp_qcard" }, text("p", "lp_vision_p"), h("div", { class: "lp_qfoot" }, signin(""))))));

  // ------------------------------------------------------------ the school in pictures (the files are in portal/assets/campus/)
  // the inside of the school in a grid; each picture's words are its caption and its alt text. The front of the building is the picture at the top of the page.
  const pics = [["01-aerial-courtyard.jpg", "lp_g1", 900, 581], ["02-aerial-lawn.jpg", "lp_g2", 900, 581], ["03-aerial-wide.jpg", "lp_g3", 900, 581],
    ["04-rooftop-playground.jpg", "lp_g4", 900, 581], ["07-classroom.jpg", "lp_g5", 900, 435], ["08-classroom-windows.jpg", "lp_g6", 900, 435],
    ["09-classroom-wide.jpg", "lp_g7", 900, 436], ["10-kg-shapes-room.jpg", "lp_g8", 900, 436], ["11-kg-room-rug.jpg", "lp_g9", 900, 435],
    ["12-kg-activity-tables.jpg", "lp_g10", 900, 436], ["13-kg-room-corner.jpg", "lp_g11", 900, 436], ["14-swimming-pool.jpg", "lp_g12", 900, 435],
    ["15-pool-deck.jpg", "lp_g13", 900, 435], ["16-corridor-logo.jpg", "lp_g14", 900, 435], ["17-corridor.jpg", "lp_g15", 900, 436]];
  const photos = h("section", { id: "photos", class: "lp_photos" }, h("div", { class: "lp_wrap" },
    text("span", "lp_k_photos", "lp_kick"), text("h2", "lp_photos_h"), text("p", "lp_photos_p", "lp_photosp"),
    h("div", { class: "lp_ph" }, pics.map(([file, key, w, ht]) => rv("figure", {},
      h("img", { src: "assets/campus/" + file, alt: t(key), width: String(w), height: String(ht), loading: "lazy", decoding: "async" }),
      h("figcaption", {}, t(key)))))));

  const link = (href, cls, kids, extra) => h("a", { href, class: cls, dir: "ltr", ...extra }, kids);
  const contact = h("section", { id: "contact", class: "lp_contact" }, h("div", { class: "lp_wrap lp_twocol lp_contactgrid" },
    h("div", {}, text("span", "lp_k_addr", "lp_kick"), text("h2", "lp_contact_h"),
      h("ul", { class: "lp_cl" },
        h("li", {}, svg(P.pin), h("a", { href: MAP_LINK, target: "_blank", rel: "noopener" }, t("lp_addr"))),
        h("li", {}, svg(P.phone), link(PHONE_TEL, "", PHONE)),
        h("li", {}, svg(P.mail), link("mailto:" + EMAIL, "", EMAIL))),
      h("div", { class: "lp_contactbtn" }, signin("lp_pri"))),
    h("div", { class: "lp_map" },
      h("a", { class: "lp_lb", href: MAP_LINK, target: "_blank", rel: "noopener" }, svg(P.pin), h("span", {}, t("lp_addr_short"))),
      h("iframe", { class: "lp_gmap", dir: "ltr", src: MAP_EMBED, loading: "lazy", referrerpolicy: "no-referrer-when-downgrade", title: t("lp_map"), allowfullscreen: true }))));

  const footer = h("footer", { class: "lp_ft" }, h("div", { class: "lp_wrap lp_ftgrid" },
    h("div", {}, h("div", { class: "lp_brand" }, h("img", { class: "lp_logo lp_logowhite", src: "assets/logo.png", alt: "", width: "320", height: "94" }), h("div", { class: "lp_ftname" }, h("b", {}, t("lp_logo")), h("small", { lang: "en" }, t("lp_school")))), text("p", "lp_ft_p", "lp_ftp")),
    h("div", {}, text("h3", "lp_ft_contact"), h("ul", {},
      h("li", {}, link("mailto:" + EMAIL, "", EMAIL)), h("li", {}, link(PHONE_TEL, "", PHONE)), h("li", {}, link(SITE, "", "dlis-education.com", { target: "_blank", rel: "noopener" })))),
    h("div", {}, text("h3", "lp_ft_links"), h("ul", {},
      [["about", "lp_fl_about"], ["stages", "lp_fl_stages"], ["photos", "lp_fl_photos"], ["news", "lp_fl_news"], ["contact", "lp_fl_contact"]].map(([id, k]) => h("li", {}, h("a", { href: "#" + id, "data-go": id }, t(k)))),
      h("li", {}, h("button", { type: "button", class: "lp_linkbtn", "aria-haspopup": "dialog", onclick: (ev) => openChooser(ev.currentTarget) }, t("lp_signin")))))));

  // ------------------------------------------------------------ the chooser itself
  const opt = (cls, ic, key, onclick) => h("button", { type: "button", class: "lp_opt " + cls, onclick }, svg(P[ic], "lp_i lp_opti"), h("span", {}, h("span", { class: "lp_opttitle" }, t(key)), h("small", {}, t(key + "_d"))));
  card = h("div", { class: "lp_dlgcard", role: "dialog", "aria-modal": "true", "aria-labelledby": "lp_dlg_h" },
    h("button", { type: "button", class: "lp_x", "aria-label": t("lp_close"), onclick: closeChooser }, "×"),
    h("h2", { id: "lp_dlg_h" }, t("lp_signin")), h("p", {}, t("lp_dlg_p")),
    h("div", { class: "lp_optlist" },
      opt("lp_teacher", "teacher", "lp_o_teacher"),                 // a real button that does nothing: the teachers' site is not built yet
      opt("lp_family", "family", "lp_o_family", () => { closeChooser(); openFamily(); })));
  dlg = h("div", { class: "lp_dlg", hidden: true, onclick: (ev) => { if (ev.target === dlg) closeChooser(); } }, card);

  const main = h("main", { id: "lp_main", class: "lp_main", tabindex: "-1" }, hero, about, stages, subjects, staff, photos, news, contact);
  const root = h("div", { class: "lp_root" }, h("a", { class: "lp_skip", href: "#lp_main", onclick: (ev) => { ev.preventDefault(); main.focus(); } }, t("lp_skip")), header, main, footer, dlg);
  page.push(header, main, footer);

  // ------------------------------------------------------------ behaviour
  root.addEventListener("click", (ev) => {                              // the links to sections scroll, they do not change the address (the address is the router's)
    const a = ev.target.closest("a[data-go]"); if (!a) return;
    ev.preventDefault(); const to = root.querySelector("#" + a.dataset.go); if (!to) return;
    setMenu(false, false);
    to.scrollIntoView({ behavior: reduce() ? "auto" : "smooth", block: "start" });
    if (!to.hasAttribute("tabindex")) to.setAttribute("tabindex", "-1");
    to.focus({ preventScroll: true });
  });
  document.addEventListener("keydown", (ev) => {
    if (!dlg.hidden) {
      if (ev.key === "Escape") { ev.preventDefault(); closeChooser(); return; }
      if (ev.key === "Tab") {
        const f = focusables(); if (!f.length) return;
        if (ev.shiftKey && document.activeElement === f[0]) { ev.preventDefault(); f[f.length - 1].focus(); }
        else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
      }
      return;
    }
    if (ev.key === "Escape" && nav.hasAttribute("data-open")) { setMenu(false); menuBtn.focus(); }
  }, on);
  document.addEventListener("click", (ev) => { if (nav.hasAttribute("data-open") && !header.contains(ev.target)) setMenu(false, false); }, on);   // a click outside closes the menu
  window.addEventListener("resize", () => { if (window.innerWidth > 980) setMenu(false, false); }, on);

  // the cards fade in as they come into view; if the browser has no observer, or one never reaches them, they show anyway
  const shown = [...root.querySelectorAll(".lp_rv")], show = () => shown.forEach((e) => e.classList.add("lp_in"));
  if (!("IntersectionObserver" in window)) show();
  else {
    const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("lp_in"); io.unobserve(e.target); } }), { threshold: 0.12 });
    shown.forEach((e) => io.observe(e));
    const timer = setTimeout(show, 1200);
    ac.signal.addEventListener("abort", () => { clearTimeout(timer); io.disconnect(); });
  }

  root.lpDispose = () => { closeChooser(); ac.abort(); };
  return root;
}
