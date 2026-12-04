"""Fail in CI when Node.js is missing instead of silently skipping browser tests."""

import os
import shutil
import unittest


class TestWebNodeRequired(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CI"), "only enforced in CI")
    def test_node_available_in_ci(self):
        # The browser JavaScript tests skip without node; in CI that would hide them all.
        self.assertTrue(shutil.which("node"), "Node.js is missing in CI; browser JavaScript tests would be skipped")
