import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import AiCase   # sets the import path and blocks the real internet
from app.core import server_backup
from app.core.errors import AppError
from app.core.store import DataStore


class FakeServer:
    """The school server as the backup sees it: the two administration functions of schema.sql."""
    def __init__(self, tables, drift=None):
        self.tables = tables
        self.drift = drift or {}
        self.calls = 0

    def rpc(self, name, params=None):
        if name == "admin_backup_counts":
            self.calls += 1
            return {t: len(r) + (self.drift.get(t, 0) if self.calls > 1 else 0) for t, r in self.tables.items()}
        if name == "admin_backup_page":
            rows = self.tables[params["p_table"]]
            return rows[params["p_offset"]: params["p_offset"] + params["p_limit"]]
        raise AssertionError(name)


def sample(n=2500):
    return {"grades": [{"id": i, "score": i % 10} for i in range(n)], "messages": [{"id": 1, "body": "مرحبا"}], "classes": []}


class TestTheBackupIsProven(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.zip = Path(self.d.name) / "b.zip"

    def tearDown(self):
        self.d.cleanup()

    def test_every_table_every_page_and_the_zip_is_read_back(self):
        r = server_backup.take(FakeServer(sample()), self.zip, school="DLIS")
        self.assertEqual((r["via"], r["verified"], r["complete"], r["rows"]), ("rpc", True, True, 2501))
        self.assertEqual(r["counts"], {"grades": 2500, "messages": 1, "classes": 0})          # more than one page of 1000, an empty table, Arabic text
        with zipfile.ZipFile(self.zip) as z:
            self.assertEqual(json.loads(z.read("tables/messages.json"))[0]["body"], "مرحبا")
            self.assertEqual(json.loads(z.read("manifest.json"))["tables"]["grades"]["rows"], 2500)

    def test_a_table_that_changes_while_it_runs_is_not_called_complete(self):
        r = server_backup.take(FakeServer(sample(10), drift={"grades": 1}), self.zip)
        self.assertTrue(r["verified"])
        self.assertFalse(r["complete"])
        self.assertTrue(any("grades" in n for n in r["notes"]))

    def test_a_damaged_or_edited_backup_is_found(self):
        server_backup.take(FakeServer(sample(5)), self.zip)
        self.assertTrue(server_backup.verify(self.zip)["ok"])
        bad = Path(self.d.name) / "bad.zip"
        with zipfile.ZipFile(self.zip) as a, zipfile.ZipFile(bad, "w") as b:
            for n in a.namelist():
                data = a.read(n)
                if n == "tables/grades.json":
                    data = data.replace(b'"score": 1', b'"score": 9')           # somebody changed a mark inside the backup
                b.writestr(n, data)
        v = server_backup.verify(bad)
        self.assertFalse(v["ok"])
        self.assertTrue(any("grades" in p for p in v["problems"]))
        with self.assertRaises(AppError):
            server_backup.restore_sql(bad)                                      # a bad backup is never turned into a restore
        notzip = Path(self.d.name) / "x.zip"
        notzip.write_bytes(b"not a zip")
        self.assertFalse(server_backup.verify(notzip)["ok"])

    def test_the_restore_file_is_one_transaction_and_only_adds_unless_told(self):
        server_backup.take(FakeServer(sample(3)), self.zip)
        sql = server_backup.restore_sql(self.zip)
        self.assertTrue(sql.startswith("-- DLIS") and "begin;" in sql and sql.rstrip().endswith("commit;"))
        self.assertNotIn("truncate", sql)
        self.assertIn("on conflict do nothing", sql)
        self.assertIn("truncate", server_backup.restore_sql(self.zip, replace=True))

    def test_a_server_that_was_not_updated_is_backed_up_honestly(self):
        class Old:
            def select(self, t, q): return [{"id": 1}] if t == "students" else []
            def rpc(self, name, params=None): raise AppError("nope", "not found", status=404, http=404)
        r = server_backup.take(Old(), self.zip)
        self.assertEqual((r["via"], r["verified"], r["complete"]), ("rest", True, False))


class TestTheLocalBackup(AiCase):
    def test_a_folder_with_nothing_in_it_is_not_called_a_backup(self):
        d = tempfile.TemporaryDirectory()
        try:
            os.environ["DLIS_APP_HOME"] = tempfile.mkdtemp()
            self.svc.store = DataStore(d.name)
            with self.assertRaises(AppError) as cm:
                self.svc.backup()
            self.assertEqual(cm.exception.code, "backup_empty")
            self.svc.put_settings({"teacher_name": "T", "subject": "ICT"})
            self.svc.build_structure({"g4": ["A"]})
            r = self.svc.backup()
            self.assertGreater(r["files"], 0)
            self.assertTrue(r["verified"] and r["bytes"] > 0)
        finally:
            self.svc.wait_for_backup()
            d.cleanup()


if __name__ == "__main__":
    unittest.main()
