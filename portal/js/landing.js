"use strict";
// The school's public page: what a visitor sees before signing in. Everything on it is public school information;
// it asks the server for nothing.
// The markup is the reviewed design, kept whole in landing-page.js so the page and its stylesheet stay one piece;
// this file mounts it and gives it its behaviour. main.js puts it in #app and calls node.lpDispose() when the page
// is replaced.
import { LANDING_HTML } from "./landing-page.js";
import { EN } from "./landing-en.js";
import { state, raw, CFG, fmtDay } from "./core.js";

// The news the school ticked "show on the website" for, from the public_news view (anonymous, read only).
// One request per visit; if it fails or nothing is ticked, the written-in items in the page stay.
let newsRequest = null;
const publicNews = () => newsRequest || (newsRequest = raw("GET", "/rest/v1/public_news?select=id,title,body,title_en,body_en,image_path,image_path_en,starts_on,created_at&order=starts_on.desc,created_at.desc&limit=3")
  .then((rows) => (Array.isArray(rows) ? rows : [])).catch(() => { newsRequest = null; return []; }));
const side = (a, f) => { const ar = a[f] || "", en = a[f + "_en"] || ""; return state.lang === "en" ? en || ar : ar || en; };
const pictureOf = (a) => (state.lang === "en" ? a.image_path_en || a.image_path : a.image_path || a.image_path_en) || "";

