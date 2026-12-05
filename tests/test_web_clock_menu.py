"""Run clock-menu functions from clock.html in Node with stubbed DOM and fetch."""

import json
from pathlib import Path
import shutil
import subprocess
import unittest

CLOCK_HTML = Path(__file__).parents[1] / "web/picoweb/templates/clock.html"

# Minimal DOM: elements remember children, listeners and text; ids resolve to shared elements.
DOM_STUBS = r"""
function makeElement(tag) {
    var el = {tag: tag, children: [], listeners: {}, style: {}, dataset: {}, className: '', textContent: ''};
    el.appendChild = function(child) { el.children.push(child); return child; };
    el.addEventListener = function(type, fn) { el.listeners[type] = fn; };
    el.setAttribute = function() {};
    Object.defineProperty(el, 'innerHTML', {set: function() { el.children = []; }, get: function() { return ''; }});
    return el;
}
var elementsById = {};
var document = {
    getElementById: function(id) { return elementsById[id] || (elementsById[id] = makeElement('div')); },
    createElement: makeElement
};
function labelOf(el) { return el.children.map(function(c) { return c.textContent; }).join(' '); }
"""


def _function(template: str, name: str) -> str:
    """Return the source of a nested function, up to the brace at its own indentation."""
    start = template.index("function " + name + "(")
    line_start = template.rindex("\n", 0, start) + 1
    indent = template[line_start:start]
    end = template.index("\n" + indent + "}", start) + len(indent) + 2
    return template[start:end]


