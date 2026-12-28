"""Final results, the administration's side: who has sent what, publishing a class to the families, the grade labels, and the printable certificates."""
from __future__ import annotations

import re
import urllib.parse

from ..core import presets
from ..core import result_certificate as RC
from ..core import results as R
from ..core.errors import AppError
from ..core.ordering import class_key
from ..core.paths import resources_dir
from .class_timetable_service import class_label
from .cloud_service import _cloud_log


def _admin(self) -> None:
    if self._cloud_cfg()["role"] != "admin":
        raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)


def _results_of(c, codes, tri: int, cols: str) -> list:
    """The results of THESE students for one trimester. Asked of the server by student code (a class is about 50 codes), never "all results of the school":
    the server answers at most 1000 rows per request, so a school-wide read silently lost whole classes."""
    out: list = []
    codes = sorted(codes)
    for i in range(0, len(codes), 150):
        part = ",".join(urllib.parse.quote(x, safe="") for x in codes[i:i + 150])
        out += c.select("results", f"select={cols}&trimester=eq.{tri}&student_code=in.({part})&limit=5000")
    return out


class ResultsAdminMixin:
    def results_admin_classes(self) -> dict:
        """The classes on the school server that have students."""
        _admin(self)
        rows = self._cloud_client().select("students", "select=class_id&limit=20000")
        ids = sorted({r["class_id"] for r in rows if r.get("class_id")}, key=class_key)
        return {"classes": ids}

    def _release_row(self, c, class_id: str, tri: int) -> list:
        """The release row of a class and trimester, with the scale it was published under (a server that has not got that column yet answers without it)."""
        q = urllib.parse.quote
        where = f"class_id=eq.{q(class_id, safe='')}&trimester=eq.{tri}"
        try:
            return c.select("results_release", f"select=released_at,scale&{where}")
        except AppError as e:
            if e.details.get("http") != 400:
                raise
            return c.select("results_release", f"select=released_at&{where}")

    def _release_scale(self, c, class_id: str, tri: int) -> list:
        """The grade labels a published class keeps (what the families were told); the school's scale of today for a class that is not published, or one published before this was kept."""
        rel = self._release_row(c, class_id, tri)
        if rel and rel[0].get("scale"):
            return R.clean_scale(rel[0]["scale"])
        return self._grade_scale()

    def results_admin_overview(self, class_id: str, tri: int) -> dict:
        _admin(self)
        c = self._cloud_client()
        q = urllib.parse.quote
        tri = int(tri)
        students = c.select("students", f"select=code&class_id=eq.{q(class_id, safe='')}&limit=2000")
        codes = {s["code"] for s in students}
        res = _results_of(c, codes, tri, "student_code,subject,avg_score,final_score")
        subjects: dict[str, dict] = {}
        for r in res:
            if r["student_code"] not in codes:
                continue
            s = subjects.setdefault(r["subject"], {"subject": r["subject"], "students": 0, "complete": 0})
            s["students"] += 1
            s["complete"] += 1 if r.get("avg_score") is not None and r.get("final_score") is not None else 0
        rel = self._release_row(c, class_id, tri)
        want: dict[str, str] = {}                  # the subjects this class has in its timetable: each must have sent before the families see anything
        for r in c.select("class_timetable", f"select=subject&class_id=eq.{q(class_id, safe='')}&limit=500"):
            name = " ".join(str(r.get("subject", "")).split())
            if name:
                want.setdefault(R.subject_key(name), name)
        have = {R.subject_key(s) for s in subjects}
        listed = sorted(subjects.values(), key=lambda s: s["subject"])
        now_scale = self._grade_scale()
        kept = R.clean_scale(rel[0]["scale"]) if rel and rel[0].get("scale") else None          # what the families of a published class keep seeing
        return {"class_id": class_id, "trimester": tri, "students": len(codes), "subjects": listed,
                "expected": sorted(want.values()), "missing": sorted(v for k, v in want.items() if k not in have),
                "short": [{"subject": s["subject"], "students": s["students"], "complete": s["complete"], "of": len(codes)} for s in listed if s["complete"] < len(codes)],
                "released": bool(rel), "released_at": (rel[0]["released_at"] if rel else ""), "scale": now_scale, "published_scale": kept, "scale_differs": bool(kept) and kept != now_scale}

    def results_release(self, b: dict) -> dict:
        """Publishes a class's results for a trimester to the families, or takes them back."""
        _admin(self)
        class_id, tri = str(b.get("class_id", "")), int(b.get("trimester", 0))
        if not re.fullmatch(r"[\w.\- ]{1,60}", class_id):
            raise AppError("bad_value", "Choose a class.", status=400)
        c = self._cloud_client()
        if b.get("release"):
            ov = self.results_admin_overview(class_id, tri)
            if not ov["subjects"]:
                raise AppError("results_none", "No teacher has sent results for this class yet.", status=409)
            if (ov["missing"] or ov["short"]) and not b.get("confirm_incomplete"):
                raise AppError("results_incomplete", "Some subjects or students are not complete yet. Check, then publish again to confirm.", status=409, missing=ov["missing"], short=ov["short"])
            row = {"class_id": class_id, "trimester": tri}
            if not ov["released"]:
                row["scale"] = self._grade_scale()      # the labels the families are told now stay with these results, whatever the school changes later
            try:
                c.upsert("results_release", [row], "class_id,trimester")
            except AppError as e:
                if "scale" not in row or e.details.get("http") != 400:
                    raise
                c.upsert("results_release", [{"class_id": class_id, "trimester": tri}], "class_id,trimester")       # a server that has not got the column yet
        else:
            c.delete("results_release", f"class_id=eq.{urllib.parse.quote(class_id, safe='')}&trimester=eq.{tri}")
        _cloud_log("results-released" if b.get("release") else "results-taken-back", f"{class_id} T{tri}")
        return self.results_admin_overview(class_id, tri)

    def results_scale_put(self, b: dict) -> dict:
        _admin(self)
        scale = R.validate_scale(b.get("scale"))
        self._cloud_client().upsert("school_settings", [{"key": "grade_scale", "value": scale}], "key")
        return {"scale": self._grade_scale()}

    def results_certificates(self, b: dict) -> dict:
        """Writes one printable page per student (all subjects) into the Exports folder; the screen then opens it."""
        _admin(self)
        class_id, tri = str(b.get("class_id", "")), int(b.get("trimester", 0))
        lang = "en" if b.get("lang") == "en" else "ar"
        c = self._cloud_client()
        q = urllib.parse.quote
        students = c.select("students", f"select=code,display_name,display_name_en&class_id=eq.{q(class_id, safe='')}&limit=2000")
        if not students:
            raise AppError("no_server_students", "This class is not on the school server.", status=409)
        try:
            res = _results_of(c, {s["code"] for s in students}, tri, "student_code,subject,avg_score,final_score,avg_max,final_max,parts")
        except AppError as e:
            if e.details.get("http") != 400:
                raise
            raise AppError("server_not_updated", "The school server is not updated for the new marks yet. Run server_setup/schema.sql in Supabase.", status=409) from e
        codes = {s["code"] for s in students}
        if not any(r["student_code"] in codes for r in res):
            raise AppError("results_none", "No teacher has sent results for this class yet.", status=409)
        names = {en: ar for en, ar in presets.COMMON_SUBJECTS}
        shown = lambda s: (names.get(s, s) if lang == "ar" else s)
        rows = {(r["student_code"], shown(r["subject"])): {"term": r.get("avg_score"), "term_max": r.get("avg_max") or 85, "final": r.get("final_score"),
                                                           "final_max": r.get("final_max") or 15, "parts": r.get("parts") or []} for r in res if r["student_code"] in codes}
        subjects = sorted({s for _c, s in rows})
        people = sorted(({"code": s["code"], "name": (s.get("display_name_en") if lang == "en" and s.get("display_name_en") else s.get("display_name")) or s["code"]} for s in students), key=lambda x: x["name"])
        cal = self._need_store().load_calendar()
        if not re.match(r"\d{4}", str(cal.academic_year or "")):
            raise AppError("year_not_set", "The academic year is not set in the calendar yet. Set it first: it is part of every certificate number.", status=409)
        tri_name = cal.trimesters[tri].name if 0 <= tri < len(cal.trimesters) else f"T{tri + 1}"
        html_text = RC.build(class_label=class_label(class_id, lang), trimester=str(tri_name), tri_index=tri, year=cal.academic_year, students=people, subjects=subjects,
                             rows=rows, scale=self._release_scale(c, class_id, tri), lang=lang, resources=resources_dir(), class_id=class_id)
        out = self._need_store().exports_dir()
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"Certificates_{re.sub(r'[^A-Za-z0-9_-]+', '_', class_id)}_T{tri + 1}_{lang}.html"
        path.write_text(html_text, encoding="utf-8")
        return {"path": str(path), "students": len(people), "subjects": len(subjects)}
