import io
import unittest
import wave

import helpers  # noqa: F401  (puts the app on the path)
from app.core import sounds
from app.core.errors import AppError


class TestSounds(unittest.TestCase):
    def test_every_tone_is_a_valid_short_wav(self):
        self.assertGreaterEqual(len(sounds.SOUNDS), 8)
        for k in sounds.SOUNDS:
            with wave.open(io.BytesIO(sounds.wav_bytes(k))) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth()), (1, 2))
                self.assertTrue(0.5 < w.getnframes() / w.getframerate() < 3.5, k)
        self.assertEqual(sounds.sound_id("nope"), sounds.DEFAULT)
        self.assertEqual({x["id"] for x in sounds.listing()}, set(sounds.SOUNDS))

    def test_the_choice_is_saved_and_checked(self):
        import os
        import tempfile

        from app.core.store import DataStore
        from app.server.service import Service
        home = tempfile.TemporaryDirectory(); self.addCleanup(home.cleanup)
        old = os.environ.get("DLIS_APP_HOME"); os.environ["DLIS_APP_HOME"] = home.name
        self.addCleanup(lambda: os.environ.pop("DLIS_APP_HOME", None) if old is None else os.environ.__setitem__("DLIS_APP_HOME", old))
        svc = Service(); svc.store = DataStore(home.name + "/data")
        self.assertEqual(svc.get_reminders()["sound_kind"], "bell")
        self.assertEqual(svc.put_reminders({"sound_kind": "chime"})["sound_kind"], "chime")
        with self.assertRaises(AppError):
            svc.put_reminders({"sound_kind": "../etc"})

    def _svc(self):
        import os
        import tempfile

        from app.core.store import DataStore
        from app.server.service import Service
        home = tempfile.TemporaryDirectory(); self.addCleanup(home.cleanup)
        old = os.environ.get("DLIS_APP_HOME"); os.environ["DLIS_APP_HOME"] = home.name
        self.addCleanup(lambda: os.environ.pop("DLIS_APP_HOME", None) if old is None else os.environ.__setitem__("DLIS_APP_HOME", old))
        svc = Service(); svc.store = DataStore(home.name + "/data")
        return svc

    def test_the_teacher_adds_and_removes_their_own_tone(self):
        import base64
        svc = self._svc()
        wav = sounds.wav_bytes("bell")
        up = {"filename": "My bell.wav", "data_b64": base64.b64encode(wav).decode()}
        r = svc.sound_add(up)
        self.assertEqual(r["mine"][0]["name"], "My bell")
        kind = r["added"]
        self.assertTrue(svc.sound_path(kind).is_file())
        self.assertEqual(svc.put_reminders({"sound_kind": kind})["sound_kind"], kind)
        self.assertEqual(svc.sound_data(kind)["mime"], "audio/wav")
        svc.sound_add(up)                                                   # the same file twice is one tone
        self.assertEqual(len(svc.sounds_list()["mine"]), 1)
        self.assertEqual(svc.sound_remove(kind)["mine"], [])
        self.assertEqual(svc.get_reminders()["sound_kind"], "bell")        # the tone in use is gone: back to the first one
        self.assertIsNone(svc.sound_path(kind))

    def test_only_real_small_sound_files_are_taken(self):
        import base64
        svc = self._svc()
        b64 = lambda raw: base64.b64encode(raw).decode()
        for bad in ({"filename": "a.exe", "data_b64": b64(b"MZ" + b"0" * 50)},
                    {"filename": "a.wav", "data_b64": b64(b"not a wav at all")},
                    {"filename": "a.mp3", "data_b64": b64(b"hello world, not music")},
                    {"filename": "a.wav", "data_b64": b64(b"RIFF" + b"0" * 4 + b"WAVE" + b"0" * 2_600_000)}):
            with self.assertRaises(AppError):
                svc.sound_add(bad)
        with self.assertRaises(AppError):
            svc.put_reminders({"sound_kind": "my:0123456789"})
        for i in range(10):
            svc.sound_add({"filename": f"s{i}.mp3", "data_b64": b64(b"ID3" + bytes([i]) * 40)})
        with self.assertRaises(AppError):
            svc.sound_add({"filename": "s11.mp3", "data_b64": b64(b"ID3" + b"z" * 40)})


if __name__ == "__main__":
    unittest.main()
