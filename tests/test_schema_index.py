"""The list at the top of server_setup/schema.sql tells the truth: every part has its line  -- ==== title  and appears in the list, in the same order, once."""
import re
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets the import path and cuts the internet)

SCHEMA = Path(__file__).resolve().parent.parent / "server_setup" / "schema.sql"


class TestSchemaIndex(unittest.TestCase):
    lines = SCHEMA.read_text(encoding="utf-8").splitlines()

    def parts(self):
        return [m.group(1).strip() for x in self.lines if (m := re.match(r"-- ={10,} (\S.*)$", x))]

    def head(self):
        first = next(i for i, x in enumerate(self.lines) if re.match(r"-- ={10,} \S", x))
        return self.lines[:first]

    def listed(self):
        return [m.group(2).strip() for x in self.head() if (m := re.match(r"--\s+(\d+)\. (.+)$", x))]

    def test_the_list_matches_the_parts(self):
        self.assertGreaterEqual(len(self.parts()), 25)
        self.assertEqual(self.listed(), self.parts())

    def test_numbers_run_one_two_three_and_no_part_is_named_twice(self):
        nums = [int(m.group(1)) for x in self.head() if (m := re.match(r"--\s+(\d+)\. ", x))]
        self.assertEqual(nums, list(range(1, len(nums) + 1)))
        self.assertEqual(len(set(self.parts())), len(self.parts()))

    def test_every_statement_comes_after_the_first_part_line(self):
        self.assertEqual([x for x in self.head() if x.strip() and not x.startswith("--")], [])      # the top is the list only


if __name__ == "__main__":
    unittest.main()
