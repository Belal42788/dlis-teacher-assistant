"""End of the school year, in one safe step.

1. A full backup of the data folder is made first.
2. This year's records (marks, lesson log, behaviour notes, parents' weekly notes, seating) are copied to Archive/<year>/ and cleared.
3. Every class moves up one grade (KG1 -> KG2 -> Grade 1 ... ), keeping its letter; the last grade leaves the school.
   Students who are leaving (transferred out) are taken off before that. The new class lists are then the students who moved up;
   a class that receives nobody is empty and waits for the newcomers (Classes -> Paste or import a list).
4. The students' codes for the parents' portal follow them to their new class, so the families stay linked.
   What the school server needs to change is remembered in yearend.json for the administration's server step."""
import csv
import shutil
from datetime import datetime

from ..core.errors import AppError
from ..core.yearend_plan import fate, next_of, plan_year_end, safe_label, server_refusal, server_summary

YEAR_FILES = ("grades.json", "lesson_log.json", "behavior.json", "parent_week.json", "seating.json")


class YearEndMixin:
    def _yearend_path(self):
        return self._need_store().root / "yearend.json"

    def _year_label(self) -> str:
        cal = self._need_store().load_calendar()
        return safe_label(cal.academic_year or f"{datetime.now():%Y}")

    def yearend_preview(self) -> dict:
        store = self._need_store()
        rooms = store.load_structure().rooms
        ids = {r.id: r for r in rooms}
        out = []
        for r in rooms:
            nxt = next_of(r.grade_id, r.id)
            out.append({"id": r.id, "name": r.name, "students": [x["name"] for x in store.load_students_full(r.id)], "fate": "graduates" if nxt is None else fate(r.grade_id, r.id, set(ids)),
                        "next_name": ids[nxt[1]].name if nxt and nxt[1] in ids else (nxt[1] if nxt else "")})
        have = [f for f in YEAR_FILES if (store.root / f).exists()]
        last = dict(store.read_json(self._yearend_path(), {}) or {})
        srv = last.pop("server", None) or {}
        last["server"] = {"pending": bool(srv) and not srv.get("done"), "done": bool(srv.get("done")), "moved": len(srv.get("moved", [])), "removed": len(srv.get("removed", []))}
        return {"label": self._year_label(), "rooms": out, "files": have, "last": last}

    def yearend_run(self, b: dict) -> dict:
        if not b.get("confirm"):
            raise AppError("yearend_confirm", "Tick the box to confirm.", status=400)
        store = self._need_store()
        label = self._year_label()
        last = store.read_json(self._yearend_path(), {}) or {}
        if last.get("label") == label and not b.get("again"):
            raise AppError("yearend_done", f"The end of {label} was already done on {last.get('at', '')[:10]}.", status=409)
        leaving = {rid: {str(n) for n in names} for rid, names in (b.get("leaving") or {}).items() if isinstance(names, list)}
        rooms = store.load_structure().rooms
        by_id = {r.id: r for r in rooms}

        backup = store.make_backup_zip()                                           # 1. the safety net, before anything changes
        arch = store.root / "Archive" / label
        n = 1
        while arch.exists():
            n += 1; arch = store.root / "Archive" / f"{label}_{n}"
        arch.mkdir(parents=True)
        for f in YEAR_FILES:                                                       # 2. keep this year's records, then clear them
            if (store.root / f).exists():
                shutil.copy2(store.root / f, arch / f)
        lists = {r.id: store.load_students_full(r.id) for r in rooms}
        for rid, studs in lists.items():
            (arch / "rooms" / rid).mkdir(parents=True, exist_ok=True)
            with open(arch / "rooms" / rid / "students.csv", "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh); w.writerow(["Name", "English"]); w.writerows([[s["name"], s.get("english", "")] for s in studs])

        codes_path = self._codes_path()
        mapping = store.read_json(codes_path, {}) or {}
        plan = plan_year_end(rooms, lists, leaving, mapping)
        new_lists, new_map, moved, removed, report = plan.new_lists, plan.new_map, plan.moved, plan.removed, plan.report
        with open(arch / "left_the_school.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh); w.writerow(["Class", "Name", "Why"]); w.writerows(plan.left_rows)

        for f in YEAR_FILES:
            (store.root / f).unlink(missing_ok=True)
        created = []                                                               # class folders THIS step made for classes the app does not have: a restore must take them away again
        for rid, studs in new_lists.items():                                       # 3. the new class lists
            if rid not in by_id:
                path = store.students_path(rid)
                if path.exists():                                                  # a folder left from a class that was removed earlier: keep its names, add the waiting ones
                    old = store.load_students_full(rid); have = {x["name"] for x in old}
                    studs = old + [x for x in studs if x["name"] not in have]
                else:
                    created.append(path.relative_to(store.root).as_posix())
            store.save_students_full(rid, studs)
        if mapping:                                                                # 4. the parents' codes follow the students
            store.write_json(codes_path, new_map)
        empty = [by_id[rid].name for rid, studs in new_lists.items() if rid in by_id and not studs]
        waiting = {rid: len(studs) for rid, studs in new_lists.items() if rid not in by_id and studs}
        store.write_json(self._yearend_path(), {"label": label, "at": datetime.now().isoformat(timespec="seconds"), "archive": str(arch), "backup": str(backup),
                                                "created": created, "server": {"moved": moved, "removed": removed, "done": False}})
        return {**report, "label": label, "archive": str(arch), "backup": str(backup), "empty": empty, "waiting": waiting, "server_changes": len(moved) + len(removed), "server_moved": len(moved), "server_removed": len(removed)}

    def yearend_server_run(self, b: dict) -> dict:
        """Administration only, after the local end of the year: the school server follows, for the WHOLE school, in ONE step that happens completely or not at all (run_year_end on the server).
        A backup of the server tables first. Then the server itself moves every student up one grade (the codes and the families' links stay), archives the ones you marked as leaving and the last grade
        (kept, hidden from families, can be brought back), archives this year's marks and results (restore_school_year brings them back) and clears the week plans and published files (they stay in the backup).
        A student whose next class does not exist on the server stays where he is and is listed. The server refuses to do the same year twice, from any computer."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        if not b.get("confirm"):
            raise AppError("yearend_confirm", "Tick the box to confirm.", status=400)
        store = self._need_store()
        info = store.read_json(self._yearend_path(), {}) or {}
        srv = info.get("server")
        if not srv:
            raise AppError("yearend_first", "Do the end of the year on this computer first.", status=409)
        if srv.get("done") and not b.get("again"):
            raise AppError("yearend_done", "The school server was already updated.", status=409)
        backup = self.cloud_backup()                                                   # 1. the safety net
        c = self._cloud_client()
        label = str(info.get("label") or datetime.now().year)
        try:
            r = dict(c.rpc("run_year_end", {"p_label": label, "p_leaving": sorted(set(srv.get("removed", [])))}) or {})      # 2. everything on the server, in one step
        except AppError as e:
            raise server_refusal(e) from e
        paths_ = [p for p in (r.get("paths") or []) if p]
        failed = 0
        for p in paths_:                                                               # 3. the old files leave the storage (the records are already gone: a failure here only leaves a stray file)
            try:
                ok = c.remove_object("files", p)                                       # says True/False, it never raises (a test double may raise: counted the same)
            except AppError:
                ok = False
            if not ok:
                failed += 1
        srv["done"] = True
        info["server"] = srv; info["server_at"] = datetime.now().isoformat(timespec="seconds")
        store.write_json(self._yearend_path(), info)
        return {"backup": backup["name"], "backup_path": backup["path"], **server_summary(r, len(paths_), failed)}
