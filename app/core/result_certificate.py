"""The printable result certificates of a class: one A4 page per student with every subject (pure: gives text, touches no file except the font and logo).

It is a web page on purpose: any computer prints it (Print -> Save as PDF), the Cairo font and the logo are inside the page so Arabic comes out the same
everywhere, and one file carries the whole class. Everything the school can change (its names, marks, labels, colours) is read from school_config.py.

The table has one column per mark part (with its maximum under the name), then term work, final exam, total and grade. While every subject shares a
maximum the header carries it; as soon as one subject has its own, that column prints the maximum next to each mark instead."""
from __future__ import annotations

import base64
import html
import re
from pathlib import Path

from . import results as R
from . import school_config as SC

_ORDINAL_AR = ["الأول", "الثاني", "الثالث", "الرابع", "الخامس"]
_ORDINAL_EN = ["First", "Second", "Third", "Fourth", "Fifth"]
_TXT = {
    "ar": {"dir": "rtl", "title": "شهادة نتيجة", "student": "اسم الطالب", "class": "الصف", "trimester": "الفصل الدراسي", "year": "العام الدراسي", "subject": "المادة",
           "term": "أعمال الترم", "final": "النهائي", "total": "المجموع", "grade": "التقدير", "overall": "المتوسط العام", "of": "من {m}", "none": "لا توجد نتائج",
           "print": "طباعة / حفظ PDF", "teacher": SC.TEACHER_AR, "principal": SC.PRINCIPAL_AR, "official": "رسمية", "no": "رقم الشهادة", "issued": "صدرت إلكترونيًا من نظام المدرسة",
           "note": "المجموع لكل مادة من الحد الأقصى المكتوب بجانبه. التقدير بالنسبة المئوية من مجموع المادة: {scale}.", "and_more": "وأكثر", "below": "أقل من",
           "school": SC.SCHOOL_NAME_AR, "school_other": SC.SCHOOL_NAME_EN, "tri_name": "الفصل الدراسي {o}"},
    "en": {"dir": "ltr", "title": "Result Certificate", "student": "Student name", "class": "Class", "trimester": "Trimester", "year": "School year", "subject": "Subject",
           "term": "Term work", "final": "Final", "total": "Total", "grade": "Grade", "overall": "Overall average", "of": "/{m}", "none": "No results",
           "print": "Print / Save as PDF", "teacher": SC.TEACHER_EN, "principal": SC.PRINCIPAL_EN, "official": "OFFICIAL", "no": "Certificate No.", "issued": "Issued electronically by the school system",
           "note": "Each subject is marked out of the maximum printed beside its total. Grades are percentages of the subject's total: {scale}.", "and_more": "and above", "below": "below",
           "school": SC.SCHOOL_NAME_EN, "school_other": "", "tri_name": "{o} Trimester"},
}


def _mix(hex_color: str, f: float) -> str:
    """The colour mixed with white (f = how much white, 0 to 1): the light washes of the logo colours."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(c + (255 - c) * f) for c in (r, g, b))


def _css(fonts: str, logo: str, compact: bool) -> str:
    n, b, g, lf = (SC.COLORS[k] for k in ("navy", "blue", "green", "leaf"))
    w1, w2, w3, w4 = _mix(b, .92), _mix(b, .83), _mix(b, .62), _mix(b, .35)
    return f"""{fonts}
