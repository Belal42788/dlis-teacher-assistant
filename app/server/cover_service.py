"""Cover for an absent teacher («البديل»). The administration chooses the day and the absent teacher, the page lists that teacher's lessons of the day (from the class
timetables) and the teachers who are FREE in each lesson's time; the administration picks one per lesson and saves. The rows live on the school server (table substitutions):
the substitute gets them on his Today (and a notice), the families of the class see a cover lesson in the timetable.
A teacher's side of it (taking his own rows) is at the bottom: `CoverTeacherMixin`."""
from __future__ import annotations

import urllib.parse
from datetime import date, datetime

from ..core.errors import AppError
from ..core.models import Room, is_safe_id
from .class_timetable_service import _ROOM, _order, _same_time, _teachers, class_label
from .teacher_accounts_service import name_key

_Q = urllib.parse.quote


def _day(v) -> date:
    try:
        return date.fromisoformat(str(v or ""))
    except ValueError as e:
        raise AppError("bad_date", "Choose a valid date.", status=400) from e


def _stamp(v: str):
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


class CoverMixin:
    # ------------------------------------------------------------------ the administration
    def _cover_people(self, c) -> list[dict]:
        """The accounts that may take a lesson: teachers (and an administrator who teaches), not disabled."""
        rows = c.select("profiles", "select=id,full_name,role,disabled_at&role=in.(teacher,admin)&disabled_at=is.null&order=full_name&limit=1000")
        return [{"id": r["id"], "name": " ".join(str(r.get("full_name") or "").split())} for r in rows if str(r.get("full_name") or "").strip()]

    def _cover_lessons(self, c, iso: str) -> list[dict]:
        """Every lesson of the school on that weekday: {class_id, period, subject, teacher, start_time, end_time}."""
        weekday = _day(iso).strftime("%A")
        rows = c.select("class_timetable", f"select=class_id,day,period,subject,teacher,start_time,end_time&day=eq.{_Q(weekday, safe='')}&limit=20000")
        return [r for r in rows if r.get("subject")]

    @staticmethod
    def _busy(people: list[dict], lessons: list[dict], subs: list[dict], lesson: dict) -> set[str]:
        """The ids of the people who are in another lesson (their own, or a cover they already have) at the time of this one."""
        keys: dict[str, str] = {name_key(p["name"]): p["id"] for p in people}
        busy: set[str] = set()
        for r in lessons:
            if (r["class_id"], str(r["period"])) == (lesson["class_id"], str(lesson["period"])) or not _same_time(lesson, r):
                continue
            for n in _teachers(r.get("teacher")):
                if name_key(n) in keys:
                    busy.add(keys[name_key(n)])
        times = {(r["class_id"], str(r["period"])): r for r in lessons}
        for s in subs:
            at = times.get((s["class_id"], str(s["period"])))
            if at and (s["class_id"], str(s["period"])) != (lesson["class_id"], str(lesson["period"])) and _same_time(lesson, at):
                busy.add(str(s["sub_id"]))
        return busy

    def cover_overview(self, q: dict | None = None) -> dict:
        """{"teachers": [names], "lessons": [...]}: with a date and an absent teacher, that teacher's lessons of the day, each with the cover already chosen and the free teachers to choose from."""
        c = self._ctt_admin()
        q = q or {}
        people = self._cover_people(c)
        names = sorted({n for p in people for n in [p["name"]]}, key=str.casefold)
        out = {"teachers": names, "date": "", "lessons": []}
        teacher = " ".join(str(q.get("teacher") or "").split())
        if not q.get("date") or not teacher:
            return out
        iso = _day(q.get("date")).isoformat()
        out["date"] = iso
        lessons = self._cover_lessons(c, iso)
        subs = c.select("substitutions", f"select=class_id,period,sub_id,sub_name,absent_name&day=eq.{iso}&limit=2000")
        have = {(s["class_id"], str(s["period"])): s for s in subs}
        want = name_key(teacher)
        mine = [r for r in lessons if any(name_key(n) == want for n in _teachers(r.get("teacher")))]
        mine.sort(key=lambda r: (str(r.get("start_time") or ""), _order(r["class_id"])))
        for r in mine:
            busy = self._busy(people, lessons, subs, r) | {p["id"] for p in people if name_key(p["name"]) == want}
            cur = have.get((r["class_id"], str(r["period"])))
            out["lessons"].append({"class_id": r["class_id"], "class_name": class_label(r["class_id"]), "period": str(r["period"]), "subject": r.get("subject") or "",
                                   "start": str(r.get("start_time") or "")[:5], "end": str(r.get("end_time") or "")[:5],
                                   "sub_id": cur["sub_id"] if cur else "", "sub_name": cur["sub_name"] if cur else "",
                                   "free": [p for p in people if p["id"] not in busy or (cur and p["id"] == cur["sub_id"])]})
        return out

    def cover_save(self, b: dict) -> dict:
        """Saves the choices of the page: {"date", "teacher", "items": [{"class_id", "period", "sub_id"}]}. An empty sub_id takes the cover away. Every lesson is checked
        again here: it must be a lesson of that teacher on that weekday, and the substitute must be a free, active teacher."""
        c = self._ctt_admin()
        b = b or {}
        d = _day(b.get("date"))
        if d < date.today():
            raise AppError("bad_date", "Cover is for today or a coming day.", status=400)
        iso = d.isoformat()
        teacher = " ".join(str(b.get("teacher") or "").split())
        items = b.get("items")
        if not teacher or not isinstance(items, list) or len(items) > 40:
            raise AppError("bad_request", "Choose the absent teacher and the lessons.", status=400)
        people = {p["id"]: p for p in self._cover_people(c)}
        lessons = self._cover_lessons(c, iso)
        subs = c.select("substitutions", f"select=class_id,period,sub_id&day=eq.{iso}&limit=2000")
        want = name_key(teacher)
        saved = removed = 0
        for it in items:
            cid, period, sub = str((it or {}).get("class_id") or ""), str((it or {}).get("period") or ""), str((it or {}).get("sub_id") or "")
            lesson = next((r for r in lessons if r["class_id"] == cid and str(r["period"]) == period), None)
            if not is_safe_id(cid) or not lesson or not any(name_key(n) == want for n in _teachers(lesson.get("teacher"))):
                raise AppError("bad_request", f"{cid} period {period} is not a lesson of {teacher} on that day.", status=400)
            key = f"day=eq.{iso}&class_id=eq.{_Q(cid, safe='')}&period=eq.{_Q(period, safe='')}"
            if not sub:
                if any(s["class_id"] == cid and str(s["period"]) == period for s in subs):
                    c.delete("substitutions", key)
                    removed += 1
                continue
            who = people.get(sub)
            if not who or name_key(who["name"]) == want:
                raise AppError("bad_request", "Choose a teacher who has an account and is not the absent one.", status=400)
            others = [s for s in subs if (s["class_id"], str(s["period"])) != (cid, period)]
            if sub in self._busy(list(people.values()), lessons, others, lesson):
                raise AppError("teacher_busy", f"{who['name']} is in another lesson at that time.", status=409)
            absent = next((n.strip() for n in _teachers(lesson.get("teacher")) if name_key(n) == want), teacher)
            c.upsert("substitutions", [{"day": iso, "class_id": cid, "period": period, "subject": str(lesson.get("subject") or "")[:60], "absent_name": absent[:80],
                                        "sub_id": sub, "sub_name": who["name"][:80]}], "day,class_id,period")
            subs = others + [{"class_id": cid, "period": period, "sub_id": sub}]
            saved += 1
        return {"saved": saved, "removed": removed}

    def cover_timetable(self, q: dict | None = None) -> dict:
        """One teacher's own weekly timetable, read from the class timetables: {"days": {"Sunday": [{period, start, end, class_id, class_name, subject}]}}."""
        c = self._ctt_admin()
        teacher = " ".join(str((q or {}).get("teacher") or "").split())
        if not teacher:
            raise AppError("bad_request", "Choose a teacher.", status=400)
        want = name_key(teacher)
        days: dict[str, list] = {d: [] for d in self._need_store().load_settings().working_days}
        for r in c.select("class_timetable", "select=class_id,day,period,subject,teacher,start_time,end_time&limit=20000"):
            if r.get("subject") and r["day"] in days and any(name_key(n) == want for n in _teachers(r.get("teacher"))):
                days[r["day"]].append({"period": str(r["period"]), "start": str(r.get("start_time") or "")[:5], "end": str(r.get("end_time") or "")[:5],
                                       "class_id": r["class_id"], "class_name": class_label(r["class_id"]), "subject": r.get("subject") or ""})
        for rows in days.values():
            rows.sort(key=lambda x: (x["start"], x["period"]))
        return {"teacher": teacher, "days": days}

    # ------------------------------------------------------------------ the teacher who takes the lesson
    def _covers_path(self):
        return self._need_store().root / "school_covers.json"

    def _covers_read(self, cfg: dict) -> dict:
        d = self._need_store().read_json(self._covers_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        mine = d.get(f"{cfg['url']}|{cfg['uid']}")
        return mine if isinstance(mine, dict) else {}

    def _covers_write(self, cfg: dict, mine: dict) -> None:
        store = self._need_store()
        d = store.read_json(self._covers_path(), {}, check=lambda x: isinstance(x, dict) or (_ for _ in ()).throw(ValueError("bad"))) or {}
        d[f"{cfg['url']}|{cfg['uid']}"] = mine
        store.write_json(self._covers_path(), d)

    def _covers_refresh(self, cfg: dict) -> int:
        """Takes this teacher's own cover lessons from the school (today and later) into a small file; the Today page reads it, so it also works with no connection.
        Returns how many are NEW to him (not looked at yet). A server that is down keeps the last copy."""
        try:
            rows = self._cloud_client().select("substitutions", f"select=day,class_id,period,subject,absent_name,at&sub_id=eq.{_Q(str(cfg['uid']), safe='')}&day=gte.{date.today().isoformat()}&order=day&limit=500")
        except AppError:
            return len(self._covers_new(self._covers_read(cfg)))
        mine = self._covers_read(cfg)
        seen = mine.get("seen_at")
        if seen is None:            # the first look on this computer: what is there already is not news
            stamps = [s for s in (_stamp(r.get("at")) for r in rows) if s]
            seen = max(stamps).isoformat() if stamps else datetime.now().astimezone().isoformat()
        mine = {"rows": [{k: str(r.get(k) or "") for k in ("day", "class_id", "period", "subject", "absent_name", "at")} for r in rows if _ROOM.fullmatch(str(r.get("class_id", "")))], "seen_at": seen}
        self._covers_write(cfg, mine)
        return len(self._covers_new(mine))

    @staticmethod
    def _covers_new(mine: dict) -> list[dict]:
        seen = _stamp(mine.get("seen_at") or "")
        return [r for r in mine.get("rows", []) if seen and (_stamp(r.get("at")) or seen) > seen]

    def _covers_seen(self, cfg: dict) -> None:
        mine = self._covers_read(cfg)
        stamps = [s for s in (_stamp(r.get("at")) for r in mine.get("rows", [])) if s]
        if stamps:
            mine["seen_at"] = max(stamps + [_stamp(mine.get("seen_at") or "") or max(stamps)]).isoformat()
            self._covers_write(cfg, mine)

    def _covers_on(self, iso: str) -> list[dict]:
        """The cover lessons given to this teacher for that day, as one-day extra lessons."""
        cfg = self._cloud_cfg()
        if not (self.school_managed() and cfg.get("uid")):
            return []
        try:
            return [r for r in self._covers_read(cfg).get("rows", []) if r.get("day") == iso]
        except (AppError, OSError):
            return []

    def _with_covers(self, tt, structure, iso: str):
        """Today's timetable and class list with the cover lessons put in (in memory only, never saved). A class this teacher does not teach gets a stand-in room, so the lesson shows."""
        rows = self._covers_on(iso)
        if not rows:
            return tt, structure
        known = {r.id for r in structure.rooms}
        extra = []
        for r in rows:
            m = _ROOM.fullmatch(r["class_id"])
            if r["class_id"] not in known and m:
                extra.append(Room(id=r["class_id"], grade_id=m[1], name=class_label(r["class_id"]), subject=r.get("subject") or ""))
                known.add(r["class_id"])
        structure = structure.model_copy(update={"rooms": [*structure.rooms, *extra]})
        tt = tt.model_copy(deep=True)
        ov = tt.overrides.setdefault(iso, {})
        ov.setdefault("extra", [])
        for r in rows:
            if not any(str(x.get("period")) == r["period"] and x.get("room_id") == r["class_id"] for x in ov["extra"]):
                ov["extra"].append({"period": r["period"], "room_id": r["class_id"], "kind": "cover", "note": r.get("absent_name") or "", "school": True,
                                  "label_en": class_label(r["class_id"]), "label_ar": class_label(r["class_id"], "ar")})
        return tt, structure
