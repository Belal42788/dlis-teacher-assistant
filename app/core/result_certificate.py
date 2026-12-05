"""The printable result certificates of a class: one A4 page per student with every subject (pure: gives text, touches no file).

It is a web page on purpose: any computer prints it (Print -> Save as PDF) and Arabic comes out right without a PDF library."""
from __future__ import annotations

import base64
import html
from pathlib import Path

from . import results as R

_TXT = {
    "ar": {"dir": "rtl", "title": "شهادة نتيجة {tri}", "student": "الطالب", "class": "الفصل", "subject": "المادة", "avg": "أعمال الترم (من {a})", "final": "النهائي (من {b})",
           "total": "المجموع (من 100)", "grade": "التقدير", "overall": "المتوسط العام", "print": "طباعة / حفظ PDF", "year": "العام الدراسي", "none": "لا توجد نتائج", "sign": "توقيع الإدارة"},
    "en": {"dir": "ltr", "title": "Result certificate - {tri}", "student": "Student", "class": "Class", "subject": "Subject", "avg": "Term work (out of {a})", "final": "Final (out of {b})",
           "total": "Total (out of 100)", "grade": "Grade", "overall": "Overall average", "print": "Print / Save as PDF", "year": "School year", "none": "No results", "sign": "Administration signature"},
}
_CSS = """
:root { --ink:#1c1f4d; --line:#c7d5e2; --soft:#e6f2f9; --accent:#2a2a72; --muted:#566083; }
* { box-sizing: border-box; } body { margin:0; font-family: "Segoe UI", Tahoma, Arial, sans-serif; color:var(--ink); background:#eef5fa; }
.bar { position:sticky; top:0; padding:.6rem 1rem; background:#fff; border-bottom:1px solid var(--line); text-align:center; }
.bar button { font:inherit; padding:.5rem 1.4rem; border:0; border-radius:.4rem; background:var(--accent); color:#fff; cursor:pointer; }
.page { width:210mm; min-height:297mm; margin:1rem auto; padding:16mm 16mm 12mm; background:#fff; page-break-after:always; display:flex; flex-direction:column; }
.head { display:flex; align-items:center; gap:1rem; border-bottom:3px solid var(--accent); padding-bottom:.8rem; }
.head img { height:22mm; } .head h1 { margin:0; font-size:1.35rem; } .head p { margin:.2rem 0 0; color:var(--muted); }
.who { display:grid; grid-template-columns:1fr 1fr; gap:.4rem 2rem; margin:1.2rem 0; padding:.8rem 1rem; background:var(--soft); border-radius:.4rem; }
.who b { color:var(--accent); }
table { width:100%; border-collapse:collapse; margin-top:.4rem; } th, td { border:1px solid var(--line); padding:.45rem .6rem; text-align:center; }
th { background:var(--accent); color:#fff; font-weight:600; } td:first-child, th:first-child { text-align:start; } tfoot td { background:var(--soft); font-weight:700; }
.num { direction:ltr; unicode-bidi:isolate; } .sign { margin-top:auto; padding-top:20mm; display:flex; justify-content:flex-end; } .sign span { border-top:1px solid var(--ink); padding:.3rem 2.5rem 0; }
@page { size:A4; margin:0; } @media print { body { background:#fff; } .bar { display:none; } .page { margin:0; box-shadow:none; } }
"""


def _n(v) -> str:
    return "—" if v is None else (str(int(v)) if float(v) == int(v) else f"{v:g}")


def _logo(path) -> str:
    try:
        return "data:image/png;base64," + base64.b64encode(Path(path).read_bytes()).decode() if path else ""
    except OSError:
        return ""


def build(*, school: str, class_label: str, trimester: str, year: str, students: list[dict], subjects: list[str], rows: dict, scale=None, lang: str = "ar", logo=None) -> str:
    """students: [{"code", "name"}] in print order; subjects: the subject names in print order (already in the reader's language);
    rows: {(code, subject): {"avg": out of 85 or None, "final": out of 15 or None}}."""
    tx = _TXT["ar" if lang == "ar" else "en"]
    esc = html.escape
    logo_src = _logo(logo)
    pages = []
    for st in students:
        body, totals = [], []
        for sub in subjects:
            r = rows.get((st["code"], sub))
            if not r:
                continue
            avg, fin = r.get("avg"), r.get("final")
            total = R.round_half_up(avg + fin) if avg is not None and fin is not None else None
            lab = R.label_for(total, scale)
            if total is not None:
                totals.append(total)
            body.append(f'<tr><td>{esc(sub)}</td><td class="num">{_n(avg)}</td><td class="num">{_n(fin)}</td><td class="num">{_n(total)}</td><td>{esc(lab[lang if lang in ("ar", "en") else "ar"]) if lab else "—"}</td></tr>')
        foot = ""
        if totals:
            mean = R.round_half_up(sum(totals) / len(totals))
            lab = R.label_for(mean, scale)
            foot = f'<tfoot><tr><td colspan="3">{tx["overall"]}</td><td class="num">{_n(mean)}</td><td>{esc(lab[lang if lang in ("ar", "en") else "ar"]) if lab else "—"}</td></tr></tfoot>'
        table = (f'<table><thead><tr><th>{tx["subject"]}</th><th>{tx["avg"].format(a=R.AVG_OUT_OF)}</th><th>{tx["final"].format(b=R.FINAL_OUT_OF)}</th><th>{tx["total"]}</th><th>{tx["grade"]}</th></tr></thead>'
                 f'<tbody>{"".join(body)}</tbody>{foot}</table>') if body else f"<p>{tx['none']}</p>"
        pages.append(
            f'<section class="page"><div class="head">{f"<img src={chr(34)}{logo_src}{chr(34)} alt={chr(34)}{chr(34)}>" if logo_src else ""}'
            f'<div><h1>{esc(tx["title"].format(tri=trimester))}</h1><p>{esc(school)}</p></div></div>'
            f'<div class="who"><div><b>{tx["student"]}:</b> {esc(st["name"])}</div><div><b>{tx["class"]}:</b> {esc(class_label)}</div>'
            f'<div><b>{tx["year"]}:</b> <span class="num">{esc(year)}</span></div></div>{table}'
            f'<div class="sign"><span>{tx["sign"]}</span></div></section>')
    return (f'<!doctype html><html lang="{lang}" dir="{tx["dir"]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{esc(tx["title"].format(tri=trimester))} - {esc(class_label)}</title><style>{_CSS}</style></head><body>'
            f'<div class="bar"><button onclick="window.print()">{tx["print"]}</button></div>{"".join(pages)}</body></html>')
