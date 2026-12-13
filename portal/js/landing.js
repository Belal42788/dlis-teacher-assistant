"use strict";
// The school's public page: what a visitor sees before signing in. Everything on it is public school information;
// it asks the server for nothing.
// The markup is the reviewed design, kept whole in landing-page.js so the page and its stylesheet stay one piece;
// this file mounts it and gives it its behaviour. main.js puts it in #app and calls node.lpDispose() when the page
// is replaced.
import { LANDING_HTML } from "./landing-page.js";
import { state } from "./core.js";

const reduceMotion = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function landing({ switchLang, openFamily }) {
  const box = document.createElement("div");
  box.innerHTML = LANDING_HTML;
  const root = box.firstElementChild;                       // .lp_root
  const ac = new AbortController(), on = { signal: ac.signal };
  const html = document.documentElement;
  html.classList.add("lp_page");

  const header = root.querySelector(".lp_hd");
  const nav = root.querySelector("#lp_nav");
  const menuBtn = root.querySelector(".lp_menubtn");
  const dlg = root.querySelector(".lp_dlg");
  const mainEl = root.querySelector("#lp_main");

  // ---------------------------------------------------------------- the menu
  const setMenu = (open) => {
    if (!nav || !menuBtn) return;
    if (open) nav.setAttribute("data-open", "true"); else nav.removeAttribute("data-open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  };
  if (menuBtn) menuBtn.addEventListener("click", () => setMenu(!nav.hasAttribute("data-open")), on);
  if (header) document.addEventListener("click", (ev) => { if (nav && nav.hasAttribute("data-open") && !header.contains(ev.target)) setMenu(false); }, on);
  window.addEventListener("resize", () => { if (window.innerWidth > 980) setMenu(false); }, on);

  // ------------------------------------------------------- the sign-in chooser
  const focusables = () => [...dlg.querySelectorAll("button, a[href], [tabindex]:not([tabindex='-1'])")].filter((e) => !e.disabled);
  const openChooser = () => {
    if (!dlg) return;
    dlg.hidden = false; html.classList.add("lp_lock");
    const first = dlg.querySelector(".lp_opt"); if (first) first.focus({ preventScroll: true });
  };
  const closeChooser = () => {
    if (!dlg) return;
    dlg.hidden = true; html.classList.remove("lp_lock");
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
    setMenu(false);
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
  const frames = [...root.querySelectorAll(".lp_frame")];
  let fade = 0;
  if (frames.length > 1 && !reduceMotion()) {
    let cur = 0;
    fade = setInterval(() => {
      const next = (cur + 1) % frames.length;
      const nf = frames[next], cf = frames[cur];
      nf.style.zIndex = "3"; nf.classList.add("is-on");
      setTimeout(() => { cf.classList.remove("is-on"); cf.style.zIndex = "1"; nf.style.zIndex = "1"; }, 1100);
      cur = next;
    }, 5000);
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
    if (!reduceMotion()) {
      let half = 0, pos = 0, speed = 0, started = false, paused = false, last = 0;
      const measure = () => { const prev = half; half = strip.getBoundingClientRect().width / 2; if (!(half > 0)) { half = prev; return; } speed = half / 72000; if (prev > 0) pos = pos / prev * half; if (pos >= half) pos -= half; scroller.scrollLeft = pos; };
      const step = (ts) => { if (!started) return; if (!last) last = ts; let dt = ts - last; last = ts; if (dt > 200) dt = 200; if (!paused && half > 0) { pos += speed * dt; if (pos >= half) pos -= half; scroller.scrollLeft = pos; } stripRaf = requestAnimationFrame(step); };
      const go = () => { if (started) return; measure(); if (!(half > 0)) { stripTimer = setTimeout(go, 400); return; } started = true; last = 0; stripRaf = requestAnimationFrame(step); };
      scroller.addEventListener("mouseenter", () => { paused = true; }, on);
      scroller.addEventListener("mouseleave", () => { paused = false; }, on);
      scroller.addEventListener("focusin", () => { paused = true; }, on);
      scroller.addEventListener("focusout", () => { paused = false; }, on);
      window.addEventListener("resize", measure, on);
      stripTimer = setTimeout(go, 2500);
      Promise.all([...strip.querySelectorAll("img")].map((i) => (i.decode ? i.decode().catch(() => {}) : 0))).then(() => { clearTimeout(stripTimer); go(); });
    }
  }

  root.lpDispose = () => {
    closeChooser();
    ac.abort();
    if (io) io.disconnect();
    clearTimeout(timer); clearInterval(fade); clearTimeout(stripTimer);
    if (stripRaf) cancelAnimationFrame(stripRaf);
    html.classList.remove("lp_page", "lp_lock");
  };
  return root;
}
