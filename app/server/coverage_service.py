"""Curriculum progress (how many lessons were really logged), the inspection pack, and the weekly status the administration sees."""
from __future__ import annotations

import csv
import re
import zipfile
from datetime import date, timedelta

from ..core.errors import AppError
from ..core.timetable import sessions_on
from .cloud_service import _CLOUD_LOCK


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s or "").strip("_") or "teacher"


def _same(x) -> str:
    """Two names of the same thing compare equal when they differ only in case or spaces at the ends."""
    return str(x or "").strip().lower()


def summarize_results(rows: list) -> list:
    """One line per subject and trimester: {subject, trimester, students, avg_pct, final_pct}. The percentages are averages of mark / maximum over the students who have that mark
    (None when nobody has it yet), so subjects with different maximums compare fairly."""
    groups: dict = {}
    for r in rows:
        g = groups.setdefault((_same(r.get("subject")), int(r.get("trimester") or 0)), {"subject": str(r.get("subject") or "").strip(), "students": set(), "avg": [], "final": []})
        g["students"].add(r.get("student_code"))
        for key, score, top in (("avg", "avg_score", "avg_max"), ("final", "final_score", "final_max")):
            if r.get(score) is not None and (r.get(top) or 0) > 0:
                g[key].append(100.0 * float(r[score]) / float(r[top]))
    mean = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
    return [{"subject": g["subject"], "trimester": k[1], "students": len(g["students"]), "avg_pct": mean(g["avg"]), "final_pct": mean(g["final"])} for k, g in sorted(groups.items())]

