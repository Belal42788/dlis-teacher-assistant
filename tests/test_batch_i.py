"""Batch I: a half-received answer is a bad connection (not a crash), a lost renewal is asked once more, and a new sign-in is never kept only in memory."""
import http.client
import io
import unittest
from unittest import mock

import helpers
from app.core.cloud import Cloud
from app.core.errors import AppError
from app.server import cloud_service


class TestBadConnection(unittest.TestCase):
    def cloud(self):
        c = Cloud("https://x.supabase.co", "sb_publishable_abcdefghijklmnop", refresh_token="R1")
        c.retry_wait = 0
        return c

    def test_an_answer_cut_off_half_way_is_offline(self):
        for boom in (http.client.IncompleteRead(b"ab", 10), http.client.RemoteDisconnected("gone")):
            with mock.patch("urllib.request.urlopen", side_effect=boom):
                with self.assertRaises(AppError) as cm:
                    self.cloud()._call("GET", "/rest/v1/x")
                self.assertEqual(cm.exception.code, "cloud_offline")

    def test_a_truncated_body_is_offline(self):
        resp = mock.MagicMock(); resp.__enter__.return_value = io.BytesIO(b'{"access_to')
        with mock.patch("urllib.request.urlopen", return_value=resp):
            with self.assertRaises(AppError) as cm:
                self.cloud()._call("GET", "/rest/v1/x")
        self.assertEqual(cm.exception.code, "cloud_offline")

    def test_a_lost_renewal_is_asked_once_more_with_the_same_token(self):
        c = self.cloud(); asked = []
        def call(method, path, body=None, **kw):
            asked.append(body["refresh_token"])
            if len(asked) == 1:
                raise AppError("cloud_offline", "cut", status=502)
            return {"access_token": "AT", "refresh_token": "R2", "expires_in": 3600}
        c._call = call
        self.assertEqual(c._token(), "AT")
        self.assertEqual(asked, ["R1", "R1"])
        self.assertEqual((c.refresh, c.state), ("R2", "ok"))

    def test_two_failures_keep_the_saved_sign_in(self):
        c = self.cloud(); c._call = mock.Mock(side_effect=AppError("cloud_offline", "cut", status=502))
        with self.assertRaises(AppError):
            c._token()
        self.assertEqual((c.refresh, c.state, c._call.call_count), ("R1", "offline", 2))


class TestSessionSpare(helpers.AiCase):
    def test_a_failed_write_keeps_the_new_sign_in_in_the_data_folder(self):
        base = {"url": "https://x.supabase.co", "key": "sb_publishable_abcdefghijklmnop", "email": "a@x.com"}
        self.svc._cloud_save({**base, "refresh": "OLD"})
        self.assertEqual(self.svc._cloud_cfg()["refresh"], "OLD")
        with mock.patch.object(cloud_service, "_session_write", return_value=False):
            self.svc._cloud_save({**base, "refresh": "NEW"})
        self.assertEqual(self.svc._cloud_cfg()["refresh"], "NEW")          # not the old, refused one
        self.svc._cloud_save({**base, "refresh": "NEWER"})                   # the file works again: it is the truth and the spare goes away
        self.assertEqual(self.svc._cloud_cfg()["refresh"], "NEWER")
        self.assertNotIn("refresh", self.svc._need_store().read_json(self.svc._cloud_path(), {}))




class TestSignInAskedOnceMore(unittest.TestCase):
    def cloud(self):
        c = Cloud("https://x.supabase.co", "sb_publishable_abcdefghijklmnop")
        c.retry_wait = 0
        return c

    def test_a_sign_in_whose_answer_was_lost_is_asked_once_more(self):
        ok = mock.MagicMock(); ok.__enter__.return_value = io.BytesIO(b'{"access_token":"A","refresh_token":"R","user":{"id":"u"}}')
        with mock.patch("urllib.request.urlopen", side_effect=[TimeoutError(), ok]) as m:
            self.assertEqual(self.cloud().sign_in("a@b.c", "pw")["id"], "u")
        self.assertEqual(m.call_count, 2)

    def test_two_lost_answers_say_so_and_a_wrong_password_is_never_asked_twice(self):
        with mock.patch("urllib.request.urlopen", side_effect=[TimeoutError(), TimeoutError()]) as m:
            with self.assertRaises(AppError) as cm:
                self.cloud().sign_in("a@b.c", "pw")
        self.assertEqual((cm.exception.code, m.call_count), ("cloud_offline", 2))
        import urllib.error
        bad = urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b'{"error_description":"Invalid login credentials"}'))
        with mock.patch("urllib.request.urlopen", side_effect=[bad, bad]) as m:
            with self.assertRaises(AppError) as cm:
                self.cloud().sign_in("a@b.c", "pw")
        self.assertEqual((cm.exception.code, m.call_count), ("cloud_bad_login", 1))


if __name__ == "__main__":
    unittest.main()
