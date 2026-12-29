"""The handouts: quiz paper, revision sheet, cover sheet for a substitute, revision-pack cover, the cover joined to a body, and the plain document for the extra tools."""
from __future__ import annotations

import copy
import re
from pathlib import Path

from docx import Document
from docx.shared import Pt
from docx.text.paragraph import Paragraph

from .docx_helpers import _borders, _clean, _first_run, _scrub, _shade, save_to, set_par, styled_par
from .quiz_text import _kind

def fill_quiz(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: grade_label ('4' or 'KG 1'), trimester, week, number, questions(list), with_answers"""
    ctx = _scrub(ctx)
    doc = Document(str(template))
    pars = doc.paragraphs
    label = _clean(ctx.get("grade_label"))
    grade_text = label if label.upper().startswith("KG") else f"Grade {label}"
    head = doc.tables[0].rows[0].cells[1].paragraphs
    set_par(head[0], f"{_clean(ctx.get('subject'))} Department")
    set_par(head[1], f"{grade_text} - Trimester {ctx.get('trimester', '')}")
    set_par(head[2], f"Quiz {ctx.get('number', 1)}: Week {ctx.get('week', '')}")
    total = len(ctx.get("questions") or [])
    score = doc.tables[1].rows[1].cells[2].paragraphs[0]
    set_par(score, f"Score:  ____ / {total}")

    anchor = pars[2]            # the empty line under the student table: the questions go here, "Good luck!" stays last
    font = _first_run(pars[4]).font.name if len(pars) > 4 else None

    def add_par(after: Paragraph, text: str, bold: bool = False, indent: float = 0, space_after: float = 4) -> Paragraph:
        new = copy.deepcopy(pars[3]._p)
        after._p.addnext(new)
        p = Paragraph(new, after._parent)
        for rr in list(p.runs):
            rr._r.getparent().remove(rr._r)
        run = p.add_run(text)
        run.bold = bold
        run.underline = False
        run.font.size = Pt(12)
        if font:
            run.font.name = font
        p.paragraph_format.left_indent = Pt(indent)
        p.paragraph_format.space_after = Pt(space_after)
        p.alignment = 0   # left: the template's empty lines are centred
        return p

    questions = ctx.get("questions") or []
    last = anchor
    keys = []
    for i, q in enumerate(questions, 1):
        kind = q.get("type") or _kind({"q": q["q"], "options": q.get("options") or [], "pairs": q.get("pairs") or []})
        last = add_par(last, f"{i}. {q['q']}", bold=True, space_after=2)
        if kind == "match" and q.get("pairs"):
            pairs = q["pairs"]
            order = [(j + 1) % len(pairs) for j in range(len(pairs))]  # right column in a shifted order so it is not already matched
            for j, (left, _r) in enumerate(pairs, 1):
                last = add_par(last, f"{j}) {left}", indent=22, space_after=1)
            last = add_par(last, "", space_after=1)
            for k, j in enumerate(order):
                last = add_par(last, f"{chr(97 + k)}) {pairs[j][1]}", indent=22, space_after=1)
            keys.append(f"{i}- " + " ".join(f"{n + 1}-{chr(97 + order.index(n))}" for n in range(len(pairs))))
        elif kind in ("mcq", "tf"):
            for letter, opt in q["options"]:
                last = add_par(last, f"{letter.lower()}) {opt}", indent=22, space_after=1)
            if q.get("answer"):
                keys.append(f"{i}-{q['answer'].upper()}")
        elif kind == "essay":
            for _ in range(2):
                last = add_par(last, "_" * 70, indent=22, space_after=2)
            if q.get("answer"):
                keys.append(f"{i}- {q['answer']}")
        else:
            if q.get("answer"):
                keys.append(f"{i}- {q['answer']}")
        last = add_par(last, "", space_after=4)
    if ctx.get("with_answers") and keys:
        last = add_par(last, "Answer key", bold=True)
        for k in keys:
            last = add_par(last, k, space_after=1)
    return save_to(doc, out)


def parse_revision_text(text: str, kind: str) -> list:
    """kind 'words': 'word: meaning' per line; 'points': one per line; 'questions': 'question | answer' per line."""
    out = []
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = re.sub(r"^\s*(?:[-*\u2022]|\d+\s*[.)])\s*", "", raw).strip()
        if not line:
            continue
        if kind == "points":
            out.append(line)
        elif kind == "words":
            m = re.split(r"\s*[:\u2013\u2014=]\s*|\s+-\s+", line, maxsplit=1)
            out.append((m[0].strip(), m[1].strip() if len(m) > 1 else ""))
        else:
            m = re.split(r"\s*\|\s*", line, maxsplit=1)
            out.append((m[0].strip(), m[1].strip() if len(m) > 1 else ""))
    return out


def fill_revision(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: grade_label, trimester, week (0 = whole trimester), title, words[(w, meaning)], points[str], questions[(q, a)], with_answers"""
    from docx.shared import RGBColor
    ctx = _scrub(ctx)
    doc = Document(str(template))
    pars = doc.paragraphs
    r = pars[1].runs
    label = _clean(ctx.get("grade_label"))
    if label.upper().startswith("KG"):
        r[0].text, r[2].text = "KG", label[2:].strip() or ""
    else:
        r[2].text = label
    r[6].text = str(ctx.get("trimester", ""))
    if ctx.get("week"):
        r[10].text = str(ctx["week"])
    else:
        r[8].text = ""; r[9].text = ""; r[10].text = ""
        # "Grade 4 Trimester 1" only when the sheet covers the whole trimester
    set_par(pars[2], f"Revision Sheet: {_clean(ctx.get('title'))}")
    for p in pars[3:]:
        p._p.getparent().remove(p._p)
    font = _first_run(pars[2]).font.name
    BLUE, GREEN = RGBColor(0x1F, 0x2A, 0x5C), RGBColor(0x2F, 0x82, 0xA8)

    def para(text: str, **kw):
        return styled_par(doc, text, font=font, **{"size": 11.5, "after": 3, **kw})

    words, points, qs = ctx.get("words") or [], ctx.get("points") or [], ctx.get("questions") or []
    if words:
        para("Key words", bold=True, size=14, color=GREEN, before=8, after=4)
        table = doc.add_table(rows=1, cols=2)
        _borders(table)
        for c, txt in zip(table.rows[0].cells, ("Word", "Meaning")):
            _shade(c, "2F82A8"); set_par(c.paragraphs[0], txt)
            for rr in c.paragraphs[0].runs:
                rr.bold = True; rr.font.size = Pt(11); rr.font.color.rgb = RGBColor(255, 255, 255)
        for i, (w, m) in enumerate(words):
            row = table.add_row().cells
            set_par(row[0].paragraphs[0], w); set_par(row[1].paragraphs[0], m)
            for c in row:
                if i % 2:
                    _shade(c, "EEF6FA")
                for rr in c.paragraphs[0].runs:
                    rr.font.size = Pt(11)
            for rr in row[0].paragraphs[0].runs:
                rr.bold = True
        for row in table.rows:
            row.cells[0].width = Pt(130); row.cells[1].width = Pt(340)
    if points:
        para("Remember", bold=True, size=14, color=GREEN, before=12, after=4)
        for p_ in points:
            para("\u2022  " + p_, indent=10, after=3)
    if qs:
        para("Check yourself", bold=True, size=14, color=GREEN, before=12, after=4)
        for i, (q, _a) in enumerate(qs, 1):
            para(f"{i}. {q}", bold=True, after=2)
            para("_" * 70, size=10, indent=14, after=6, color=RGBColor(0x9B, 0xB7, 0xC6))
        if ctx.get("with_answers") and any(a for _, a in qs):
            para("Answers", bold=True, size=14, color=BLUE, before=14, after=4)
            for i, (_q, a) in enumerate(qs, 1):
                if a:
                    para(f"{i}. {a}", indent=10, after=2)
    return save_to(doc, out)


def fill_cover(template: Path, out: Path, ctx: dict) -> Path:
    """ctx: date, teacher, subject, lessons[{period,start,end,room,students,topic,objectives,activities,slides,last_topic,last_slide,last_total,remember}]"""
    from docx.shared import RGBColor
    ctx = _scrub(ctx)
    doc = Document(str(template))
    pars = doc.paragraphs
    set_par(pars[1], "Cover sheet for a substitute teacher")
    set_par(pars[2], _clean(ctx.get("date")))
    for p in pars[3:]:
        p._p.getparent().remove(p._p)
    font = _first_run(pars[2]).font.name
    BLUE, GREEN = RGBColor(0x1F, 0x2A, 0x5C), RGBColor(0x2F, 0x82, 0xA8)

    def para(text="", **kw):
        return styled_par(doc, text, font=font, **kw)

    def line(label, value):
        if not value:
            return
        p = doc.add_paragraph()
        a = p.add_run(label + " "); a.bold = True; a.font.size = Pt(11)
        b = p.add_run(_clean(value)); b.font.size = Pt(11)
        if font:
            a.font.name = b.font.name = font
        p.paragraph_format.space_after = Pt(2); p.paragraph_format.left_indent = Pt(10)

    para(f"Teacher: {_clean(ctx.get('teacher'))}   Subject: {_clean(ctx.get('subject'))}", size=11, after=6)
    for L in ctx.get("lessons") or []:
        when = f"{L['start']} – {L['end']}" if L.get("start") else ""
        para(f"Period {L['period']}  ·  {when}  ·  {L['room']}  ({L['students']} students)", bold=True, size=13, color=GREEN, before=10, after=3)
        line("Topic:", L.get("topic")) if L.get("topic") else line("Topic:", "Not planned in the app. Please continue from the textbook.")
        line("Objectives:", L.get("objectives"))
        line("Activities:", L.get("activities"))
        if L.get("slides"):
            line("Slides:", f"{L['slides']} slides prepared (ask the class to open the lesson slides).")
        if L.get("last_topic") or L.get("last_slide"):
            where = _clean(L.get("last_topic"))
            if L.get("last_slide"):
                where += f" (slide {L['last_slide']}" + (f" of {L['last_total']})" if L.get("last_total") else ")")
            line("Last time the class reached:", where)
        line("Reminder:", L.get("remember"))
        para("Notes for the class teacher: ______________________________________________________", size=10, color=RGBColor(0x6B, 0x74, 0x91), before=4, after=4, indent=10)
    para("Thank you for covering the class.", color=BLUE, before=12)
    return save_to(doc, out)


def fill_revision_cover(template: Path, out: Path, ctx: dict) -> Path:
    """The first page of the Trimester revision pack (school logo, Cognia logo, subject, covered material).
    ctx: academic_year, grade_label, subject, teacher, department, trimester, rows[(unit, lesson, pages)]"""
    import copy as _copy
    ctx = _scrub(ctx)
    doc = Document(str(template))
    tri = str(ctx.get("trimester", 1))
    pars = doc.paragraphs
    pars[1].runs[0].text = f"Final Trimester {tri} Revision Pack – Covered Material Report"
    for par, key in ((pars[2], "academic_year"), (pars[3], "grade_label"), (pars[4], "subject"), (pars[5], "teacher")):
        par.runs[1].text = _clean(ctx.get(key))
    hp = doc.sections[0].header.paragraphs
    dept = _clean(ctx.get("department")) or _clean(ctx.get("subject"))
    hp[0].runs[0].text = f"{dept} Department"
    hp[1].runs[0].text = f"\t\tRevision Pack-Trimester {tri}-Grade ({_clean(ctx.get('grade_label'))})"
    table = doc.tables[0]
    rows = list(ctx.get("rows") or [])
    while len(table.rows) - 1 < len(rows):
        table._tbl.append(_copy.deepcopy(table.rows[-1]._tr))
    while len(table.rows) - 1 > max(len(rows), 5):   # the template's spare lines would push the page to a second sheet
        table._tbl.remove(table.rows[-1]._tr)
    for i, row in enumerate(table.rows[1:]):
        vals = rows[i] if i < len(rows) else ("", "", "")
        for cell, v in zip(row.cells, vals):
            par = cell.paragraphs[0]
            if par.runs:
                par.runs[0].text = _clean(v)
                for extra in par.runs[1:]:
                    extra.text = ""
            else:
                par.add_run(_clean(v))
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


def put_cover_first(cover: Path, doc: Path, out: Path) -> Path:
    """One file: the cover page, then a page break, then the body of `doc` (its own header is dropped: the cover's header with both logos is used for all pages)."""
    import copy as _copy
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    base, extra = Document(str(cover)), Document(str(doc))
    body = base.element.body
    sect = body.find(qn("w:sectPr"))
    br = OxmlElement("w:p"); r = OxmlElement("w:r"); b = OxmlElement("w:br"); b.set(qn("w:type"), "page"); r.append(b); br.append(r)
    sect.addprevious(br)
    for el in list(extra.element.body):
        if el.tag == qn("w:sectPr"):
            continue
        new = _copy.deepcopy(el)
        for blip in new.iter(qn("a:blip")):
            rid = blip.get(qn("r:embed"))
            if rid and rid in extra.part.rels:
                import io as _io
                new_rid, _ = base.part.get_or_add_image(_io.BytesIO(extra.part.rels[rid].target_part.blob))
                blip.set(qn("r:embed"), new_rid)
        sect.addprevious(new)
    out.parent.mkdir(parents=True, exist_ok=True)
    base.save(str(out))
    return out


def write_plain_doc(out: Path, title: str, text: str, meta: dict) -> Path:
    """A simple Word file for the extra tools: school logo, title, then the text (bullets, numbers and '|' tables are recognised)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    ctx = _scrub({"t": title, "x": text, "s": meta.get("school"), "u": meta.get("subject"), "n": meta.get("teacher")})
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Pt(54)
    logo = meta.get("logo")
    if logo and Path(logo).is_file():
        doc.add_picture(str(logo), height=Pt(46))
    head = doc.add_paragraph()
    r = head.add_run(ctx["t"]); r.bold = True; r.font.size = Pt(16)
    sub = " · ".join(x for x in (_clean(ctx["s"]), _clean(ctx["u"]), _clean(ctx["n"])) if x)
    if sub:
        doc.add_paragraph(sub)
    arabic = re.compile(r"[\u0600-\u06FF]")

    def rtl(par, line):
        if len(arabic.findall(line)) > len(line) * 0.3:
            par._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            par.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    rows: list = []

    def flush():
        if not rows:
            return
        width = max(len(r) for r in rows)
        tbl = doc.add_table(rows=len(rows), cols=width)
        tbl.style = "Table Grid"
        for i, row in enumerate(rows):
            for j in range(width):
                cell = tbl.cell(i, j)
                cell.text = row[j] if j < len(row) else ""
                if i == 0:
                    for run in cell.paragraphs[0].runs:
                        run.bold = True
        rows.clear()
        doc.add_paragraph()

    for raw in ctx["x"].splitlines():
        line = raw.rstrip()
        if line.count("|") >= 1 and not line.lstrip().startswith("- "):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                rows.append(cells)
            continue
        flush()
        if not line.strip():
            continue
        if line.lstrip().startswith(("- ", "• ")):
            p = doc.add_paragraph(line.lstrip()[2:].strip(), style="List Bullet")
        elif re.match(r"^[A-Z][A-Z0-9 ,&/()'-]{3,}:?$", line.strip()) or (line.strip().endswith(":") and len(line) < 70):
            p = doc.add_paragraph(); rr = p.add_run(line.strip()); rr.bold = True
        else:
            p = doc.add_paragraph(line.strip())
        rtl(p, line)
    flush()
    return save_to(doc, out)
