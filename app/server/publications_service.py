"""Publications to the families (documents and week plans) made by the school's staff."""
from __future__ import annotations

import base64
import re
import urllib.parse
import uuid

from ..core.errors import AppError
from ..core.upload_check import SHARE_EXT, check_document, check_picture
from .cloud_service import _client_id, save_once


class PublicationsMixin:
    KINDS = ("presentation", "quiz", "revision", "link", "other", "message")

    def list_publications(self) -> dict:
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"] and cfg["refresh"]):
            return {"connected": False, "role": "", "items": []}
        try:
            rows = self._cloud_client().select("publications", "select=id,class_id,kind,title,url,file_path,approved,visible_from,visible_until,created_at,note,trimester,week,body&order=created_at.desc&limit=500")
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_error", "cloud_signed_out", "cloud_bad_login", "cloud_session_expired"):
                return {"connected": False, "role": cfg["role"], "items": [], "problem": e.code}
            raise
        return {"connected": True, "role": cfg["role"], "items": rows}

    def _need_staff(self):
        if self._cloud_cfg()["role"] not in ("admin", "teacher"):
            raise AppError("cloud_staff_only", "Only teachers and the administration can do this.", status=403)

    def _stamp(self, v, end=False):
        v = str(v or "")
        if not v:
            return None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise AppError("bad_value", "The date is not right.", status=400)
        clock = "23:59:59" if end else "00:00:00"
        mode = self._need_store().load_settings().summer_time       # Egypt does not always move its clock: the teacher says which (auto = follow the time-zone rules)
        if mode == "off":
            return f"{v}T{clock}+02:00"
        if mode == "on":
            return f"{v}T{clock}+03:00"
        try:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            return datetime.fromisoformat(f"{v}T{clock}").replace(tzinfo=ZoneInfo("Africa/Cairo")).isoformat()
        except Exception:                                 # no time-zone data on this computer: the winter offset
            return f"{v}T{clock}+02:00"

    @staticmethod
    def _week_columns(b: dict) -> dict:
        """The week a file belongs to and the teacher's note about it (what is in it, how far we got), shown to students next to the file."""
        out = {}
        if "note" in b:
            out["note"] = " ".join(str(b.get("note") or "").split())[:300]
        if "week" in b or "trimester" in b:
            t, w = b.get("trimester"), b.get("week")
            ok = isinstance(t, int) and isinstance(w, int) and 0 <= t <= 2 and 1 <= w <= 60
            out["trimester"], out["week"] = (t, w) if ok else (None, None)
        return out

    def add_publication(self, b: dict) -> dict:
        """Put a file, a link or a short message where the students of a class (or of several classes: class_ids) can see it.
        One file is uploaded once and shared by the items of all the classes."""
        self._need_staff()
        ids = [str(x) for x in (b.get("class_ids") or [b.get("class_id", "")])]
        if not ids or len(ids) > 40 or not all(re.fullmatch(r"[a-z0-9_-]{1,40}", x) for x in ids):
            raise AppError("bad_value", "Choose the class.", status=400)
        kind = b.get("kind")
        title = " ".join(str(b.get("title", "")).split())[:120]
        if kind not in self.KINDS or not title:
            raise AppError("bad_value", "Write a title and choose the kind.", status=400)
        base = {"kind": kind, "title": title, "approved": bool(b.get("approved")),
                "visible_from": self._stamp(b.get("visible_from")), "visible_until": self._stamp(b.get("visible_until"), True),
                **self._week_columns(b)}
        if kind == "quiz" and not base["visible_from"]:
            raise AppError("quiz_needs_date", "A quiz must have a date to show from (after it ends).", status=400)
        c = self._cloud_client()
        f = b.get("file")
        path = ""
        if kind == "message":
            body = "\n".join(" ".join(x.split()) for x in str(b.get("body", "")).strip().splitlines())[:600].strip()
            if not body:
                raise AppError("bad_value", "Write the message.", status=400)
            base["body"] = body
        elif isinstance(f, dict) and f.get("data_b64"):
            try:
                raw = base64.b64decode(f["data_b64"])
            except ValueError as e:
                raise AppError("file_unreadable", status=400) from e
            if len(raw) > 15 * 1024 * 1024:
                raise AppError("file_too_big", "The file is bigger than 15 MB. Share a link instead.", status=400)
            if not str(f.get("filename") or "").lower().endswith(SHARE_EXT):       # families open these: a page, a script or a program is not one of them
                raise AppError("bad_value", "Share a Word, PowerPoint, Excel, PDF, text or picture file.", status=400)
            check_document(str(f.get("filename") or ""), raw)
            if str(f.get("filename") or "").lower().endswith((".png", ".jpg", ".jpeg")):
                check_picture(raw)                                                  # a picture is believed only when it opens as one
            name = re.sub(r"[^A-Za-z0-9._-]", "_", str(f.get("filename") or "file"))[-60:]
            path = f"{ids[0]}/{uuid.uuid4().hex[:10]}-{name}"
            c.upload("files", path, raw, "application/octet-stream")
            base["file_path"] = path
        else:
            link = str(b.get("url", "")).strip()
            if not re.fullmatch(r"https?://\S{3,500}", link):
                raise AppError("bad_value", "Add a file or a link that starts with https://", status=400)
            base["url"] = link
        mine = _client_id(b.get("client_id"))
        made = {}
        for cid in ids:     # one id per class, worked out from the form's id: a second try meets the rows it already made instead of adding more
            rid = str(uuid.uuid5(uuid.UUID(mine), cid))
            save_once(c, "publications", {"id": rid, "class_id": cid, **base})
            made[cid] = rid
        return {**self._after_save(self.list_publications), "ids": made}      # what was made is told here, not found again by reading the whole list (that read can fail after the save worked)

    def set_publication(self, pid: str, b: dict) -> dict:
        self._need_staff()
        if not re.fullmatch(r"[0-9a-f-]{36}", pid):
            raise AppError("bad_value", "Unknown item.", status=400)
        row = {}
        if "approved" in b:
            row["approved"] = bool(b["approved"])
        if "visible_from" in b:
            row["visible_from"] = self._stamp(b["visible_from"])
        if "visible_until" in b:
            row["visible_until"] = self._stamp(b["visible_until"], True)
        if "body" in b:
            row["body"] = "\n".join(" ".join(x.split()) for x in str(b["body"]).strip().splitlines())[:600].strip()
        if "title" in b:
            row["title"] = " ".join(str(b["title"]).split())[:120]
        row.update(self._week_columns(b))
        if row:
            self._cloud_client().update("publications", f"id=eq.{pid}", row)
        return self.list_publications()

    def delete_publication(self, pid: str) -> dict:
        self._need_staff()
        if not re.fullmatch(r"[0-9a-f-]{36}", pid):
            raise AppError("bad_value", "Unknown item.", status=400)
        c = self._cloud_client()
        rows = c.select("publications", f"select=file_path&id=eq.{pid}")
        c.delete("publications", f"id=eq.{pid}")
        for r in rows:   # the same uploaded file may serve the other classes of the grade: it goes only with its last item
            path = r.get("file_path")
            if path and not c.select("publications", f"select=id&file_path=eq.{urllib.parse.quote(path)}&limit=1"):
                c.remove_object("files", path)
        return self.list_publications()
