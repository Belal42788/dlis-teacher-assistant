"""The reminder sounds: a few pleasant tones, described as notes so that the computer (WAV) and the browser (Web Audio) play the same thing.
A note is (frequency Hz, start s, length s, volume 0-1, how fast it fades). A tone is the sum of a few partials: (multiple of the frequency, volume)."""
from __future__ import annotations

import io
import math
import struct
import wave

_BELL = [(1.0, 1.0), (2.0, 0.45), (3.0, 0.25), (4.2, 0.12)]
_SOFT = [(1.0, 1.0), (2.0, 0.18)]
_WOOD = [(1.0, 1.0), (3.9, 0.3)]
_PURE = [(1.0, 1.0)]

SOUNDS: dict[str, dict] = {
    "bell":    {"partials": _BELL, "gap": 0.9, "notes": [(880, 0.0, 1.3, 0.5, 3.2), (880, 1.0, 1.3, 0.5, 3.2)]},
    "school":  {"partials": _BELL, "gap": 1.2, "notes": [(659, 0.0, 1.2, 0.5, 3.0), (523, 0.7, 1.6, 0.5, 2.6)]},
    "chime":   {"partials": _SOFT, "gap": 1.0, "notes": [(1047, 0.0, 0.9, 0.4, 4.0), (1319, 0.2, 0.9, 0.4, 4.0), (1568, 0.4, 0.9, 0.4, 4.0), (2093, 0.6, 1.4, 0.4, 3.0)]},
    "marimba": {"partials": _WOOD, "gap": 0.8, "notes": [(880, 0.0, 0.4, 0.6, 9.0), (1319, 0.18, 0.4, 0.6, 9.0), (880, 0.36, 0.4, 0.6, 9.0), (1319, 0.54, 0.4, 0.6, 9.0)]},
    "melody":  {"partials": _SOFT, "gap": 1.0, "notes": [(523, 0.0, 0.5, 0.45, 4.5), (659, 0.3, 0.5, 0.45, 4.5), (784, 0.6, 0.5, 0.45, 4.5), (659, 0.9, 0.5, 0.45, 4.5), (1047, 1.2, 0.9, 0.45, 3.0)]},
    "soft":    {"partials": _SOFT, "gap": 1.4, "notes": [(523, 0.0, 1.4, 0.35, 2.2), (659, 0.5, 1.6, 0.35, 2.2)]},
    "digital": {"partials": _PURE, "gap": 0.7, "square": True, "notes": [(1000, 0.0, 0.12, 0.25, 0.0), (1000, 0.2, 0.12, 0.25, 0.0), (1000, 0.4, 0.12, 0.25, 0.0), (1000, 0.6, 0.12, 0.25, 0.0)]},
    "classic": {"partials": _PURE, "gap": 1.0, "notes": [(880, 0.0, 0.22, 0.3, 0.0), (880, 0.28, 0.22, 0.3, 0.0), (880, 0.56, 0.22, 0.3, 0.0)]},
}
DEFAULT = "bell"


def sound_id(v) -> str:
    return v if v in SOUNDS else DEFAULT


def listing() -> list[dict]:
    """What the browser needs to play every tone itself (preview and the browser version)."""
    return [{"id": k, "partials": v["partials"], "notes": v["notes"], "gap": v["gap"], "square": bool(v.get("square")), "length": length(k)} for k, v in SOUNDS.items()]


def length(kind: str) -> float:
    s = SOUNDS[sound_id(kind)]
    return max(t0 + d for _f, t0, d, _a, _k in s["notes"])


_CACHE: dict[str, bytes] = {}


def wav_bytes(kind: str) -> bytes:
    """The tone as a small 16-bit mono WAV, played by the computer itself (a minimised web page is not allowed to make sound)."""
    kind = sound_id(kind)
    if kind in _CACHE:
        return _CACHE[kind]
    s, rate = SOUNDS[kind], 22050
    total = int((length(kind) + 0.15) * rate)
    buf = [0.0] * total
    norm = sum(a for _m, a in s["partials"])
    for freq, t0, dur, amp, decay in s["notes"]:
        first, n = int(t0 * rate), int(dur * rate)
        for i in range(n):
            if first + i >= total:
                break
            t = i / rate
            env = min(1.0, t / 0.008) * (math.exp(-decay * t) if decay else 1.0) * min(1.0, (dur - t) / 0.03)    # quick start, fade, soft end: no clicks
            if s.get("square"):
                v = 1.0 if math.sin(2 * math.pi * freq * t) >= 0 else -1.0
            else:
                v = sum(a * math.sin(2 * math.pi * freq * m * t) for m, a in s["partials"]) / norm
            buf[first + i] += amp * env * v
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", max(-32767, min(32767, int(x * 32767)))) for x in buf))
    _CACHE[kind] = out.getvalue()
    return _CACHE[kind]