@unittest.skipUnless(shutil.which("node"), "Node.js is required for browser JavaScript tests")
class TestWebClockMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = CLOCK_HTML.read_text(encoding="utf-8")

    def run_node(self, names, body):
        program = DOM_STUBS + "\n".join(_function(self.template, name) for name in names) + "\n" + body
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_side_to_move_tile_changes_backend_side_only_in_ponder(self):
        result = self.run_node(
            ("_positionSubLabel", "_applyPonderPositionSide", "renderPositionTiles"),
            r"""
var window = {_picoSystemInfo: {interaction_mode: 'normal'}};
var _positionSettings = {sideToMove: 'white', boardOrientation: 'normal', uci960: false, scannedFen: 'FEN0'};
var posts = [];
function fetch(url, options) {
    posts.push({url: url, params: Object.fromEntries(options.body)});
    return Promise.resolve({json: function() { return {success: true, fen: 'FEN' + posts.length}; }});
}
function menuKey(key) { return key; }
function _castlingSub() { return ''; }
function navigateTo() {}
function sideTile() {
    return elementsById['ovl-pos-tile-grid'].children.find(function(t) { return labelOf(t).indexOf('Side to Move') >= 0; });
}
renderPositionTiles();
sideTile().listeners.click();
var normal = {side: _positionSettings.sideToMove, posts: posts.length};
window._picoSystemInfo.interaction_mode = 'PONDER';
sideTile().listeners.click();
setTimeout(function() {
    console.log(JSON.stringify({normal: normal, side: _positionSettings.sideToMove, posts: posts,
                                fen: _positionSettings.scannedFen}));
}, 0);
""",
        )

        self.assertEqual({"side": "black", "posts": 0}, result["normal"])
        self.assertEqual("white", result["side"])
        self.assertEqual(
            [{"url": "/channel", "params": {"action": "set_position_side", "fen": "FEN0", "sideToPlay": "true"}}],
            result["posts"],
        )
        self.assertEqual("FEN1", result["fen"])

    def test_current_engine_matches_file_before_name(self):
        result = self.run_node(
            ("_isCurrentEngine",),
            r"""
var window = {};
var eng = {file: 'engines/a/stockfish', name: 'Stockfish'};
var checks = [];
checks.push(_isCurrentEngine(eng));
window._picoCurrentSettings = {engine_name: 'Stockfish'};
checks.push(_isCurrentEngine(eng));
checks.push(_isCurrentEngine({file: 'engines/a/other', name: 'Other'}));
window._picoCurrentSettings = {engine_file: 'engines/a/other', engine_name: 'Stockfish'};
checks.push(_isCurrentEngine(eng));
checks.push(_isCurrentEngine({file: 'engines/a/other', name: 'Other'}));
console.log(JSON.stringify(checks));
""",
        )

        self.assertEqual([False, True, False, False, True], result)

    def test_manufacturer_of_current_engine_is_selected_and_opens_its_level(self):
        result = self.run_node(
            ("_isCurrentEngine", "_showManufacturerList"),
            r"""
var window = {_picoCurrentSettings: {engine_file: 'mess/glasgow'}};
var _engCatDefs = [{value: 'retro', fallbackLabel: 'Retro'}];
var _engAllData = [
    {file: 'mess/mm4', category: 'retro', manufacturer: 'Mephisto'},
    {file: 'mess/glasgow', category: 'retro', manufacturer: 'Hegener'},
    {file: 'mess/other', category: 'modern', manufacturer: 'Mephisto'}
];
var opened = null;
function _engineCatLabel(def) { return def.fallbackLabel; }
function setOverlayPath() {}
function scrollSelectedMenuItem() {}
function navigateTo(fn) { fn(); }
function _showEngineList(cat, manufacturer, openCurrentLevel) { opened = [cat, manufacturer, openCurrentLevel]; }
_showManufacturerList('retro');
var buttons = elementsById['ovl-engine-list'].children;
var rows = buttons.map(function(b) { return [labelOf(b), b.className]; });
buttons[1].listeners.click();
console.log(JSON.stringify({rows: rows, opened: opened}));
""",
        )

        self.assertEqual(
            [["Mephisto", "pico-picker-item"], ["Hegener", "pico-picker-item selected"]], result["rows"]
        )
        self.assertEqual(["retro", "Hegener", True], result["opened"])

    def test_engine_category_opens_current_engine_list_without_manufacturers(self):
        result = self.run_node(
            ("openEngineCat",),
            r"""
var window = {};
var _engCurrentCat, _engAllData, _engCatDefs = [];
var opened = [];
var responses = {
    '/info?action=get_current_settings': {engine_category: 'modern', engine_manufacturer: ''},
    '/info?action=get_engines': {engines: [
        {file: 'a', category: 'modern'}, {file: 'b', category: 'retro', manufacturer: 'Mephisto'}
    ]}
};
function fetch(url) { return Promise.resolve({json: function() { return responses[url]; }}); }
function _engineCatLabel(def) { return def.fallbackLabel; }
function setOverlayPath() {}
function applyMenuText() {}
function setCurrentSetting() {}
function _showEngineList() { opened.push(['list'].concat(Array.from(arguments))); }
function _showManufacturerList(cat) { opened.push(['manufacturers', cat]); }
openEngineCat('modern');
setTimeout(function() {
    openEngineCat('retro');
    setTimeout(function() {
        responses['/info?action=get_engines'].engines.push({file: 'c', category: 'special'});
        openEngineCat('special');
        setTimeout(function() { console.log(JSON.stringify(opened)); }, 0);
    }, 0);
}, 0);
""",
        )

        self.assertEqual([["list", "modern", "", True], ["manufacturers", "retro"], ["list", "special"]], result)

    def test_current_time_control_prefers_settings_over_system_info(self):
        result = self.run_node(
            ("currentTimeControl", "tilePageForItem"),
            r"""
var window = {_picoSystemInfo: {time_control: {mode: 'blitz', value: 5}}};
var fromSystem = currentTimeControl();
window._picoCurrentSettings = {time_control: {mode: 'fischer', value: [3, 2]}};
console.log(JSON.stringify({system: fromSystem, settings: currentTimeControl(),
                            pages: [tilePageForItem(-1, 20), tilePageForItem(7, 20), tilePageForItem(8, 20),
                                    tilePageForItem(15, 20), tilePageForItem(8, 9)]}));
""",
        )

        self.assertEqual({"mode": "blitz", "value": 5}, result["system"])
        self.assertEqual({"mode": "fischer", "value": [3, 2]}, result["settings"])
        self.assertEqual([0, 0, 1, 2, 0], result["pages"])


if __name__ == "__main__":
    unittest.main()
