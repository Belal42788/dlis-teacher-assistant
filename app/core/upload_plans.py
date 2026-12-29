"""What goes to the school server when a teacher sends the weekly marks: which student on the server each one is, which rows are added, which students must have their rows removed.
Pure decisions on plain data; grades_service.grades_upload only talks to the server."""
from __future__ import annotations

from dataclasses import dataclass, field

from .people import pick_person


@dataclass
class WeekUpload:
    rows: list[dict] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)                # codes whose rows for the week must disappear
    missing: list[str] = field(default_factory=list)             # names the server does not know
    ambiguous: list[str] = field(default_factory=list)           # names two server students fit: nothing is sent for them
    kept: dict[tuple, list[str]] = field(default_factory=dict)   # the items sent -> the codes that got exactly those (anything else of theirs is deleted)
    name_of: dict[str, str] = field(default_factory=dict)


def plan_week_upload(sheet: dict, theirs: list[dict], english: list[str], subject: str, tri: int, week: int) -> WeekUpload:
    """`sheet`: grades_get's answer (students with marks, parts, lms_max); `theirs`: the server's students ({"code", "display_name"})."""
    out = WeekUpload()
    server_names = [(x["code"], x["display_name"]) for x in theirs]
    for i, s in enumerate(sheet["students"]):
        code, many = pick_person(server_names, s["name"], english[i] if i < len(english) else "")
        if many:
            out.ambiguous.append(s["name"]); continue             # two students on the server fit: nothing is sent for this one
        if not code:
            out.missing.append(s["name"]); continue
        if not s["marks"]:
            out.gone.append(code); continue                       # nothing marked: nothing shows for the week (an absent student with marks is sent like the others)
        mine = []
        for p in sheet["parts"]:
            if p["key"] in s["marks"]:
                mine.append({"student_code": code, "trimester": tri, "week": week, "subject": subject, "item": p["label"], "score": s["marks"][p["key"]], "max_score": p["max"]})
        if "lms" in s["marks"]:
            mine.append({"student_code": code, "trimester": tri, "week": week, "subject": subject, "item": "Total", "score": s["marks"]["lms"], "max_score": sheet["lms_max"] or None})
        if not mine:                                              # the only marks left belong to a part that was deleted: nothing to show, and an empty "item not in ()" filter would be refused by the server
            out.gone.append(code); continue
        out.rows += mine
        out.name_of[code] = s["name"]
        out.kept.setdefault(tuple(sorted(r["item"] for r in mine)), []).append(code)
    return out


@dataclass
class ResultsUpload:
    rows: list[dict] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    no_average: list[str] = field(default_factory=list)
    names_by_code: dict[str, str] = field(default_factory=dict)


def plan_results_upload(students: list[dict], theirs: list[dict], english: list[str], subject: str, tri: int, term_of, parts: list[dict], breakdown) -> ResultsUpload:
    """`students`: results_get's students (name, term, final, term_max, final_max); `breakdown(parts, student)`: the part columns the certificate prints."""
    out = ResultsUpload()
    server_names = [(x["code"], x["display_name"]) for x in theirs]
    for i, s in enumerate(students):
        code, many = pick_person(server_names, s["name"], english[i] if i < len(english) else "")
        if many:
            out.ambiguous.append(s["name"]); continue
        if not code:
            out.missing.append(s["name"]); continue
        if s["term"] is None and s["final"] is None:
            out.gone.append(code); continue
        if s["term"] is None:
            out.no_average.append(s["name"])             # a final mark but no weekly marks at all: the total can never be worked out, say so
        out.names_by_code[code] = s["name"]
        out.rows.append({"student_code": code, "trimester": tri, "subject": subject, "avg_score": s["term"], "final_score": s["final"],
                         "avg_max": s["term_max"] or term_of or 1, "final_max": s["final_max"], "parts": breakdown(parts, s)})
    return out
