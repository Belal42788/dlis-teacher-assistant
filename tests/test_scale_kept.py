"""A published class keeps the grade labels it was published under: changing the school's scale later does not relabel what the families were told (R4),
and saving a new scale answers with the new one (M18)."""
from unittest import mock

from helpers import AiCase
from app.core.errors import AppError
from test_results_publishing import AdminServer

OLD = [{"min": 85, "ar": "ممتاز", "en": "Excellent"}, {"min": 0, "ar": "ضعيف", "en": "Weak"}]
NEW = [{"min": 90, "ar": "ممتاز", "en": "Excellent"}, {"min": 60, "ar": "جيد", "en": "Good"}, {"min": 0, "ar": "ضعيف", "en": "Weak"}]


class ScaleServer(AdminServer):
    def __init__(self, old_server=False):
        super().__init__()
        self.settings = [{"key": "grade_scale", "value": OLD}]
        self.old_server = old_server                                   # a school server that has not got the scale column yet
        self.ctt = [r for r in self.ctt if r["subject"] != "Science"]

    def select(self, table, q):
        if table == "school_settings":
            return [dict(r) for r in self.settings if "key=eq.grade_scale" in q]
        if table == "results_release" and "scale" in q and self.old_server:
            raise AppError("cloud_error", "column results_release.scale does not exist", status=502, http=400)
        return super().select(table, q)

    def upsert(self, table, rows, on=""):
        if table == "school_settings":
            for r in rows:
                self.settings[:] = [x for x in self.settings if x["key"] != r["key"]] + [dict(r)]
            return None
        if table == "results_release" and self.old_server and any("scale" in r for r in rows):
            raise AppError("cloud_error", "column scale does not exist", status=502, http=400)
        if table == "results_release":                                 # like the real server: a row that exists keeps the columns this write does not carry
            for r in rows:
                old = next((x for x in self.release if x["class_id"] == r["class_id"] and x["trimester"] == r["trimester"]), None)
                if old:
                    old.update(r)
                else:
                    self.release.append({"released_at": "2026-12-05T00:00:00Z", **r})
            return None
        return super().upsert(table, rows, on)


class TestScaleKept(AiCase):
    def run_as(self, srv, fn, role="admin"):
        cfg = {"role": role, "url": "http://x", "key": "k", "refresh": "r"}
        with mock.patch.object(self.svc, "_cloud_cfg", return_value=cfg), mock.patch.object(self.svc, "_cloud_client", return_value=srv):
            return fn()

    def _release(self, srv):
        return self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": True}))

    def test_the_labels_at_the_time_of_publishing_stay_with_the_class(self):
        srv = ScaleServer()
        self._release(srv)
        self.assertEqual(srv.release[0]["scale"], OLD)
        out = self.run_as(srv, lambda: self.svc.results_scale_put({"scale": NEW}))
        self.assertEqual([r["min"] for r in out["scale"]], [90, 60, 0])                          # M18: the save answers with the scale it just saved
        o = self.run_as(srv, lambda: self.svc.results_admin_overview("g4-a", 0))
        self.assertEqual(([r["min"] for r in o["scale"]], [r["min"] for r in o["published_scale"]], o["scale_differs"]), ([90, 60, 0], [85, 0], True))
        self.assertEqual(srv.release[0]["scale"], OLD)

    def test_publishing_again_does_not_change_what_was_published(self):
        srv = ScaleServer()
        self._release(srv)
        self.run_as(srv, lambda: self.svc.results_scale_put({"scale": NEW}))
        self._release(srv)                                                                          # (a second press of "publish")
        self.assertEqual(srv.release[0]["scale"], OLD)
        self.run_as(srv, lambda: self.svc.results_release({"class_id": "g4-a", "trimester": 0, "release": False}))      # taken back: the next publishing uses the labels of that day
        self._release(srv)
        self.assertEqual(srv.release[0]["scale"], NEW)
        o = self.run_as(srv, lambda: self.svc.results_admin_overview("g4-a", 0))
        self.assertFalse(o["scale_differs"])

    def test_a_class_not_published_yet_has_no_kept_labels(self):
        srv = ScaleServer()
        o = self.run_as(srv, lambda: self.svc.results_admin_overview("g4-a", 0))
        self.assertEqual((o["published_scale"], o["scale_differs"]), (None, False))

    def test_the_certificates_use_the_published_labels(self):
        srv = ScaleServer()
        self._release(srv)
        self.run_as(srv, lambda: self.svc.results_scale_put({"scale": NEW}))
        seen = []
        import app.server.results_admin_service as mod
        real = mod.RC.build
        with mock.patch.object(mod.RC, "build", side_effect=lambda **kw: (seen.append(kw["scale"]), real(**kw))[1]):
            self.run_as(srv, lambda: self.svc.results_certificates({"class_id": "g4-a", "trimester": 0, "lang": "en"}))
        self.assertEqual([r["min"] for r in seen[0]], [85, 0])

    def test_a_server_without_the_column_still_publishes(self):
        srv = ScaleServer(old_server=True)
        o = self._release(srv)
        self.assertTrue(o["released"])
        self.assertNotIn("scale", srv.release[0])
        self.assertIsNone(o["published_scale"])
        self.assertFalse(o["scale_differs"])
