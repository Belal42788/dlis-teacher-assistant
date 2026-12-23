"""End of the school year, in one safe step.

1. A full backup of the data folder is made first.
2. This year's records (marks, lesson log, behaviour notes, parents' weekly notes, seating) are copied to Archive/<year>/ and cleared.
3. Every class moves up one grade (KG1 -> KG2 -> Grade 1 ... ), keeping its letter; the last grade leaves the school.
   Students who are leaving (transferred out) are taken off before that. The new class lists are then the students who moved up;
   a class that receives nobody is empty and waits for the newcomers (Classes -> Paste or import a list).
4. The students' codes for the parents' portal follow them to their new class, so the families stay linked.
   What the school server needs to change is remembered in yearend.json for the administration's server step."""
import csv
import re
import shutil
from datetime import datetime

from ..core.errors import AppError
from ..core.presets import GRADE_PRESET_BY_ID, GRADE_PRESETS

YEAR_FILES = ("grades.json", "lesson_log.json", "behavior.json", "parent_week.json", "seating.json")
_ORDER = [g["id"] for g in sorted(GRADE_PRESETS, key=lambda g: g.get("order", 0))]


def _safe_label(s: str) -> str:
    return re.sub(r"[^\w.-]+", "_", s or "").strip("_") or "year"


class YearEndMixin:
    def _yearend_path(self):
        return self._need_store().root / "yearend.json"

    def _next_of(self, room) -> tuple[str, str] | None:
        """(grade id, room id) of the class this one becomes next year, or None when it is the last grade."""
        if room.grade_id not in _ORDER:
            return None
        i = _ORDER.index(room.grade_id)
        if i + 1 >= len(_ORDER):
            return None
        letter = room.id.rsplit("-", 1)[-1]
        return _ORDER[i + 1], f"{_ORDER[i + 1]}-{letter}"

    def _year_label(self) -> str:
        cal = self._need_store().load_calendar()
        return _safe_label(cal.academic_year or f"{datetime.now():%Y}")

    def yearend_preview(self) -> dict:
        store = self._need_store()
        rooms = store.load_structure().rooms
        ids = {r.id: r for r in rooms}
        out = []
        for r in rooms:
            nxt = self._next_of(r)
            fate = "graduates" if nxt is None else "moves" if nxt[1] in ids else "elsewhere"
            out.append({"id": r.id, "name": r.name, "students": [x["name"] for x in store.load_students_full(r.id)], "fate": fate,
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
        new_lists: dict[str, list] = {r.id: [] for r in rooms}
        new_map = {k: v for k, v in mapping.items()}
        moved, removed, report = [], [], {"moved": 0, "left": 0, "graduated": 0, "elsewhere": 0}
        left_rows = []
        for r in rooms:
            nxt = self._next_of(r)
            for s in lists[r.id]:
                key = f"{r.id}|{s['name']}"
                if s["name"] in leaving.get(r.id, set()):
                    why = "left"
                elif nxt is None:
                    why = "graduated"
                else:
                    why = "moves" if nxt[1] in by_id else "elsewhere"
                if why in ("left", "graduated"):
                    report[why] += 1; left_rows.append([r.name, s["name"], why])
                    if key in new_map:
                        removed.append(new_map.pop(key)["student"])
                    continue
                if why == "moves":
                    new_lists[nxt[1]].append(s); report["moved"] += 1
                else:
                    report["elsewhere"] += 1                                       # a class this app does not have yet: the name waits in that class's folder and appears the day the class is added
                    new_lists.setdefault(nxt[1], []).append(s)
                if key in new_map:                                                 # the code stays, the class changes
                    entry = new_map.pop(key)
                    new_map[f"{nxt[1]}|{s['name']}"] = entry
                    moved.append({"code": entry["student"], "class_id": nxt[1], "grade_id": nxt[0]})
        with open(arch / "left_the_school.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh); w.writerow(["Class", "Name", "Why"]); w.writerows(left_rows)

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

    @staticmethod
    def _stayed_class_name(class_id: str) -> dict:
        """g4-b -> {"id": "g4-b", "name": "Grade 4 B", "name_ar": "الصف الرابع B"} (an id the presets do not know is shown as it is)."""
        grade, _, letter = str(class_id).rpartition("-")
        g = GRADE_PRESET_BY_ID.get(grade)
        if not g:
            return {"id": class_id, "name": class_id, "name_ar": class_id}
        L = letter.upper()
        return {"id": class_id, "name": f"{g['name']} {L}".strip(), "name_ar": f"{g['name_ar']} {L}".strip()}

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
            d = e.details or {}
            if d.get("http") == 404 and "run_year_end" in f"{d.get('server_code', '')} {e.message}":
                raise AppError("server_not_updated", "The school server has not been updated for the end of the year yet. Run schema.sql, then try again.", status=409) from e
            if "already done on the server" in e.message:
                raise AppError("yearend_done", "The school server already did the end of this year.", status=409) from e
            # Any other refusal: the server does the whole step in one transaction, so it rolled back completely and nothing there changed. Say so, and say what state the two sides are in.
            raise AppError("yearend_server_failed", "The school server stopped the end of the year and undid everything: its data is exactly as it was. This computer is already in the new year; the server is still in the old one. After the problem is fixed, press the button again: running it again is safe.",
                           status=502, server_message=str(e.message)[:300]) from e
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
        marks = dict(r.get("marks") or {})
        return {"backup": backup["name"], "backup_path": backup["path"], "moved": int(r.get("moved") or 0), "graduated": int(r.get("graduated") or 0),
                "removed": int(r.get("left_school") or 0) + int(r.get("graduated") or 0), "stayed": int(r.get("stayed") or 0), "stayed_classes": [self._stayed_class_name(x) for x in (r.get("stayed_classes") or [])],
                "publications": int(r.get("publications") or 0), "files": len(paths_) - failed, "files_failed": failed, "marks_archived": sum(int(v or 0) for v in marks.values())}
