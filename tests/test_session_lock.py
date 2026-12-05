"""Several copies of the program on one computer share ONE saved-sign-in file. Each rewrites the whole file from what it read, so without a lock
the last writer drops the others' entries and those programs are signed out. Real processes here, because that is where the race lives."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import helpers  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent

CHILD = r"""
import sys, tempfile, time
sys.path.insert(0, sys.argv[1])
from app.core.store import DataStore
from app.server.service import Service
import app.server.cloud_service as C
if len(sys.argv) > 4 and sys.argv[4] == "nolock":
    import contextlib
    C._session_lock = contextlib.nullcontext
who, n = sys.argv[2], int(sys.argv[3])
go = float(sys.argv[5])          # every program starts at the same moment, so they really overlap
with tempfile.TemporaryDirectory() as folder:
    svc = Service(); svc.store = DataStore(folder)
    time.sleep(max(0, go - time.time()))
    for i in range(n):
        svc._cloud_save({"url": "http://x", "key": "k", "refresh": f"{who}-{i}"})
    print(folder)
"""


def run_many(home: str, workers: int = 4, rounds: int = 150, lock: bool = True):
    env = dict(os.environ, DLIS_APP_HOME=home)
    go = time.time() + 3
    procs = [subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(ROOT), f"w{k}", str(rounds), "lock" if lock else "nolock", str(go)],
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for k in range(workers)]
    outs = [p.communicate(timeout=120) for p in procs]
    for p, (_o, e) in zip(procs, outs):
        assert p.returncode == 0, e
    return json.loads((Path(home) / "session.json").read_text(encoding="utf-8"))


class TestSessionLock(unittest.TestCase):
    def test_programs_writing_together_do_not_drop_each_others_sign_in(self):
        with tempfile.TemporaryDirectory() as home:
            got = run_many(home)
        self.assertEqual(len(got), 4)                                   # one entry per program, none lost
        self.assertEqual(sorted(v["refresh"] for v in got.values()), [f"w{k}-149" for k in range(4)])     # and each holds its newest token

    def test_the_lock_file_is_a_side_file_next_to_the_sign_in(self):
        with tempfile.TemporaryDirectory() as home:
            run_many(home, workers=1, rounds=2)
            self.assertTrue((Path(home) / "session.lock").exists())
            self.assertTrue((Path(home) / "session.json").exists())


if __name__ == "__main__":
    unittest.main()
