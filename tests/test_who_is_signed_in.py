"""A failed user lookup never returns somebody else's profile."""
from unittest import mock
from helpers import AiCase
from app.core.cloud import Cloud
from app.core.errors import AppError


class TestWhoIsSignedIn(AiCase):
    def test_a_failed_user_lookup_never_returns_somebody_elses_profile(self):
        calls = []

        def call(self, method, path, body=None, token=None, **kw):
            calls.append(path)
            if path.startswith("/auth/v1/user"):
                raise AppError("cloud_offline", "no")
            return [{"role": "admin", "full_name": "Somebody else"}]          # what an administrator's unfiltered profile list starts with
        with mock.patch.object(Cloud, "_call", call), mock.patch.object(Cloud, "_token", lambda self: "T"):
            with self.assertRaises(AppError):
                Cloud("http://x", "k", "r").role()
        self.assertFalse([p for p in calls if "profiles" in p])
