"""«Get my classes and students from the school»: a teacher who works with a school does not type classes or student lists; the app takes them from the school server.
The classes are the ones the administration's class timetable gives him (by his name), the students are the school's lists for those classes."""
import urllib.parse

from ..core.errors import AppError
from ..core.structure_service import build_from_selection
from .class_timetable_service import _ROOM, _order


def _key(name: str) -> str:
    return "".join(str(name).split()).casefold()                                # the same key the school server uses for a teacher's name


def _same(name: str) -> str:
    return " ".join(str(name).split()).casefold()


class SchoolClassesMixin:
    def _linked_classes(self) -> list:
        """The classes the school server links this account to (teacher_classes), as valid class ids. Nothing when the answer cannot be had."""
        cfg = self._cloud_cfg()
        uid = cfg.get("uid")
        if not uid:
            return []
        try:
            if cfg.get("role") == "admin":           # the administration works for the whole school: every class that is not archived
                rows = self._cloud_client().select("classes", "select=id&archived_at=is.null&limit=500")
                return sorted({r["id"] for r in rows if _ROOM.fullmatch(str(r.get("id", "")))}, key=_order)
            rows = self._cloud_client().select("teacher_classes", f"select=class_id&teacher_id=eq.{urllib.parse.quote(str(uid), safe='')}&limit=500")
        except AppError:
            return []
        return sorted({r["class_id"] for r in rows if _ROOM.fullmatch(str(r.get("class_id", "")))}, key=_order)

    def school_classes_pull(self, b: dict | None = None) -> dict:
        """Without apply: what would change, class by class (nothing is written). With apply: takes the timetable and the classes, links the teacher to them, then fills the student lists.
        A class the school has no students for is left as it is here (nothing is wiped)."""
        b = b or {}
        apply = bool(b.get("apply"))
        tt = self.timetable_from_school(False)                                  # signs-in / role checks and the class list come from here
        out = {"name": tt["name"], "matched": tt["matched"], "lessons": tt["lessons"], "classes": [], "applied": False}
        written = {_key(n) for n in tt["matched"]}
        # The administration may have linked the teacher to his classes directly (teacher_classes) without his name being written in a lesson of the class timetable. That link is enough
        # for the student lists (the server gives them for it too): the classes come from the link, and there is no timetable to take.
        linked = self._linked_classes() if (self._cloud_cfg().get("role") == "admin" or _key(tt["name"]) not in written or not tt["lessons"]) else []
        if linked:
            tt = {**tt, "classes": linked}
            out["linked"] = True
        elif _key(tt["name"]) not in written:
            # The school server gives a teacher his students by his account name, written EXACTLY like the class timetable writes it (spaces and capitals aside).
            # A near spelling («Sara Emad Ali» for «Sara Emad», a title, Arabic for English) would find lessons here and then get no students there: say so instead of showing empty classes.
            out["mismatch"] = True
            out["near"] = (tt["matched"] or tt.get("candidates") or [])[:3]
            return out
        if not tt["lessons"] and not linked:
            return out
        c = self._cloud_client()
        rows = c.rpc("school_class_lists", {"p_classes": tt["classes"]}) or []
        theirs: dict[str, list] = {}
        for r in rows:
            theirs.setdefault(r["class_id"], []).append(r)
        store = self._need_store()
        have = {r.id for r in store.load_structure().rooms}
        for cid in tt["classes"]:
            server = theirs.get(cid, [])
            local = [x["name"] for x in store.load_students_full(cid)] if cid in have else []
            ls, ss = {_same(n) for n in local}, {_same(r["display_name"]) for r in server}
            out["classes"].append({"id": cid, "new_class": cid not in have, "server": len(server), "local": len(local),
                                   "add": sum(1 for r in server if _same(r["display_name"]) not in ls),
                                   "remove": sum(1 for n in local if _same(n) not in ss) if server else 0,
                                   "empty": not server})
        if not apply:
            return out
        upto = self.school_changes()["upto"]                                    # looked at BEFORE taking: a change made while this runs stays a notice
        if linked:                                   # no lessons to take: only the classes he is linked to
            sel: dict[str, list[str]] = {}
            for rid in linked:
                gid, letter = rid.rsplit("-", 1)
                sel.setdefault(gid, [])
                if letter.upper() not in sel[gid]:
                    sel[gid].append(letter.upper())
            store.save_structure(build_from_selection(sel, store.load_structure()))
        else:
            self.timetable_from_school(True)         # the classes and the timetable
        self._changes_mark(self._cloud_cfg(), upto)                             # it is the school's own timetable now: the «changed» notice is dealt with and classes may be linked
        try:
            self.cloud_sync_classes()
        except AppError:
            pass                                                                # the lists below do not need the link (they come by name)
        for cid, server in theirs.items():
            if server:
                self._set_students(cid, [r["display_name"] for r in server], [r.get("display_name_en") or "" for r in server])
        out["applied"] = True
        return out
