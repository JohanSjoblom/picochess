"""Verify footer label updates without reloading the browser page."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js is required for browser JavaScript tests")
class TestWebEboardName(unittest.TestCase):
    def test_reconnect_updates_name_and_partial_updates_preserve_it(self):
        script = (Path(__file__).parents[1] / "web/picoweb/static/js/app.js").read_text(encoding="utf-8")
        start = script.index("function updateEboardName(")
        end = script.index("\n}", start) + 2
        program = script[start:end] + """
const assert = require('node:assert/strict');
const footer = {textContent: 'DGT'};
const document = {getElementById: () => footer};
updateEboardName({eboard_name: 'Chessnut'});
assert.equal(footer.textContent, 'Chessnut');
updateEboardName({battery: '90%'});
assert.equal(footer.textContent, 'Chessnut');
updateEboardName({eboard_name: 'No e-board'});
assert.equal(footer.textContent, 'No e-board');
"""
        subprocess.run(["node", "-e", program], check=True, timeout=10)
        self.assertIn("updateEboardName(data);", script)
        self.assertIn("updateEboardName(data.msg);", script)
