"""The teacher's own alarm tones: a short .wav or .mp3 file chosen from the computer, kept in the program's own folder (not in the data folder)
and offered next to the built-in tones. The chosen tone is named "my:<id>"."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

from ..core import paths
from ..core.errors import AppError

MAX_BYTES, MAX_MINE = 2_500_000, 10
_ID = re.compile(r"^[0-9a-f]{10}$")


def _kind_of(raw: bytes, ext: str) -> bool:
    """Is this really a wav / mp3 file (the extension alone proves nothing)?"""
    if ext == ".wav":
        return raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    return raw[:3] == b"ID3" or (len(raw) > 2 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0)


class SoundsMixin:
    def _sounds_dir(self) -> Path:
        return paths.app_support_dir() / "sounds"

    def _sounds_index(self) -> dict:
        try:
            d = json.loads((self._sounds_dir() / "index.json").read_text(encoding="utf-8"))
            return {k: v for k, v in d.items() if _ID.match(k) and isinstance(v, dict) and (self._sounds_dir() / f"{k}{v.get('ext', '')}").is_file()}
        except (OSError, ValueError):
            return {}

    def _sounds_save(self, idx: dict) -> None:
        d = self._sounds_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.json").write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")

    def sounds_list(self) -> dict:
        from ..core import sounds
        idx = self._sounds_index()
        return {"sounds": sounds.listing(), "mine": [{"id": f"my:{k}", "name": v["name"]} for k, v in idx.items()]}

    def sound_known(self, kind: str) -> bool:
        from ..core import sounds
        return kind in sounds.SOUNDS or (kind.startswith("my:") and kind[3:] in self._sounds_index())

    def sound_path(self, kind: str) -> Path | None:
        """The file behind a "my:<id>" tone (None for the built-in tones or a file that is gone)."""
        if not str(kind).startswith("my:"):
            return None
        v = self._sounds_index().get(kind[3:])
        return (self._sounds_dir() / f"{kind[3:]}{v['ext']}") if v else None

    def sound_data(self, kind: str) -> dict:
        """The file as base64, so a browser window (no desktop sound) can play it too."""
        p = self.sound_path(kind)
        if not p:
            raise AppError("sound_missing", "This sound is not here any more.", status=404)
        return {"mime": "audio/wav" if p.suffix == ".wav" else "audio/mpeg", "data_b64": base64.b64encode(p.read_bytes()).decode()}

    def sound_add(self, b: dict) -> dict:
        name = str((b or {}).get("filename") or "")
        ext = Path(name).suffix.lower()
        if ext not in (".wav", ".mp3"):
            raise AppError("sound_bad_file", "Choose a .wav or .mp3 file.", status=400)
        try:
            raw = base64.b64decode(str((b or {}).get("data_b64") or ""), validate=False)
        except ValueError as e:
            raise AppError("sound_bad_file", "Choose a .wav or .mp3 file.", status=400) from e
        if len(raw) > MAX_BYTES:
            raise AppError("sound_too_big", "The sound is bigger than 2.5 MB. Choose a shorter one.", status=400)
        if not _kind_of(raw, ext):
            raise AppError("sound_bad_file", "Choose a .wav or .mp3 file.", status=400)
        idx = self._sounds_index()
        sid = hashlib.sha1(raw).hexdigest()[:10]
        if sid not in idx and len(idx) >= MAX_MINE:
            raise AppError("sound_too_many", "You can keep up to 10 sounds. Remove one first.", status=409)
        label = re.sub(r"[\x00-\x1f‪-‮⁦-⁩]", "", Path(name).stem).strip()[:40] or "sound"
        d = self._sounds_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sid}{ext}").write_bytes(raw)
        idx[sid] = {"name": label, "ext": ext}
        self._sounds_save(idx)
        return {**self.sounds_list(), "added": f"my:{sid}"}

    def sound_remove(self, kind: str) -> dict:
        idx = self._sounds_index()
        sid = str(kind)[3:] if str(kind).startswith("my:") else ""
        if sid in idx:
            (self._sounds_dir() / f"{sid}{idx[sid]['ext']}").unlink(missing_ok=True)
            idx.pop(sid)
            self._sounds_save(idx)
            cur = self.get_reminders()
            if cur.get("sound_kind") == kind:                       # the tone in use is gone: back to the first built-in one
                self.put_reminders({"sound_kind": "bell"})
        return self.sounds_list()
