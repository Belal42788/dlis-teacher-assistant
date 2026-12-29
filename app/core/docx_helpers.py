"""Small Word helpers every document filler shares: write text into a template's cells and paragraphs, keep its fonts, clean text, save."""
from __future__ import annotations

import copy
import re
from pathlib import Path

from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph

from .errors import AppError


def _first_run(par: Paragraph):
    return par.runs[0] if par.runs else par.add_run("")


def set_par(par: Paragraph, text: str) -> None:
    """Replace a paragraph's text but keep the formatting of its first run."""
    runs = par.runs
    if not runs:
        par.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)


def add_after_label(par: Paragraph, value: str) -> None:
    """'Subject/Course: ' -> 'Subject/Course: ICT' (the value is not bold)."""
    base = par.runs[-1] if par.runs else None
    run = par.add_run(value)
    if base is not None:
        run.font.name = base.font.name
        run.font.size = base.font.size
    run.bold = False


def fill_cell(cell, text: str, keep_labels: int = 0) -> None:
    """Write (possibly multi-line) text into a cell, using its last paragraph so labels above stay untouched."""
    text = (text or "").rstrip()
    if not text:
        return
    pars = cell.paragraphs
    target = pars[-1] if len(pars) > keep_labels else pars[0]
    lines = text.split("\n")
    set_par(target, lines[0])
    for r in target.runs:
        r.bold = False
    prev = target
    for line in lines[1:]:
        new = copy.deepcopy(target._p)
        prev._p.addnext(new)
        prev = Paragraph(new, target._parent)
        set_par(prev, line)


def _cell(table, r: int, c: int):
    return table.rows[r].cells[c]


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


def _scrub(obj):
    """Text pasted from the web or written by an AI may hold characters Word files cannot store. Remove them, and
    make every value a string (or a list of strings) so a strange value can never crash the file."""
    if isinstance(obj, str):
        return _BAD_XML.sub("", obj)
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_scrub(v) for v in obj]
    return obj


def _clean(text) -> str:
    if isinstance(text, (list, tuple)):
        text = "\n".join(str(x) for x in text)
    return _BAD_XML.sub("", str(text if text is not None else "")).strip()


def add_block(cell, text: str) -> None:
    """Add text as new paragraphs UNDER the label paragraph of a cell (e.g. under 'Sunday'), not bold."""
    text = (text or "").strip()
    if not text:
        return
    label = cell.paragraphs[0]
    base = next((r for r in label.runs if r.text.strip()), None)
    prev = label
    for line in text.split("\n"):
        new_p = copy.deepcopy(label._p)
        for r in list(new_p.findall(qn("w:r"))):
            new_p.remove(r)
        ppr = new_p.find(qn("w:pPr"))
        if ppr is not None and ppr.find(qn("w:ind")) is not None:  # the label's side indent would squeeze the text
            ppr.remove(ppr.find(qn("w:ind")))
        prev._p.addnext(new_p)
        par = Paragraph(new_p, label._parent)
        run = par.add_run(line)
        if base is not None:
            run.font.name, run.font.size = base.font.name, base.font.size
        run.bold = False
        prev = par


def _template_font(cell, name: str = "Segoe UI", size: float = 8.5) -> None:
    """The template's empty cells have no font of their own (they would print in 11pt Calibri); use the labels' font."""
    for par in cell.paragraphs:
        for r in par.runs:
            if r.font.name is None:
                r.font.name = name
                rpr = r._r.get_or_add_rPr()
                fonts = rpr.find(qn("w:rFonts"))
                for attr in ("w:eastAsia", "w:cs"):
                    fonts.set(qn(attr), name)
            if r.font.size is None:
                r.font.size = Pt(size)


def _shade(cell, hex_fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hex_fill)
    tcPr.append(sh)


def _borders(table) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    pr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{side}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4"); e.set(qn("w:space"), "0"); e.set(qn("w:color"), "A9C9DA")
        b.append(e)
    pr.append(b)


def styled_par(doc, text: str = "", *, font=None, bold: bool = False, size: float = 11, color=None, indent: float = 0, after: float = 2, before: float = 0):
    """A new paragraph at the end of the document with one run: the template's font, a size, bold or not, a colour, an indent and the space around it."""
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    if font:
        run.font.name = font
    if color is not None:
        run.font.color.rgb = color
    p.paragraph_format.left_indent = Pt(indent)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.space_before = Pt(before)
    return p


def _save(doc, out: Path) -> None:
    try:
        doc.save(str(out))
    except PermissionError:  # the same file is still open in Word
        raise AppError("file_in_use", f"Close this file in Word first: {out.name}", status=409) from None


def save_to(doc, out: Path) -> Path:
    """Make the folder, save the file (a clear message if Word still has it open) and hand the path back."""
    out.parent.mkdir(parents=True, exist_ok=True)
    _save(doc, out)
    return out
