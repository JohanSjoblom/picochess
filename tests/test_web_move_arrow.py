"""Check the browser's real arrow helpers and Light handler with a controlled clock."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js is required for browser JavaScript tests")
class TestWebMoveArrow(unittest.TestCase):
    def test_confirmation_and_late_lights(self):
        app = (Path(__file__).parents[1] / "web/picoweb/static/js/app.js").read_text(encoding="utf-8")
        helpers = app[app.index("function highlightBoard("):app.index("function figurinizeMove(")]
        light = app[app.index("case 'Light':"):app.index("case 'TutorMove':")]
        program = helpers + """
const assert = require('node:assert/strict');
const window = {_picoSystemInfo: {has_board: false}};
const webExploreMode = false, highlight_move = true, HIGHLIGHT_ON = true;
const currentPosition = {}, chessGameType = 0;
function Chess() { this.move = () => null; }
let shapes, lastMove, timer, now = 0;
const chessground1 = {setShapes: s => shapes = s, set: s => lastMove = s.lastMove};
const performance = {now: () => now};
function setTimeout(fn, ms) { return timer = {fn, ms}; }
function clearTimeout(id) { if (timer === id) timer = null; }
function announce(move) {
    const data = {move};
    switch ('Light') {
""" + light + """
    }
}
announce('d7d5');
now = 120;
confirmComputerMoveArrow('d7d5', true);
assert.equal(timer.ms, 280);
assert.equal(shapes[0].brush, 'yellow');
timer.fn();
announce('d7d5');
assert.deepEqual(shapes, []);
assert.deepEqual(lastMove, ['d7', 'd5']);
confirmComputerMoveArrow('g8f6', false); // reconnect snapshot
assert.deepEqual(shapes, []);
confirmComputerMoveArrow('e7e5', true); // confirmation before Light
announce('e7e5');
assert.equal(timer.ms, 400);
timer.fn();
window._picoSystemInfo.has_board = true;
announce('b8c6');
confirmComputerMoveArrow('b8c6', true);
assert.deepEqual(shapes, []);
assert.equal(timer, null);
showTutorMove('a2a3', 5);
announce('a7a6');
assert.ok(timer);
confirmComputerMoveArrow('a7a6', true);
assert.equal(timer, null);
assert.equal(shapes[0].brush, 'green');
"""
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)
