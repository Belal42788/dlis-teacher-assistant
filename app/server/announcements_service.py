"""Announcements written by the administration: list, post (with pictures), edit, delete."""
from __future__ import annotations

import base64
import io
import re
import uuid
from datetime import date

from ..core.errors import AppError
from ..core.upload_check import check_picture
from .cloud_service import _client_id, _outcome_unknown, save_once


def _small_jpeg(b64: str, side: int = 1280) -> bytes:
    """A picture from the teacher's computer, made small (free server space is limited)."""
    from PIL import Image
    try:
        raw = base64.b64decode(b64)
    except ValueError as e:
        raise AppError("image_unreadable", "This picture could not be read.", status=400) from e
    check_picture(raw)
    try:
        im = Image.open(io.BytesIO(raw))
        im = im.convert("RGB")
    except Exception as e:
        raise AppError("image_unreadable", "This picture could not be read.", status=400) from e
    im.thumbnail((side, side))
    out = io.BytesIO(); im.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


class AnnouncementsMixin:
    _ANN_OLD = "id,title,body,audience,starts_on,ends_on,created_at,image_path"
    _ANN_SIDES = (("image_path", "image", "remove_image"), ("image_path_en", "image_en", "remove_image_en"))     # (column, picture sent, "remove it" sent): Arabic side, English side
    _ENGLISH_COLS = ("title_en", "body_en", "image_path_en")

    def _announcement_rows(self, c) -> list:
        order = "&order=starts_on.desc,created_at.desc&limit=100"
        tries = (f"{self._ANN_OLD},title_en,body_en,image_path_en,on_website", f"{self._ANN_OLD},title_en,body_en,image_path_en", self._ANN_OLD)   # newest server first, then older ones (schema.sql not run yet)
        for i, cols in enumerate(tries):
            try:
                return c.select("announcements", f"select={cols}{order}")
            except AppError as e:
                if i == len(tries) - 1 or not self._server_lacks_column(e, "title_en", "on_website"):
                    raise                                                            # a broken server must reach the teacher, not look like "this school has no English"
        return []

    def _server_has_no_english(self, e: AppError) -> bool:
        return self._server_lacks_column(e, "title_en")

    def list_announcements(self) -> dict:
        cfg = self._cloud_cfg()
        if not (cfg["url"] and cfg["key"] and cfg["refresh"]):
            return {"connected": False, "role": "", "items": []}
        try:
            rows = self._announcement_rows(self._cloud_client())
        except AppError as e:
            if e.code in ("cloud_offline", "cloud_error", "cloud_signed_out", "cloud_bad_login", "cloud_session_expired"):
                return {"connected": False, "role": cfg["role"], "items": [], "problem": e.code}
            raise
        today = date.today().isoformat()
        base = f"{cfg['url']}/storage/v1/object/public/announce/"
        for r in rows:
            r.setdefault("title_en", ""); r.setdefault("body_en", ""); r.setdefault("image_path_en", ""); r["on_website"] = bool(r.get("on_website"))
            r["image_url"] = base + r["image_path"] if r.get("image_path") else ""
            r["image_url_en"] = base + r["image_path_en"] if r.get("image_path_en") else ""
            r["active"] = (r.get("starts_on") or "") <= today and (not r.get("ends_on") or r["ends_on"] >= today)
        return {"connected": True, "role": cfg["role"], "items": rows}

    def _announcement_row(self, b: dict, partial: bool) -> dict:
        row = {}
        for k, n in (("title", 120), ("title_en", 120)):
            if not partial or k in b:
                row[k] = " ".join(str(b.get(k, "")).split())[:n]
        for k in ("body", "body_en"):
            if not partial or k in b:
                row[k] = str(b.get(k, "")).strip()[:2000]
        if not partial and not (row["title"] or row["title_en"]):
            raise AppError("bad_value", "Write a title for the announcement (Arabic, English or both).", status=400)
        if not partial or "audience" in b:
            if b.get("audience") not in ("staff", "parents", "all"):
                raise AppError("bad_value", "Choose who the announcement is for.", status=400)
            row["audience"] = b["audience"]
            if b["audience"] != "all":
                row["on_website"] = False      # the public page only ever shows what is for everyone: a notice for parents or staff is taken off it
        if "on_website" in b and row.get("audience", "all" if partial else b.get("audience")) == "all":
            row["on_website"] = b["on_website"] is True
        for k in ("starts_on", "ends_on"):
            if partial and k not in b:
                continue
            v = str(b.get(k) or "")
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise AppError("bad_value", "The date is not right.", status=400)
            if v:
                row[k] = v
            elif partial and k == "ends_on":
                row[k] = None      # the end date was cleared
        if row.get("ends_on") and row.get("starts_on") and row["ends_on"] < row["starts_on"]:
            raise AppError("bad_value", "The end date is before the start date.", status=400)
        return row

    def _announcement_pictures(self, c, b: dict, row: dict, old: dict, uploaded: list) -> list:
        """Uploads the new pictures (Arabic side / English side) into `row` and returns the old picture files that are no longer used.
        Every file put in storage is also added to `uploaded`, so the caller can take it back out if the announcement itself is then refused."""
        gone = []
        for col, key, remove in self._ANN_SIDES:
            img = b.get(key)
            if isinstance(img, dict) and img.get("data_b64"):
                row[col] = f"{uuid.uuid4().hex}.jpg"
                c.upload("announce", row[col], _small_jpeg(img["data_b64"]), "image/jpeg")
                uploaded.append(row[col])
            elif b.get(remove):
                row[col] = ""
            if old.get(col) and col in row and row[col] != old[col]:
                gone.append(old[col])
        return gone

    @staticmethod
    def _take_back(c, uploaded: list) -> None:
        for path in uploaded:
            try:
                c.remove_object("announce", path)
            except AppError:
                pass                                   # the original error is the one that matters

    def _write_announcement(self, c, row: dict, write) -> None:
        """Runs the insert/update. A server that has not had schema.sql run yet lacks the English columns and/or the website tick: an announcement that does not
        use them is still saved (without them); one that does cannot be, and says why instead of failing with a database error."""
        cur = dict(row)
        for _ in range(3):
            try:
                write(cur)
                return
            except AppError as e:
                if self._server_lacks_column(e, "on_website"):
                    if cur.get("on_website"):
                        raise AppError("server_not_updated", "The school server has not been updated for website news yet. Run schema.sql, then try again.", status=409) from e
                    cur.pop("on_website", None)
                elif self._server_has_no_english(e):
                    if any(cur.get(k) for k in self._ENGLISH_COLS):
                        raise AppError("server_not_updated", "The school server has not been updated for English announcements yet. Run schema.sql, then try again.", status=409) from e
                    cur = {k: v for k, v in cur.items() if k not in self._ENGLISH_COLS}
                else:
                    raise
        raise AppError("cloud_error", "The school server did not accept the announcement.", status=502)

    def post_announcement(self, b: dict) -> dict:
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can post announcements.", status=403)
        row = self._announcement_row(b, False)
        row["id"] = _client_id(b.get("client_id"))      # the form's own id: posting again after a lost answer finds the same announcement, it does not add another
        c = self._cloud_client()
        uploaded: list = []
        try:
            self._announcement_pictures(c, b, row, {}, uploaded)
            self._write_announcement(c, row, lambda r: save_once(c, "announcements", r))
        except AppError as e:
            if not _outcome_unknown(e):
                self._take_back(c, uploaded)           # a picture must not stay in a public bucket for an announcement that was never saved
            raise                                      # (when we cannot tell whether it landed, the pictures stay: a saved announcement must not lose its picture)
        return {**self._after_save(self.list_announcements), "saved": row["id"]}

    def _old_announcement(self, c, aid: str) -> dict:
        cols = "image_path,image_path_en,title,title_en"
        try:
            return next(iter(c.select("announcements", f"select={cols}&id=eq.{aid}")), {})
        except AppError as e:
            if not self._server_has_no_english(e):
                raise
            plain = ",".join(x for x in cols.split(",") if x not in self._ENGLISH_COLS)      # an older schema.sql: the Arabic side only
            return next(iter(c.select("announcements", f"select={plain}&id=eq.{aid}")), {})

    def update_announcement(self, aid: str, b: dict) -> dict:
        """Change an announcement that is already out. A new picture replaces the old one on its side; remove_image / remove_image_en drop one."""
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can change announcements.", status=403)
        if not re.fullmatch(r"[0-9a-f-]{36}", aid):
            raise AppError("bad_value", "Unknown announcement.", status=400)
        row = self._announcement_row(b, True)
        c = self._cloud_client()
        old = self._old_announcement(c, aid)
        if not ({**old, **row}.get("title") or {**old, **row}.get("title_en")):
            raise AppError("bad_value", "Write a title for the announcement (Arabic, English or both).", status=400)
        uploaded: list = []
        try:
            gone = self._announcement_pictures(c, b, row, old, uploaded)
            if row:
                self._write_announcement(c, row, lambda r: c.update("announcements", f"id=eq.{aid}", r) if r else None)
        except AppError:
            self._take_back(c, uploaded)
            raise
        for path in gone:
            c.remove_object("announce", path)
        return self.list_announcements()

    def delete_announcement(self, aid: str) -> dict:
        if self._cloud_cfg()["role"] != "admin":
            raise AppError("cloud_admin_only", "Only the administration can delete announcements.", status=403)
        if not re.fullmatch(r"[0-9a-f-]{36}", aid):
            raise AppError("bad_value", "Unknown announcement.", status=400)
        c = self._cloud_client()
        try:
            rows = c.select("announcements", f"select=image_path,image_path_en&id=eq.{aid}")
        except AppError as e:
            if not self._server_has_no_english(e):
                raise
            rows = c.select("announcements", f"select=image_path&id=eq.{aid}")
        for r in rows:
            for col in ("image_path", "image_path_en"):
                if r.get(col):
                    c.remove_object("announce", r[col])
        c.delete("announcements", f"id=eq.{aid}")
        return self.list_announcements()