class CoverageMixin:
    def coverage(self, today: str = "") -> dict:
        """For every class: lessons held so far this term (from the timetable) against lessons logged, and the topic planned for this week."""
        store = self._need_store()
        d_now = date.fromisoformat(today) if today else date.today()
        cal = self._calendar_service()
        pos = cal.position(d_now)
        if pos.get("state") != "in_term":
            return {"state": pos.get("state", "no_calendar"), "rows": []}
        tri = pos["trimester"]
        weeks = cal.trimester_weeks(tri)
        start = date.fromisoformat(weeks[0]["start"]) if weeks else d_now
        self._seed_timetable(store)
        tt = self._with_fixed(store.load_timetable())
        structure = store.load_structure()
        held: dict[str, int] = {}
        d = start
        while d <= d_now:
            for s in sessions_on(d, tt, cal, structure):
                if not s.get("extra"):
                    held[s["room_id"]] = held.get(s["room_id"], 0) + 1
            d += timedelta(days=1)
        entries = [e for e in self._log_data()["entries"] if start.isoformat() <= e["date"] <= d_now.isoformat()]
        rows = []
        for room in structure.rooms:
            n_held = held.get(room.id, 0)
            if not n_held:
                continue
            mine = sorted((e for e in entries if e["room_id"] == room.id), key=self._log_key)
            n_logged = len({(e["date"], str(e.get("period", ""))) for e in mine})
            pct = min(100, round(100 * n_logged / n_held))
            topics = self.slide_topics(room.grade_id, tri)["weeks"]
            planned = next((w["topic"] for w in topics if w["week"] == pos["week"]), "")
            last = mine[-1] if mine else None
            rows.append({"room_id": room.id, "held": n_held, "logged": n_logged, "percent": pct,
                         "status": "ok" if pct >= 80 else "warn" if pct >= 50 else "bad",
                         "last_date": last["date"] if last else "", "last_topic": last["topic"] if last else "", "planned_now": planned})
        rows.sort(key=lambda r: r["percent"])
        return {"state": "in_term", "trimester": tri, "week": pos["week"], "rows": rows}

    def inspection_pack(self) -> dict:
        """One folder-in-a-zip with the term's papers, so a visit from a supervisor takes minutes, not days."""
        store = self._need_store()
        s = store.load_settings()
        cov = self.coverage()
        tri = cov.get("trimester", 0) + 1 if cov.get("state") == "in_term" else 0
        root = store.root
        out = root / "Documents" / f"Inspection_Pack_{_safe(s.teacher_name)}.zip"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        rooms = {r.id: r.name for r in store.load_structure().rooms}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            n = 0
            docs = root / "Documents"
            for f in sorted(docs.rglob("*.docx")) if docs.is_dir() else []:
                if tri and not re.search(rf"T{tri}[-_]", f.name):
                    continue
                z.write(f, "Documents/" + f.relative_to(docs).as_posix()); n += 1
            import io
            buf = io.StringIO(); w = csv.writer(buf)
            w.writerow(["Date", "Class", "Period", "Topic", "Slide reached", "Total slides", "Note"])
            for e in sorted(self._log_data()["entries"], key=self._log_key):
                w.writerow([e["date"], rooms.get(e["room_id"], e["room_id"]), e.get("period", ""), e["topic"], e.get("slide") or "", e.get("total") or "", e.get("note", "")])
            z.writestr("Lesson_Log.csv", "﻿" + buf.getvalue())
            buf = io.StringIO(); w = csv.writer(buf); w.writerow(["Class", "Lessons held", "Lessons logged", "Percent", "Last topic"])
            for r in cov.get("rows", []):
                w.writerow([rooms.get(r["room_id"], r["room_id"]), r["held"], r["logged"], r["percent"], r["last_topic"]])
            z.writestr("Curriculum_Progress.csv", "﻿" + buf.getvalue())
            z.writestr("README.txt", f"{s.school_name}\nTeacher: {s.teacher_name}\nSubject: {s.subject}\nMade on {date.today().isoformat()}\n"
                                      f"Word files: {n}. Lesson_Log.csv = every lesson logged. Curriculum_Progress.csv = lessons logged against lessons held.\n")
        tmp.replace(out)
        return self._result(out)

    # ------------------------------------------------------------ what the administration sees (counts only, never the files)
    def push_status(self) -> dict:
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        cov = self.coverage()
        if cov.get("state") != "in_term":
            return {"sent": False, "reason": cov.get("state", "")}
        wk = self.get_weekly(cov["trimester"], cov["week"])
        s = self._need_store().load_settings()
        avg = round(sum(r["percent"] for r in cov["rows"]) / len(cov["rows"])) if cov["rows"] else 0
        row = {"teacher_name": s.teacher_name, "subject": s.subject, "trimester": cov["trimester"], "week": cov["week"],
               "done": wk["done"], "total": wk["total"], "progress_percent": avg,
               "items": [{"name": r["name"], "states": r["states"]} for r in wk["rows"]], "updated_at": date.today().isoformat()}
        if cfg.get("uid"):
            row["teacher_id"] = cfg["uid"]
        self._cloud_client().upsert("teacher_status", [row], "teacher_id,trimester,week")
        return {"sent": True, "done": row["done"], "total": row["total"]}

    def staff_status(self) -> dict:
        """What every teacher has done this week, column by column (the administration's columns), counts only: never the teachers' files."""
        cfg = self._cloud_cfg()
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can see this.", status=403)
        pos = self._calendar_service().position(date.today())
        q = "select=teacher_name,subject,trimester,week,done,total,progress_percent,items,updated_at&order=teacher_name"
        if pos.get("state") == "in_term":
            q += f"&trimester=eq.{pos['trimester']}&week=eq.{pos['week']}"
        c = self._cloud_client()
        return {"week": pos.get("week"), "trimester": pos.get("trimester"), "rows": c.select("teacher_status", q), "columns": self._school_columns(c)}

    def department_status(self) -> dict:
        """For a head of department: the same weekly follow-up the administration sees, only for the teachers of his own department. Read only: the school server
        decides what he may read (the subjects the administration wrote under his department), this only asks and tidies."""
        cfg = self._cloud_cfg()
        if cfg["role"] != "teacher" or not cfg.get("uid"):
            raise AppError("not_department_head", "Only a head of department can see this.", status=403)
        c = self._cloud_client()
        dep = c.head_of()                                          # asked again: the administration may have changed it since the sign-in
        if dep != cfg.get("head_of", ""):
            with _CLOUD_LOCK:
                cfg = self._cloud_cfg(); cfg["head_of"] = dep; self._cloud_save(cfg)
        if not dep:
            raise AppError("not_department_head", "Only a head of department can see this.", status=403)
        pos = self._calendar_service().position(date.today())
        q = "select=teacher_name,subject,trimester,week,done,total,progress_percent,items,updated_at&order=teacher_name"
        if pos.get("state") == "in_term":
            q += f"&trimester=eq.{pos['trimester']}&week=eq.{pos['week']}"
        mine = {_same(r.get("name")) for r in c.select("subjects", "select=name,department&limit=1000") if _same(r.get("department")) == _same(dep)}
        rows = [r for r in c.select("teacher_status", q) if _same(r.get("subject")) in mine]      # his own row too, when his own subject is not of his department, is not shown
        return {"department": dep, "week": pos.get("week"), "trimester": pos.get("trimester"), "rows": rows, "columns": self._school_columns(c),
                "results": self._department_results(c, mine), "files": self._department_files(c, mine)}

    def _department_results(self, c, mine: set) -> list:
        """The term results of the department's subjects, one line per subject and trimester (how many students, the average of the weekly parts and of the final exam, as percentages)."""
        rows = [r for r in c.select("results", "select=subject,trimester,student_code,avg_score,avg_max,final_score,final_max&limit=20000") if _same(r.get("subject")) in mine]
        return summarize_results(rows)

    def _department_files(self, c, mine: set) -> list:
        """What the teachers of the department made for the families (a list only: title, kind, class, whether it is approved), newest first."""
        who = {r["teacher_id"]: r.get("teacher_name") or "" for r in c.select("teacher_classes", "select=teacher_id,teacher_name,subject&limit=2000") if _same(r.get("subject")) in mine and r.get("teacher_id")}
        rows = [r for r in c.select("publications", "select=teacher_id,class_id,kind,title,approved,created_at&order=created_at.desc&limit=300") if r.get("teacher_id") in who]
        return [{"teacher_name": who[r["teacher_id"]], "class_id": r.get("class_id") or "", "kind": r.get("kind") or "", "title": r.get("title") or "",
                 "approved": bool(r.get("approved")), "created_at": str(r.get("created_at") or "")[:10]} for r in rows[:100]]

    # ------------------------------------------------------------ the columns of the week follow-up (the administration's, for every connected teacher)
    def _school_columns(self, c) -> list:
        rows = c.select("followup_columns", "select=key,label_ar,label_en&order=position,key")
        return [{"key": r["key"], "ar": r.get("label_ar") or r.get("label_en") or "", "en": r.get("label_en") or r.get("label_ar") or ""} for r in rows]

    def followup_columns_get(self) -> dict:
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can see this.", status=403)
        return {"columns": self._school_columns(self._cloud_client())}

    def followup_columns_save(self, b: dict) -> dict:
        """The administration sets the columns for the whole school: the list given here becomes THE list (columns left out are removed, the order is the order given)."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        from .weekly_service import DEFAULT_COLUMNS, clean_columns
        cols = clean_columns(DEFAULT_COLUMNS if b.get("reset") else b.get("columns"))
        c = self._cloud_client()
        c.upsert("followup_columns", [{"key": x["key"], "label_ar": x["ar"], "label_en": x["en"], "position": i} for i, x in enumerate(cols)], "key")
        c.delete("followup_columns", "key=not.in.(" + ",".join(x["key"] for x in cols) + ")")
        return {"columns": self._school_columns(c)}