const reduceMotion = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function landing({ switchLang, openFamily }) {
  const box = document.createElement("div");
  box.innerHTML = LANDING_HTML;
  const root = box.firstElementChild;                       // .lp_root

  // ---------------------------------------------------------------- English
  // The page is written in Arabic; landing-en.js holds the same words in English (the ChatGPT translation).
  // A language switch redraws the page, so this runs on every mount and needs no live toggling.
  // The news items are not in the map: their English comes from the announcements table.
  if (state.lang === "en") {
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const key = n.nodeValue.trim(), en = EN[key];
      if (en) n.nodeValue = n.nodeValue.replace(key, () => en);
    }
    root.querySelectorAll("[alt], [aria-label], [title]").forEach((e) => ["alt", "aria-label", "title"].forEach((a) => {
      const v = e.getAttribute(a), en = v && EN[v.trim()];
      if (en) e.setAttribute(a, en);
    }));
    const pill = root.querySelector(".lp_lang span");            // the pill offers the other language, as before
    if (pill) { pill.textContent = "العربية"; pill.setAttribute("lang", "ar"); }
  }
  const ac = new AbortController(), on = { signal: ac.signal };
  const html = document.documentElement;
  html.classList.add("lp_page");

  const header = root.querySelector(".lp_hd");
  const nav = root.querySelector("#lp_nav");
  const menuBtn = root.querySelector(".lp_menubtn");
  const dlg = root.querySelector(".lp_dlg");
  const mainEl = root.querySelector("#lp_main");

  // ---------------------------------------------------------------- the menu
  const setMenu = (open, refocus = true) => {
    if (!nav || !menuBtn) return;
    if (open) { nav.setAttribute("data-open", "true"); const f = nav.querySelector("a"); if (f) f.focus({ preventScroll: true }); }
    else nav.removeAttribute("data-open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (!open && refocus && nav.contains(document.activeElement)) menuBtn.focus({ preventScroll: true });
  };
  if (menuBtn) menuBtn.addEventListener("click", () => setMenu(!nav.hasAttribute("data-open")), on);
  if (header) document.addEventListener("click", (ev) => { if (nav && nav.hasAttribute("data-open") && !header.contains(ev.target)) setMenu(false, false); }, on);
  window.addEventListener("resize", () => { if (window.innerWidth > 980) setMenu(false); }, on);

  // ------------------------------------------------------- the sign-in chooser
  const focusables = () => [...dlg.querySelectorAll("button, a[href], [tabindex]:not([tabindex='-1'])")].filter((e) => !e.disabled);
  // the parts of the page that stop answering while the chooser is open
  const behind = [header, mainEl, root.querySelector(".lp_ft")].filter(Boolean);
  let opener = null;                                        // the button that opened the chooser, to go back to
  const openChooser = (ev) => {
    if (!dlg) return;
    opener = (ev && ev.currentTarget) || document.activeElement;
    dlg.hidden = false; html.classList.add("lp_lock");
    behind.forEach((e) => { e.inert = true; });
    const first = dlg.querySelector(".lp_opt"); if (first) first.focus({ preventScroll: true });
  };
  const closeChooser = () => {
    if (!dlg) return;
    dlg.hidden = true; html.classList.remove("lp_lock");
    behind.forEach((e) => { e.inert = false; });
    if (opener && opener.isConnected) opener.focus({ preventScroll: true });
    opener = null;
  };
  root.querySelectorAll('[aria-haspopup="dialog"]').forEach((b) => b.addEventListener("click", openChooser, on));
  if (dlg) {
    dlg.addEventListener("click", (ev) => { if (ev.target === dlg) closeChooser(); }, on);
    const x = dlg.querySelector(".lp_x"); if (x) x.addEventListener("click", closeChooser, on);
    const family = dlg.querySelector(".lp_opt.lp_family");
    if (family) family.addEventListener("click", () => { closeChooser(); openFamily(); }, on);
    const teacher = dlg.querySelector(".lp_opt.lp_teacher");
    if (teacher) teacher.addEventListener("click", () => { closeChooser(); }, on);
  }
  document.addEventListener("keydown", (ev) => {
    if (dlg && !dlg.hidden) {
      if (ev.key === "Escape") { ev.preventDefault(); closeChooser(); return; }
      if (ev.key === "Tab") {
        const f = focusables(); if (!f.length) return;
        if (ev.shiftKey && document.activeElement === f[0]) { ev.preventDefault(); f[f.length - 1].focus(); }
        else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
      }
      return;
    }
    if (ev.key === "Escape" && nav && nav.hasAttribute("data-open")) { setMenu(false); if (menuBtn) menuBtn.focus(); }
  }, on);

  // --------------------------------------------------------- the language pill
  const pill = root.querySelector(".lp_lang");
  if (pill) pill.addEventListener("click", () => switchLang(state.lang === "ar" ? "en" : "ar"), on);

  // ------------------------------------------- links to sections scroll, they do not change the address
  root.addEventListener("click", (ev) => {
    const a = ev.target.closest("a[data-go]"); if (!a) return;
    ev.preventDefault();
    const to = root.querySelector("#" + a.dataset.go); if (!to) return;
    setMenu(false, false);
    to.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
    if (!to.hasAttribute("tabindex")) to.setAttribute("tabindex", "-1");
    to.focus({ preventScroll: true });
  }, on);
  const skip = root.querySelector(".lp_skip");
  if (skip && mainEl) skip.addEventListener("click", (ev) => { ev.preventDefault(); mainEl.focus(); }, on);

  // --------------------------------------------------------- the cards fade in
  const shown = [...root.querySelectorAll(".lp_rv")], showAll = () => shown.forEach((e) => e.classList.add("lp_in"));
  let io = null, timer = 0;
  if (!("IntersectionObserver" in window)) showAll();
  else {
    io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("lp_in"); io.unobserve(e.target); } }), { threshold: 0.12 });
    shown.forEach((e) => io.observe(e));
    timer = setTimeout(showAll, 1200);
  }

  // ------------------------------------------------------ the hero cross-fade
  // One chain owns the whole cycle: the frame fading out and the frame fading in
  // are always the same pair, and every frame's layer is set on every step, so no
  // frame can be left on top. Under reduced motion the picture still changes, it
  // just does not fade.
  const frames = [...root.querySelectorAll(".lp_frame")];
  let fade = 0, fadeHold = 0, advance = null, heroPaused = false, pending = null;
  if (frames.length > 1) {
    const calm = reduceMotion();
    let cur = 0;
    const paint = (i) => {
      frames.forEach((f, k) => {
        const on = k === i;
        f.classList.toggle("is-on", on);
        f.style.opacity = on ? "1" : "0";
        f.style.zIndex = on ? "2" : "1";
        if (on) f.removeAttribute("aria-hidden"); else f.setAttribute("aria-hidden", "true");
      });
    };
    // after the tab has been away, a half-finished fade can leave a frame stuck at
    // full opacity; snap every frame to its real state with the transition off
    const snap = (i) => {
      frames.forEach((f) => { f.style.transition = "none"; });
      paint(i);
      void root.offsetWidth;
      frames.forEach((f) => { f.style.transition = ""; });
    };
    paint(0);
    // the step that ends a fade: the old frame goes under, the new one stays on top
    const commit = (cf, nf, next) => () => {
      fadeHold = 0; pending = null;
      cf.classList.remove("is-on");
      cf.style.opacity = "0";
      cf.style.zIndex = "1";
      cf.setAttribute("aria-hidden", "true");
      nf.style.zIndex = "2";
      cur = next;
    };
    advance = () => {
      if (heroPaused) return;
      const next = (cur + 1) % frames.length;
      const nf = frames[next], cf = frames[cur];
      const show = () => {
        if (!root.isConnected) return;
        nf.style.zIndex = "3";
        nf.classList.add("is-on");
        nf.style.opacity = "1";
        nf.removeAttribute("aria-hidden");
        pending = commit(cf, nf, next);
        fadeHold = setTimeout(pending, calm ? 0 : 1100);
      };
      const img = nf.querySelector("img");
      if (img && !img.complete && img.decode) img.decode().then(show).catch(show); else show();
      fade = setTimeout(advance, 5000);
    };
    fade = setTimeout(advance, 5000);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden || heroPaused) return;
      clearTimeout(fade); clearTimeout(fadeHold);
      if (pending) pending();
      snap(cur);
      fade = setTimeout(advance, 5000);
    }, on);
  }

  // the visitor can stop the slideshow and start it again
  const heroPause = root.querySelector(".lp_shotcol .lp_pause");
  if (heroPause && frames.length > 1) {
    const stopTxt = heroPause.querySelector(".lp_ptxt_stop"), playTxt = heroPause.querySelector(".lp_ptxt_play");
    heroPause.addEventListener("click", () => {
      heroPaused = !heroPaused;
      heroPause.setAttribute("aria-pressed", heroPaused ? "true" : "false");
      heroPause.classList.toggle("is-paused", heroPaused);
      heroPause.setAttribute("aria-label", (heroPaused ? playTxt : stopTxt).textContent);
      clearTimeout(fade); clearTimeout(fadeHold);
      if (pending) pending();                    // a fade caught in the air is finished here, so the index matches the picture
      if (!heroPaused) fade = setTimeout(advance, 5000);
    }, on);
  }

  // -------------------------------------------------------- the photo strip
  const strip = root.querySelector(".lp_phrow");
  let stripTimer = 0, stripRaf = 0;
  if (strip) {
    [...strip.children].forEach((f) => {
      const c = f.cloneNode(true); c.setAttribute("aria-hidden", "true");
      const i = c.querySelector("img"); if (i) i.alt = "";
      strip.appendChild(c);
    });
    const scroller = strip.parentNode;
    const stripPause = scroller.parentNode.querySelector(".lp_pause");
    if (!reduceMotion()) {
      let half = 0, pos = 0, speed = 0, started = false, paused = false, manualPause = false, last = 0;
      if (stripPause) {
        const stopTxt = stripPause.querySelector(".lp_ptxt_stop"), playTxt = stripPause.querySelector(".lp_ptxt_play");
        stripPause.addEventListener("click", () => {
          manualPause = !manualPause;
          stripPause.setAttribute("aria-pressed", manualPause ? "true" : "false");
          stripPause.classList.toggle("is-paused", manualPause);
          stripPause.setAttribute("aria-label", (manualPause ? playTxt : stopTxt).textContent);
        }, on);
      }
      const measure = () => { const prev = half; half = strip.getBoundingClientRect().width / 2; if (!(half > 0)) { half = prev; return; } speed = half / 72000; if (prev > 0) pos = pos / prev * half; if (pos >= half) pos -= half; scroller.scrollLeft = pos; };
      const step = (ts) => { if (!started) return; if (!last) last = ts; let dt = ts - last; last = ts; if (dt > 200) dt = 200; if (!paused && !manualPause && half > 0) { pos += speed * dt; if (pos >= half) pos -= half; scroller.scrollLeft = pos; } stripRaf = requestAnimationFrame(step); };
      const go = () => { if (started) return; measure(); if (!(half > 0)) { stripTimer = setTimeout(go, 400); return; } started = true; last = 0; stripRaf = requestAnimationFrame(step); };
      let drag = null;
      scroller.addEventListener("pointerdown", (ev) => {
        if (ev.pointerType === "mouse") return;                       // a mouse already pauses on hover
        drag = { x: ev.clientX, at: scroller.scrollLeft }; paused = true;
      }, on);
      scroller.addEventListener("pointermove", (ev) => {
        if (!drag) return;
        scroller.scrollLeft = drag.at - (ev.clientX - drag.x);
        if (ev.cancelable) ev.preventDefault();
      }, on);
      const letGo = () => {
        if (!drag) return;
        drag = null; paused = false;
        if (half > 0) { pos = scroller.scrollLeft % half; if (pos < 0) pos += half; }   // carry on from where the finger left it
      };
      scroller.addEventListener("pointerup", letGo, on);
      scroller.addEventListener("pointercancel", letGo, on);
      scroller.addEventListener("mouseenter", () => { paused = true; }, on);
      scroller.addEventListener("mouseleave", () => { paused = false; }, on);
      scroller.addEventListener("focusin", () => { paused = true; }, on);
      scroller.addEventListener("focusout", () => { paused = false; }, on);
      window.addEventListener("resize", measure, on);
      stripTimer = setTimeout(go, 2500);
      Promise.all([...strip.querySelectorAll("img")].slice(0, 4).map((i) => (i.decode ? i.decode().catch(() => {}) : 0))).then(() => { clearTimeout(stripTimer); go(); });   // wait for the first few, not for all 15
    }
  }

  // ------------------------------------------------------------- the news block
  const newsList = root.querySelector("#lp_newslist");
  if (newsList) publicNews().then((rows) => {
    const shown = rows.filter((a) => side(a, "title"));
    if (!shown.length || ac.signal.aborted) return;
    newsList.replaceChildren(...shown.map((a) => {
      const item = document.createElement("div"); item.className = "lp_nw lp_rv lp_in";
      const tag = document.createElement("div"); tag.className = "lp_tag"; tag.textContent = fmtDay(a.starts_on) || "";
      const body = document.createElement("div");
      const ttl = document.createElement("b"); ttl.textContent = side(a, "title"); body.appendChild(ttl);
      const txt = side(a, "body");
      if (txt) { const sp = document.createElement("span"); sp.className = "lp_nwbody"; sp.textContent = txt; body.appendChild(sp); }
      const pic = pictureOf(a);
      if (pic) {
        const img = document.createElement("img"); img.className = "lp_nwimg"; img.alt = ""; img.loading = "lazy";
        img.src = `${CFG.url}/storage/v1/object/public/announce/${String(pic).split("/").map(encodeURIComponent).join("/")}`;
        body.appendChild(img);
      }
      item.append(tag, body);
      return item;
    }));
  });

  root.lpDispose = () => {
    closeChooser();
    ac.abort();
    if (io) io.disconnect();
    clearTimeout(timer); clearTimeout(fade); clearTimeout(fadeHold); clearTimeout(stripTimer);
    if (stripRaf) cancelAnimationFrame(stripRaf);
    html.classList.remove("lp_page", "lp_lock");
  };
  return root;
}