:root{{--navy:{n};--blue:{b};--green:{g};--leaf:{lf};--wash:{w1};--wash2:{w2};--rule:{w3};--ink:{n};--muted:{_mix(n, .35)};--leafwash:{_mix(lf, .75)}}}
@page{{size:A4;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Cairo',sans-serif;color:var(--ink);background:#e9eef3;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.bar{{position:sticky;top:0;z-index:2;padding:.6rem 1rem;background:#fff;border-bottom:1px solid {w3};text-align:center}}
.bar button{{font:inherit;padding:.45rem 1.6rem;border:0;border-radius:.4rem;background:var(--navy);color:#fff;cursor:pointer}}
.sheet{{position:relative;width:210mm;height:297mm;overflow:hidden;background:#fff;margin:1rem auto;break-after:page;page-break-after:always}}
.f-outer{{position:absolute;inset:6.5mm;border:1pt solid var(--blue)}}
.f-inner{{position:absolute;inset:8.6mm;border:.3pt solid {w4}}}
.content{{position:absolute;inset:13mm 15mm 14mm 15mm;display:flex;flex-direction:column}}
.logo{{width:44mm;height:{'13' if compact else '18'}mm;margin:0 auto;background:url({logo}) center/contain no-repeat}}
.school{{font-weight:700;font-size:{'13' if compact else '15'}pt;text-align:center;margin-top:2.2mm;line-height:1.3}}
.school-2{{font-size:7.5pt;letter-spacing:.4px;color:var(--blue);text-align:center;margin-top:.8mm;font-weight:700}}
.rule{{display:flex;align-items:center;justify-content:center;gap:2.6mm;margin-top:2.2mm}}
.rule i{{display:block;height:.6pt;background:{w3};width:46mm}}.rule b{{display:block;width:2.1mm;height:2.1mm;background:var(--leaf);transform:rotate(45deg)}}
.band{{background:var(--blue);border-top:1.1pt solid var(--leaf);border-bottom:1.1pt solid var(--leaf);margin-top:3.2mm;padding:{'2' if compact else '2.4'}mm 7mm;display:flex;align-items:center;justify-content:space-between;gap:6mm}}
.band .t{{color:#fff;font-weight:700;font-size:{'16' if compact else '18'}pt;line-height:1.15}}.band .s{{color:{_mix(b, .8)};font-size:7.8pt;text-align:end;line-height:1.45}}
.stu{{margin-top:3.2mm}}.stu .lbl{{font-size:7pt;font-weight:700;color:var(--blue)}}.stu .nm{{font-size:{'15.5' if compact else '17.5'}pt;font-weight:700;line-height:1.3;margin-top:.4mm}}
.mstrip{{display:flex;margin-top:2.4mm;border-top:.5pt solid {w3};border-bottom:.5pt solid {w3};padding:1.6mm 0}}
.mstrip>div{{flex:1;text-align:center;border-inline-start:.5pt solid {w3}}}.mstrip>div:first-child{{border-inline-start:0}}
.mstrip .k{{font-size:6.6pt;color:var(--muted)}}.mstrip .v{{font-size:9pt;font-weight:700;margin-top:.3mm;white-space:nowrap}}
table{{width:100%;border-collapse:collapse;margin-top:3.4mm}}
thead th{{background:var(--blue);color:#fff;font-weight:700;font-size:{'7.4' if compact else '8.2'}pt;padding:{'1.7' if compact else '2'}mm 1mm;border-inline-start:.4pt solid {_mix(b, .25)};line-height:1.25;vertical-align:middle}}
thead th:first-child{{border-inline-start:0;text-align:start;padding-inline-start:2mm}}
thead th .m{{display:block;font-size:{'5.8' if compact else '6.2'}pt;font-weight:700;color:{_mix(b, .8)};margin-top:.3mm}}
thead th.tot{{border-inline-start:1pt solid var(--leaf)}}
tbody td{{font-size:{'8.4' if compact else '9.2'}pt;padding:{'1.6' if compact else '2.4'}mm 1mm;border-bottom:.4pt solid {w2};border-inline-start:.4pt solid {w2};text-align:center}}
tbody td:first-child{{border-inline-start:0;text-align:start;font-weight:700;padding-inline-start:2mm}}
tbody tr:nth-child(even){{background:var(--wash)}}
td.num{{font-variant-numeric:tabular-nums}}td.tot{{background:{w1};font-weight:700;border-inline-start:1pt solid {w4}}}tbody tr:nth-child(even) td.tot{{background:{w2}}}
td .of{{display:block;font-size:6.2pt;color:var(--muted);font-weight:400;line-height:1.2;margin-top:.2mm}}
.pill{{display:inline-block;border:.7pt solid var(--blue);border-radius:6mm;padding:.5mm 2.4mm;font-size:7.2pt;font-weight:700;background:#fff;white-space:nowrap;min-width:11mm}}
.pill.hi{{border-color:var(--green);background:var(--leafwash);color:var(--green)}}
tfoot td{{background:{w2};border-top:1pt solid var(--blue);border-bottom:1pt solid var(--blue);padding:2mm 1.6mm;font-size:9pt}}
tfoot td.lbl{{font-weight:700;color:var(--blue);font-size:8pt;text-align:start;padding-inline-start:2mm}}tfoot td.big{{text-align:center;font-weight:700;font-size:12pt;white-space:nowrap}}
.note{{font-size:6.8pt;color:var(--muted);margin-top:3mm;line-height:1.5}}
.foot{{margin-top:auto;display:flex;align-items:flex-end;justify-content:space-between;padding-top:4mm}}
.sig{{width:56mm;text-align:center}}.sig .ln{{border-top:.7pt solid {w4};margin-bottom:1.6mm}}.sig .role{{font-size:8pt;color:var(--muted)}}
.seal{{width:{'23' if compact else '26'}mm;height:{'23' if compact else '26'}mm;border-radius:50%;border:1.1pt solid var(--blue);display:flex;flex-direction:column;align-items:center;justify-content:center;position:relative;flex:0 0 auto}}
.seal:after{{content:'';position:absolute;inset:1.4mm;border-radius:50%;border:.35pt solid {w4}}}
.seal .a{{font-weight:700;font-size:9.6pt;letter-spacing:1.3px;color:var(--navy)}}.seal .b{{font-size:5.2pt;color:var(--green);margin-top:.2mm}}.seal .c{{font-size:5pt;color:var(--green);margin-top:.4mm}}
.micro{{text-align:center;font-size:6.3pt;color:var(--muted);margin-top:2.4mm}}
.none{{margin-top:12mm;text-align:center;color:var(--muted)}}
.ltr{{direction:ltr;unicode-bidi:isolate;display:inline-block}}
@media print{{body{{background:#fff}}.bar{{display:none}}.sheet{{margin:0}}}}"""


def _b64(path: Path) -> str:
    try:
        return base64.b64encode(path.read_bytes()).decode()
    except OSError:
        return ""


def _n(v) -> str:
    if v is None:
        return "—"
    v = float(v)
    return str(int(v)) if v == int(v) else f"{R.round_half_up(v, 2):g}"


def _clean_parts(raw) -> list[dict]:
    """The part breakdown saved with a result comes from the school server: only well-formed entries are used (a teacher's account wrote them)."""
    out = []
    for p in raw if isinstance(raw, list) else []:
        try:
            k = str(p["k"])[:20]
            m = float(p["m"])
            v = None if p.get("v") is None else float(p["v"])
        except (KeyError, TypeError, ValueError):
            continue
        if m > 0:
            ar, en = " ".join(str(p.get("ar", "")).split())[:30], " ".join(str(p.get("en", "")).split())[:30]
            out.append({"k": k, "ar": ar or en, "en": en or ar, "v": v, "m": m})
    return out


def _scale_line(scale, lang: str, tx: dict) -> str:
    """The grade labels as one line of safe HTML (the labels are escaped here; each percentage is isolated so Arabic text cannot turn it around)."""
    bands = R.clean_scale(scale or R.DEFAULT_SCALE)
    pc = lambda v: f'<span class="ltr">{_n(v)}%</span>'
    out = []
    for i, r in enumerate(bands):
        lab = html.escape(r[lang])
        if i == len(bands) - 1 and len(bands) > 1:
            out.append(f'{lab} {tx["below"]} {pc(bands[i - 1]["min"])}')
        else:
            out.append(f'{lab} {pc(r["min"])}' + ("+" if lang == "en" else (f' {tx["and_more"]}' if i == 0 else "")))
    return " · ".join(out)


def tri_title(index: int, name: str, lang: str) -> str:
    """"T1" -> "الفصل الدراسي الأول" / "First Trimester". A name the programmer typed in the calendar is printed as it is."""
    m = re.fullmatch(r"(?:T|Term|Trimester)\s*(\d)", str(name).strip(), re.I)
    n = int(m[1]) - 1 if m else (index if not name else -1)
    tx = _TXT[lang]
    if 0 <= n < len(_ORDINAL_AR):
        return tx["tri_name"].format(o=(_ORDINAL_AR if lang == "ar" else _ORDINAL_EN)[n])
    return str(name)


def build(*, class_label: str, trimester: str, year: str, students: list[dict], subjects: list[str], rows: dict, scale=None, lang: str = "ar", resources: Path | None = None,
          tri_index: int = 0, class_id: str = "") -> str:
    """students: [{"code", "name"}] in print order (the code is never printed); subjects: the subject names in print order (already in the reader's language);
    rows: {(code, subject): {"term", "term_max", "final", "final_max", "parts": [{"k", "ar", "en", "v", "m"}]}}; trimester: the name from the calendar."""
    lang = "en" if lang == "en" else "ar"
    tx = _TXT[lang]
    esc = html.escape
    res = Path(resources) if resources else None
    fonts = ""
    if res:
        for fname, weight in ((SC.CERT_FONT_REGULAR, 400), (SC.CERT_FONT_BOLD, 700)):
            data = _b64(res / fname)
            if data:
                fonts += f"@font-face{{font-family:'Cairo';src:url(data:font/ttf;base64,{data});font-weight:{weight};}}\n"
    logo_data = _b64(res / SC.CERT_LOGO) if res else ""
    logo = f"data:image/png;base64,{logo_data}" if logo_data else "none"
    ranked = [r["min"] for r in R.clean_scale(scale or R.DEFAULT_SCALE)]          # highest first: the first TOP_LABELS are pilled green
    top_from = ranked[min(SC.TOP_LABELS, len(ranked)) - 1] if ranked else 101

    def pill(pct):
        lab = R.label_for(pct, scale, 100)
        return f'<span class="pill{" hi" if pct is not None and pct >= top_from - 1e-9 else ""}">{esc(lab[lang])}</span>' if lab else "—"

    tri_label = tri_title(tri_index, trimester, lang)
    pages, most_parts, most_rows = [], 0, 0
    built = []
    for i, st in enumerate(students, 1):
        mine = [(sub, rows[(st["code"], sub)]) for sub in subjects if (st["code"], sub) in rows]
        cols: list[str] = []                      # the part columns of this student: every part any of their subjects has, in the order first met
        for _s, r in mine:
            for p in _clean_parts(r.get("parts")):
                if p["k"] not in cols:
                    cols.append(p["k"])
        most_parts, most_rows = max(most_parts, len(cols)), max(most_rows, len(mine))
        built.append((i, st, mine, cols))
    compact = most_parts > 8 or most_rows > 12
    for i, st, mine, cols in built:
        body = []
        names, maxes = {}, {}
        info = []
        for sub, r in mine:
            ps = {p["k"]: p for p in _clean_parts(r.get("parts"))}
            for k, p in ps.items():
                names.setdefault(k, p[lang])
                maxes.setdefault(k, set()).add(p["m"])
            tmax, fmax = float(r.get("term_max") or 0), float(r.get("final_max") or 0)
            info.append((sub, r, ps, tmax, fmax))
        same = lambda xs: len(set(xs)) <= 1                                       # does the header carry the maximum (one value for everybody)?
        t_same, f_same, tot_same = same(x[3] for x in info), same(x[4] for x in info), same(x[3] + x[4] for x in info)
        pcts = []
        for sub, r, ps, tmax, fmax in info:
            term, fin = r.get("term"), r.get("final")
            total = R.round_half_up(term + fin) if term is not None and fin is not None else None
            pct = total / (tmax + fmax) * 100 if total is not None and tmax + fmax else None
            if pct is not None:
                pcts.append(pct)
            cells = []
            for k in cols:
                inline = k in ps and not same(maxes[k])
                cells.append(f'<td class="num">{_n(ps[k]["v"]) if k in ps else "—"}' + (f'<span class="of ltr">/ {_n(ps[k]["m"])}</span>' if inline else "") + "</td>")

            def num(v, mx, shared, tot=False):
                of = "" if shared or v is None else f'<span class="of ltr">/ {_n(mx)}</span>'
                return f'<td class="num{" tot" if tot else ""}">{_n(v)}{of}</td>'
            body.append(f'<tr><td>{esc(sub)}</td>{"".join(cells)}{num(term, tmax, t_same, True)}{num(fin, fmax, f_same)}{num(total, tmax + fmax, tot_same, True)}<td>{pill(pct)}</td></tr>')

        def head(label, mx, shared, cls=""):
            m = f'<span class="m">{esc(tx["of"].format(m=_n(mx)))}</span>' if shared and mx else ""
            return f'<th class="{cls}">{esc(label)}{m}</th>'
        if info:
            first = info[0]
            heads = "".join(head(names[k], next(iter(maxes[k])), same(maxes[k])) for k in cols)
            thead = (f'<thead><tr><th>{tx["subject"]}</th>{heads}{head(tx["term"], first[3], t_same, "tot")}{head(tx["final"], first[4], f_same)}'
                     f'{head(tx["total"], first[3] + first[4], tot_same, "tot")}<th>{tx["grade"]}</th></tr></thead>')
            avg = R.round_half_up(sum(pcts) / len(pcts), 1) if pcts else None
            shown = f'<span class="ltr">{_n(avg)} / 100</span>' if avg is not None else "—"
            foot = f'<tfoot><tr><td class="lbl" colspan="{len(cols) + 3}">{tx["overall"]}</td><td class="big">{shown}</td><td>{pill(avg) if avg is not None else "—"}</td></tr></tfoot>'
            table = f'<table>{thead}<tbody>{"".join(body)}</tbody>{foot}</table>'
        else:
            table = f'<p class="none">{tx["none"]}</p>'
        school2 = f'<div class="school-2">{esc(tx["school_other"])}</div>' if tx["school_other"] else ""
        year_start = re.match(r"\d{4}", str(year))
        number = f'{SC.SCHOOL_SHORT}-{year_start[0] if year_start else "0000"}-{re.sub(r"[^A-Za-z0-9]+", "", class_id or class_label).upper() or "X"}-T{tri_index + 1}-{i:03d}'
        pages.append(
            f'<section class="sheet"><div class="f-outer"></div><div class="f-inner"></div><div class="content"><div class="logo"></div>'
            f'<div class="school">{esc(tx["school"])}</div>{school2}'
            f'<div class="rule"><i></i><b></b><i></i></div>'
            f'<div class="band"><div class="t">{tx["title"]}</div><div class="s">{esc(tri_label)}<br><span class="ltr">{esc(year)}</span></div></div>'
            f'<div class="stu"><div class="lbl">{tx["student"]}</div><div class="nm">{esc(st["name"])}</div></div>'
            f'<div class="mstrip"><div><div class="k">{tx["class"]}</div><div class="v">{esc(class_label)}</div></div>'
            f'<div><div class="k">{tx["trimester"]}</div><div class="v">{esc(tri_label)}</div></div>'
            f'<div><div class="k">{tx["year"]}</div><div class="v"><span class="ltr">{esc(year)}</span></div></div></div>'
            f'{table}<div class="note">{tx["note"].format(scale=_scale_line(scale, lang, tx))}</div>'
            f'<div class="foot"><div class="sig"><div class="ln"></div><div class="role">{tx["teacher"]}</div></div>'
            f'<div class="seal"><div class="a">{esc(SC.SCHOOL_SHORT)}</div><div class="b"><span class="ltr">{esc(year)}</span></div><div class="c">{tx["official"]}</div></div>'
            f'<div class="sig"><div class="ln"></div><div class="role">{tx["principal"]}</div></div></div>'
            f'<div class="micro">{tx["no"]}: <span class="ltr">{esc(number)}</span> · {tx["issued"]}</div></div></section>')
    title = f'{tx["title"]} - {class_label} - {tri_label}'
    return (f'<!doctype html><html lang="{lang}" dir="{tx["dir"]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{esc(title)}</title><style>{_css(fonts, logo, compact)}</style></head><body>'
            f'<div class="bar"><button onclick="window.print()">{tx["print"]}</button></div>{"".join(pages)}</body></html>')
