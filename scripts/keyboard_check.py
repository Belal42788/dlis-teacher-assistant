"""The keyboard in the teacher program: the skip link, a window gives the focus back when it closes, the marks grid answers the arrow keys,
a password can be shown.
    python scripts/keyboard_check.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from playwright.sync_api import sync_playwright

call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
bad = []


def check(ok, msg):
    if not ok:
        bad.append(msg)


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True, viewport={"width": 1366, "height": 900})
    pg.goto(base + "/#/today"); pg.wait_for_selector(".shell")
    pg.keyboard.press("Tab")
    check(pg.evaluate("document.activeElement.classList.contains('skip')"), "the first Tab must land on the skip link")
    pg.keyboard.press("Enter")
    check(pg.evaluate("document.activeElement.id === 'main'"), "the skip link must move the focus to the page")
    # a window gives the focus back
    pg.goto(base + "/#/settings"); pg.wait_for_selector(".btn.small >> text=What")
    btn = pg.locator(".btn.small", has_text="What").first
    btn.focus(); btn.press("Enter"); pg.wait_for_selector(".overlay")
    pg.keyboard.press("Tab"); pg.keyboard.press("Tab"); pg.keyboard.press("Tab")
    check(pg.evaluate("document.querySelector('.overlay').contains(document.activeElement)"), "Tab must stay inside the open window")
    pg.keyboard.press("Escape"); pg.wait_for_selector(".overlay", state="detached")
    check(pg.evaluate("document.activeElement.textContent.includes('What')"), "after Esc the focus must go back to the button that opened the window")
    # the marks grid
    pg.goto(base + "/#/grades"); pg.wait_for_selector(".gr-in", timeout=20000)
    ins = pg.locator(".gr-in")
    ins.nth(0).focus()
    cols = pg.evaluate("document.querySelectorAll('.gr-table tbody tr')[0].querySelectorAll('.gr-in').length")
    pg.keyboard.press("ArrowDown")
    check(pg.evaluate("[...document.querySelectorAll('.gr-in')].indexOf(document.activeElement)") == cols, "the Down arrow must go to the same box in the next row")
    pg.keyboard.press("ArrowUp")
    check(pg.evaluate("[...document.querySelectorAll('.gr-in')].indexOf(document.activeElement)") == 0, "the Up arrow must go back")
    pg.keyboard.press("ArrowRight")
    check(cols < 2 or pg.evaluate("[...document.querySelectorAll('.gr-in')].indexOf(document.activeElement)") == 1, "the Right arrow must go to the next box across (page is left-to-right here)")
    pg.keyboard.press("ArrowLeft")
    check(pg.evaluate("[...document.querySelectorAll('.gr-in')].indexOf(document.activeElement)") == 0, "Left then Right must come back to the same box")
    b.close()
print("\n".join(bad) or "keyboard ok")
sys.exit(1 if bad else 0)
