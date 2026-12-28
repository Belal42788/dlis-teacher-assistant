"""What a teacher connected to a school takes from it: the school calendar, the list of changes the administration made (with the notice), and the classes and students."""
from __future__ import annotations

from ..core.errors import AppError


class SchoolSyncMixin:
    _CHANGE_KINDS = ("timetable", "calendar", "students", "year_end", "grades", "school", "cover")

    def calendar_publish(self) -> dict:
        """Administration (or IT) only: the school's official calendar goes to the school server as the CURRENT school year, so the parents' site and every device read the same one."""
        cfg = self._cloud_cfg()
        if cfg["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can do this.", status=403)
        from ..core.portal_calendar import build
        cal = build(local=self.get_calendar())          # what the administration has set here (terms and holidays), not only the file that ships with the app
        label = str(cal.get("year") or "")
        try:
            r = self._cloud_client().rpc("publish_school_year", {"p_label": label, "p_calendar": cal}) or {}
        except AppError as e:
            d = e.details or {}
            if d.get("http") == 404 and "publish_school_year" in f"{d.get('server_code', '')} {e.message}":
                raise AppError("server_not_updated", "The school server has not been updated for school years yet. Run schema.sql, then try again.", status=409) from e
            raise
        return {"label": label, "terms": int(r.get("terms") or 0), "holidays": int(r.get("holidays") or 0), "events": int(r.get("events") or 0)}

    def calendar_from_school(self) -> dict:
        """Take the school's published terms and holidays (the administration's) as this computer's calendar. The person's own notes on days stay."""
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"]):
            raise AppError("cloud_not_set", "This computer is not connected to a school.", status=409)
        rows = self._cloud_client().select("school_years", "select=label,calendar&is_current=eq.true&limit=1")
        cal = (rows[0].get("calendar") if rows else None) or {}
        app = cal.get("app") if isinstance(cal, dict) else None
        if not isinstance(app, dict) or not app.get("academic_year") or not app.get("trimesters"):
            raise AppError("calendar_not_published", "The administration has not published the calendar yet.", status=409)
        from ..core.models import Calendar
        from .service import _validate
        store = self._need_store()
        old = store.load_calendar()
        new = self._without_weekend_holidays(_validate(Calendar, {"academic_year": app["academic_year"], "trimesters": app["trimesters"],
                                                                  "holidays": app.get("holidays") or [], "events": [e.model_dump() for e in old.events]}))
        store.save_calendar(new)
        return {"label": new.academic_year, "terms": len(new.trimesters), "holidays": len(new.holidays)}

    def _changes_path(self):
        return self._need_store().root / "school_changes_seen.json"

    def _changes_seen(self, cfg: dict):
        """The last change number this teacher has dealt with, or None when this computer never looked (then the first look only sets the starting point, no notice)."""
        d = self._need_store().read_json(self._changes_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        mine = d.get(f"{cfg['url']}|{cfg['uid']}")
        return int(mine) if isinstance(mine, int) and not isinstance(mine, bool) else None

    def _changes_mark(self, cfg: dict, upto: int) -> None:
        store = self._need_store()
        d = store.read_json(self._changes_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        k = f"{cfg['url']}|{cfg['uid']}"
        d[k] = max(int(upto), int(d.get(k) or 0))
        store.write_json(self._changes_path(), d)
        self._covers_seen(cfg)

    def school_changes(self) -> dict:
        """What the administration changed since this teacher last looked: {"active", "kinds", "changes", "upto", "first"}. Only for a teacher who works WITH a school (signed in, online):
        anyone else gets active=false and nothing else. A server that is down, or not updated yet, is not an error here: the notice just is not there."""
        cfg = self._cloud_cfg()
        quiet = {"active": False, "kinds": [], "changes": 0, "upto": 0, "first": False}
        if not (self.school_managed() and cfg["role"] == "teacher" and cfg.get("uid")):
            return quiet
        if not getattr(self, "_identity_done", False):         # once per run: a renamed account follows
            self._identity_done = True
            self._sync_identity()
        seen = self._changes_seen(cfg)
        first = seen is None            # this computer never looked: it cannot know whether its copy is the school's current one, so it is offered the school's data once (a closed year or a new timetable)
        try:
            rows = self._cloud_client().select("school_changes", f"select=id,kind&id=gt.{seen or 0}&order=id&limit=1000")
        except AppError:
            return quiet
        if first:
            rows = [r for r in rows if r.get("kind") != "students"]      # a list of names changing is only information: not worth a notice on a new computer
        # Every teacher's page sees that SOME cover was written, so the notice is not taken from those rows: the teacher's own cover lessons are taken (they also feed his Today page)
        # and the notice says so only when one of them is new to him.
        upto = max((int(r["id"]) for r in rows), default=seen or 0)       # (a new cover is a new number too, so a notice hidden by «later» comes back for it)
        rows = [r for r in rows if r.get("kind") != "cover"]
        kinds = sorted({r["kind"] for r in rows if r.get("kind") in self._CHANGE_KINDS}, key=self._CHANGE_KINDS.index)
        if self._covers_refresh(cfg):
            kinds.append("cover")
        return {"active": True, "kinds": kinds, "changes": len(rows), "upto": upto, "first": first}

    def school_changes_seen(self, upto) -> dict:
        """The teacher dismissed the notice ("later" does NOT call this; "not now, I have seen it" does)."""
        cfg = self._cloud_cfg()
        if not isinstance(upto, int) or isinstance(upto, bool) or upto < 0:
            raise AppError("bad_request", "upto must be a number.", status=400)
        self._changes_mark(cfg, upto)
        return {"ok": True}

    def school_changes_apply(self, upto) -> dict:
        """"Update now": take the school's timetable and calendar if they changed; the other kinds (students, year end) are only information. The notice is cleared only when it worked."""
        cfg = self._cloud_cfg()
        now = self.school_changes()
        if not now["active"]:
            raise AppError("cloud_not_set", "This computer is not working with a school.", status=409)
        if not isinstance(upto, int) or isinstance(upto, bool) or upto < 0:
            upto = now["upto"]
        out: dict = {"timetable": None, "calendar": None, "grades": None}
        if "timetable" in now["kinds"] or "year_end" in now["kinds"]:      # a closed year makes the old local timetable last year's: the school's one replaces it
            out["timetable"] = self.timetable_from_school(True)
        if ("grades" in now["kinds"] or "school" in now["kinds"]) and not out["timetable"]:      # (taking the timetable takes them too)
            out["grades"] = self.grade_settings_from_school()
        if "calendar" in now["kinds"]:
            try:
                out["calendar"] = self.calendar_from_school()
            except AppError as e:
                if e.code != "calendar_not_published":
                    raise
        self._changes_mark(cfg, min(upto, now["upto"]) if now["upto"] else upto)
        return out

    def cloud_sync_classes(self) -> dict:
        """Tell the school server which classes this teacher teaches (class and subject only, no student names), so the families can write to the right teacher."""
        cfg = self._cloud_cfg()
        if cfg["role"] not in ("teacher", "admin") or not cfg.get("uid"):
            raise AppError("cloud_staff_only", "Sign in with a teacher account first.", status=403)
        if cfg["role"] == "teacher" and cfg.get("url") and cfg.get("key") and cfg.get("mode") == "online":
            # The administration changed the timetable (or closed the year) and this computer has not taken it yet: its own copy is LAST year's. Pushing it would link the teacher
            # to classes that are no longer theirs, so nothing is pushed until the teacher has taken the school's timetable (the notice offers it).
            if {"timetable", "year_end"} & set(self.school_changes()["kinds"]):
                return {"classes": 0, "added": 0, "skipped": [], "held": True}
        store = self._need_store()
        tt = store.load_timetable()
        rooms = {r for day in tt.grid.values() for r in day.values() if r}
        for o in tt.overrides.values():
            rooms |= {e.get("room_id") for e in o.get("extra", []) if e.get("room_id")}
        known = {r.id for r in store.load_structure().rooms}
        rooms &= known
        st = store.load_settings()
        uid, c = cfg["uid"], self._cloud_client()
        subject = (st.subject or "").strip()
        mine = {(r, subject) for r in rooms}
        if cfg["role"] == "admin":                                          # the administration may link itself to anything
            c.upsert("teacher_classes", [{"teacher_id": uid, "class_id": r, "subject": sub, "teacher_name": st.teacher_name} for r, sub in sorted(mine) if sub], "teacher_id,class_id,subject")
            return {"classes": len(mine), "added": len(mine), "skipped": []}
        if not subject:                                                     # a link with an empty subject would be a second row for the same teacher and class
            return {"classes": 0, "added": 0, "skipped": [], "no_subject": True}
        # A teacher only ADDS the links the school's class timetable allows (the server checks the name on the lessons). Nothing is ever removed from here:
        # an empty or half-filled local timetable must not unlink the teacher from the families (the administration unlinks).
        have = {(r["class_id"], r["subject"]) for r in c.select("teacher_classes", f"select=class_id,subject&teacher_id=eq.{uid}")}
        added, skipped = 0, []
        for room, sub in sorted(mine - have):
            try:
                c.insert("teacher_classes", {"teacher_id": uid, "class_id": room, "subject": sub, "teacher_name": st.teacher_name})
                added += 1
            except AppError as e:
                if e.code in ("cloud_offline", "cloud_session_expired", "cloud_signed_out"):
                    raise
                skipped.append(room)                                        # not a class of this teacher in the school's timetable
        return {"classes": len(have) + added, "added": added, "skipped": skipped}
