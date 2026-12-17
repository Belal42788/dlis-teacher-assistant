"""«Get my classes and students from the school»: a teacher who works with a school does not type classes or student lists; the app takes them from the school server.
The classes are the ones the administration's class timetable gives him (by his name), the students are the school's lists for those classes."""
from ..core.errors import AppError


def _key(name: str) -> str:
    return "".join(str(name).split()).casefold()                                # the same key the school server uses for a teacher's name


def _same(name: str) -> str:
    return " ".join(str(name).split()).casefold()


class SchoolClassesMixin:
    def school_classes_pull(self, b: dict | None = None) -> dict:
        """Without apply: what would change, class by class (nothing is written). With apply: takes the timetable and the classes, links the teacher to them, then fills the student lists.
        A class the school has no students for is left as it is here (nothing is wiped)."""
        b = b or {}
        apply = bool(b.get("apply"))
        tt = self.timetable_from_school(False)                                  # signs-in / role checks and the class list come from here
        out = {"name": tt["name"], "matched": tt["matched"], "lessons": tt["lessons"], "classes": [], "applied": False}
        written = {_key(n) for n in tt["matched"]}
        if _key(tt["name"]) not in written:
            # The school server gives a teacher his students by his account name, written EXACTLY like the class timetable writes it (spaces and capitals aside).
            # A near spelling («Sara Emad Ali» for «Sara Emad», a title, Arabic for English) would find lessons here and then get no students there: say so instead of showing empty classes.
            out["mismatch"] = True
            out["near"] = (tt["matched"] or tt.get("candidates") or [])[:3]
            return out
        if not tt["lessons"]:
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
        self.timetable_from_school(True)             # the classes and the timetable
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
