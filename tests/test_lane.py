"""Quick clicks must reach the program in the order they were made (app/web/js/lane.js), checked with the real file under Node."""
import shutil
import subprocess
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and cuts the internet)

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = r"""
import { laneKey, makeLane } from %r;
const inLane = makeLane();
const log = [];
const job = (name, ms, fail) => () => new Promise((res, rej) => { log.push("start " + name); setTimeout(() => { log.push("end " + name); fail ? rej(new Error(name)) : res(name); }, ms); });
const out = [];
const a = inLane("grades", job("a", 40));                     // slow first save
const b = inLane("grades", job("b", 1, true));                // fails, must not stop the next
const c = inLane("grades", job("c", 1));
const d = inLane("timetable", job("d", 1));                   // another thing: does not wait for the grades
out.push(await a); out.push(await b.catch((e) => "failed " + e.message)); out.push(await c); out.push(await d);
await new Promise((r) => setTimeout(r, 5));
const lone = await inLane("grades", async () => "again");     // the lane is free again after everything finished
const keys = [laneKey("PUT", "/api/grades?x=1"), laneKey("POST", "/api/tasks/5/update"), laneKey("PUT", "/api/tasks/5"), laneKey("POST", "/api/tasks"), laneKey("POST", "/api/ai/chat"), laneKey("POST", "/api/open"), laneKey("GET", "/api/grades"), laneKey("POST", "/api/alarms/a1/delete")];
console.log(JSON.stringify({ out, log, lone, keys }));
"""


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class TestLane(unittest.TestCase):
    def test_order_failure_and_independence(self):
        import json
        r = subprocess.run(["node", "--input-type=module", "-e", SCRIPT % (ROOT / "app/web/js/lane.js").as_uri()], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["out"], ["a", "failed b", "c", "d"])
        log = got["log"]
        self.assertEqual([x for x in log if x.split()[1] in "abc"], ["start a", "end a", "start b", "end b", "start c", "end c"])   # one after another, in the order asked
        self.assertLess(log.index("start d"), log.index("end a"))                                                      # the timetable did not wait for the grades
        self.assertEqual(got["lone"], "again")
        self.assertEqual(got["keys"], ["/api/grades", "/api/tasks/5", "/api/tasks/5", None, None, None, None, "/api/alarms/a1"])


if __name__ == "__main__":
    unittest.main()
