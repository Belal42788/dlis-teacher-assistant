"""Walks the main pages and lists text that is too faint against its background (WCAG AA: 4.5, large text 3.0)
and buttons that are too small to hit (under 32px high).
    python scripts/contrast_check.py          # prints the list; exits 1 when something is found"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "ar"})
PAGES = ["today", "timetable", "calendar", "tasks", "scheme", "docs", "library", "chat", "classes", "grades", "behavior", "messages", "announcements", "settings", "help"]
JS = """() => {
  const num = (s) => s.match(/[\\d.]+/g).map(Number);
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const bgOf = (e) => { let c = [255, 255, 255]; const chain = []; for (let n = e; n; n = n.parentElement) chain.push(n);
    for (const n of chain.reverse()) { const v = getComputedStyle(n).backgroundColor; if (!v || v === "transparent") continue; const a = num(v); const al = a.length > 3 ? a[3] : 1; if (al === 0) continue; c = c.map((x, i) => x * (1 - al) + a[i] * al); } return c; };
  const out = [], seen = new Set();
  for (const e of document.querySelectorAll("body *")) {
    if (!e.offsetParent && getComputedStyle(e).position !== "fixed") continue;
    const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().length > 0);
    if (!own) continue;
    const cs = getComputedStyle(e); if (cs.visibility === "hidden" || +cs.opacity === 0) continue;
    const fg = num(cs.color), al = fg.length > 3 ? fg[3] : 1, bg = bgOf(e), mix = fg.slice(0, 3).map((x, i) => x * al + bg[i] * (1 - al));
    const l1 = lum(mix), l2 = lum(bg), r = (Math.max(l1, l2) + .05) / (Math.min(l1, l2) + .05);
    const size = parseFloat(cs.fontSize), big = size >= 24 || (size >= 18.66 && +cs.fontWeight >= 700);
    if (e.disabled || e.closest("[disabled]")) continue;
    if (r < (big ? 3 : 4.5)) { const k = e.tagName + "." + e.className + " " + cs.color + " on " + bg.map(Math.round); if (!seen.has(k)) { seen.add(k); out.push(`${r.toFixed(2)}  ${k}  «${e.textContent.trim().slice(0, 24)}»`); } }
  }
  return out;
}"""
SMALL = """() => [...document.querySelectorAll("button, a.btn, .btn, summary, [role=tab]")].filter((e) => e.offsetParent && !e.disabled && e.getBoundingClientRect().height > 0 && e.getBoundingClientRect().height < 32).map((e) => e.tagName + "." + e.className + " " + Math.round(e.getBoundingClientRect().height) + "px «" + e.textContent.trim().slice(0, 20) + "»")"""
bad = []
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True, viewport={"width": 1366, "height": 900})
    for name in PAGES:
        pg.goto(base + "/#/" + name); pg.wait_for_timeout(1200)
        for x in pg.evaluate(JS): bad.append(f"[{name}] contrast {x}")
        for x in sorted(set(pg.evaluate(SMALL))): bad.append(f"[{name}] small {x}")
    b.close()
print("\n".join(bad) or "contrast ok")
sys.exit(1 if bad else 0)
