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


if __name__ == "__main__":
    unittest.main()
