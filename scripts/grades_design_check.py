"""Weekly marks, design C, in a real browser: Enter goes down and Tab goes across, an absent student's marks stay and count,
the side panel shows the numbers, and the filled-boxes counter counts only what needs filling."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_data import base, call
from page_watch import open_app, watch
from playwright.sync_api import sync_playwright

call("PUT", "/api/settings", {"teacher_name": "T", "subject": "ICT", "setup_done": True})
call("POST", "/api/whats-new/seen", {})
call("PUT", "/api/prefs", {"language": "en"})
errors, bad = [], []
SHOT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(ok, msg):
    if not ok:
        bad.append(msg)
        print("PROBLEM:", msg)


rid = call("GET", "/api/structure")["rooms"][0]["id"]
call("PUT", f"/api/rooms/{rid}/students", {"names": [f"Student {i:02d}" for i in range(1, 13)]})
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(bypass_csp=True, viewport={"width": 1400, "height": 1100})
    watch(pg, errors, "grades-design", ignore=("Failed to load resource",))
    open_app(pg, base, "/#/grades")
    pg.wait_for_selector(".gr-table tbody tr .gr-in")
    ins = pg.locator(".gr-table tbody tr:nth-child(1) .gr-in")
    ins.nth(0).fill("10"); ins.nth(0).press("Tab")
    pg.keyboard.type("9")                                                      # Tab went to the next box of the same row
    check(ins.nth(1).input_value() == "9", "Tab must move across the row")
    ins.nth(1).press("Enter")
    check(pg.evaluate("document.activeElement.closest('tr') === document.querySelector('.gr-table tbody tr:nth-child(2)')"), "Enter must move down to the next row")
    check(pg.evaluate("[...document.querySelectorAll('.gr-table tbody tr:nth-child(2) .gr-in')].indexOf(document.activeElement)") == 1, "Enter must stay in the same column")
    # an absent student keeps the marks that were typed
    row2 = pg.locator(".gr-table tbody tr:nth-child(2)")
    row2.locator(".gr-in").nth(0).fill("4")
    row2.locator("input[type=checkbox]").check()
    check(row2.locator(".gr-in").nth(0).input_value() == "4" and row2.locator(".gr-in").nth(0).is_enabled(), "an absent student's marks stay and can still be typed")
    check(pg.locator(".gr-table tbody tr:nth-child(2) .gr-tag").is_visible(), "an absent student's row carries the tag")
    pg.wait_for_timeout(1200)
    first_total = pg.locator(".gr-table tbody tr:nth-child(1) .gr-tot b").inner_text()
    check(first_total == "19", f"total of the first student: {first_total}")
    check(pg.locator(".gr-table tbody tr:nth-child(2) .gr-tot b").inner_text() == "4", "an absent student's total is shown")
    avg = pg.locator(".gr-side .gr-card").first.locator(".gr-big").inner_text()
    check(avg == "11.5", f"the class average counts the absent student's marks: {avg}")   # (19 + 4) / 2
    check(pg.locator(".gr-side").inner_text().count("Absences") == 1 and pg.locator(".gr-side .gr-card").nth(3).locator(".gr-big").inner_text() == "1", "absences counter")
    empty = pg.locator(".gr-empty")
    # 11 students need filling (the absent one does not): 11 x 5 boxes, 3 typed (10 and 9 in the first row; the absent one is not counted)
    check(empty.locator(".gr-num b").inner_text() == "2" and "55" in empty.inner_text(), f"the counter counts only what needs filling (2 of 55 are filled): {empty.inner_text()!r}")
    # the data was saved with the absence and the marks
    pg.wait_for_timeout(900)
    sels = pg.locator(".pick-row select")
    tri, week = sels.nth(1).input_value(), sels.nth(2).input_value()                  # the page opens on the current week
    got = call("GET", f"/api/grades?room={rid}&tri={tri}&week={week}")["students"][1]
    check(got["absent"] and got["marks"].get("behavior") == 4, f"saved: {got}")
    # a mark above its maximum is flagged at once, is not in the total, and does not stop the rest of the sheet from being saved
    r4 = pg.locator(".gr-table tbody tr:nth-child(4)")
    r4.locator(".gr-in").nth(0).fill("99")
    check(r4.locator(".gr-in").nth(0).get_attribute("aria-invalid") == "true", "99 in a part out of 10 must be flagged at once")
    pg.wait_for_timeout(400)                                           # the border colour fades
    check(r4.locator(".gr-in").nth(0).evaluate("e => e === document.activeElement && getComputedStyle(e).borderTopColor") == "rgb(200, 71, 61)",
          "the box is red, not blue, while it is still focused")
    check(pg.locator(".banner.bad").is_visible(), "the red notice must show")
    check(r4.locator(".gr-tot b").inner_text() == "—", "a wrong mark is not in the total")
    r5 = pg.locator(".gr-table tbody tr:nth-child(5)")
    r5.locator(".gr-in").nth(0).fill("7")
    pg.wait_for_timeout(1500)
    pg.reload(); pg.wait_for_selector(".gr-table tbody tr .gr-in")
    check(pg.locator(".gr-table tbody tr:nth-child(5) .gr-in").nth(0).input_value() == "7", "the valid mark typed after the wrong one must be saved")
    check(pg.locator(".gr-table tbody tr:nth-child(4) .gr-in").nth(0).input_value() == "", "the wrong mark is not saved")
    if SHOT:
        pg.screenshot(path=SHOT, full_page=True)
    b.close()

print("PROBLEMS:" if bad or errors else "grades design ok", bad or errors or "")
sys.exit(1 if bad or errors else 0)
