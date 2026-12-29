"""Egypt's summer clock is the teacher's choice, and the greeting uses the title the teacher picked."""
import unittest
import helpers


class TestSummerTime(helpers.AiCase):
    def stamp(self, mode, day):
        self.svc.put_settings({"summer_time": mode})
        return self.svc._stamp(day)

    def test_the_teacher_chooses(self):
        self.assertTrue(self.stamp("off", "2026-07-15").endswith("+02:00"))
        self.assertTrue(self.stamp("on", "2026-12-15").endswith("+03:00"))
        self.assertTrue(self.stamp("auto", "2026-12-15").endswith("+02:00"))
        self.assertTrue(self.stamp("auto", "2026-07-15").endswith(("+03:00", "+02:00")))     # follows the time-zone rules (or the winter offset when this computer has no zone data)

    def test_default_is_automatic_and_junk_is_ignored(self):
        self.assertEqual(self.svc.get_settings()["summer_time"], "auto")
        self.svc.put_settings({"summer_time": "nonsense"})
        self.assertEqual(self.svc.get_settings()["summer_time"], "auto")


class TestTitle(helpers.AiCase):
    def test_only_mr_or_ms_is_kept(self):
        self.assertEqual(self.svc.get_settings()["title"], "")
        self.assertEqual(self.svc.put_settings({"title": "ms"})["title"], "ms")
        self.assertEqual(self.svc.put_settings({"title": "dr"})["title"], "")


if __name__ == "__main__":
    unittest.main()
