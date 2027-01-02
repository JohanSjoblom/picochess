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
    el.classList = {add: function() {}, remove: function() {}, toggle: function() {}};
    Object.defineProperty(el, 'innerHTML', {set: function() { el.children = []; }, get: function() { return ''; }});
    return el;
}
var elementsById = {};
var document = {
    getElementById: function(id) { return elementsById[id] || (elementsById[id] = makeElement('div')); },
    createElement: makeElement,
    querySelectorAll: function() { return []; }
};
function labelOf(el) { return el.children.map(function(c) { return c.textContent; }).join(' '); }
"""


def _block(template: str, marker: str) -> str:
    """Return the source starting at marker, up to the brace at its own indentation."""
    start = template.index(marker)
    line_start = template.rindex("\n", 0, start) + 1
    indent = template[line_start:start]
    end = template.index("\n" + indent + "}", start) + len(indent) + 2
    return template[start:end]


def _function(template: str, name: str) -> str:
    return _block(template, "function " + name + "(")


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

    def test_mode_pages_keep_remote_choices_on_second_grid(self):
        definitions = self.template.split("var _remoteModePage", 1)[1].split("function renderModeTiles", 1)[0]
        result = self.run_node(
            ("showMode", "renderModeTiles", "updateModeSubpanel"),
            "var _remoteModePage" + definitions + r"""
var window = {_picoSystemInfo: {interaction_mode: 'normal'}};
var actions = [];
function menuKey(key) { return key; }
function modeLabel(mode) { return mode; }
function normalizeTutorSettings() { return {}; }
function showSubpanel() {}
function handleSubpanelAction(action) { actions.push(action); }
function _doAnalysisReturn() { actions.push('return'); }
var grid = document.getElementById('ovl-mode-tile-grid');
function labels() { return grid.children.map(t => t.textContent || labelOf(t)); }
function click(i) { grid.children[i].listeners.click(); }
showMode();
var first = labels();
click(8);
var offline = labels();
click(1);
window.externalOpponentEnabled = true;
updateModeSubpanel();
var online = labels();
click(2);
click(0);
var back = labels();
click(8);
window._picoSystemInfo = {interaction_mode:'ponder', position_checkpoint_available:true};
updateModeSubpanel();
var analysis = labels();
showMode();
click(4);
console.log(JSON.stringify({first, offline, online, back, analysis, actions}));
""")
        first = result["first"]
        self.assertEqual(len(first), 9)
        self.assertIn("Two-Player Game", first[7])
        self.assertIn("game.next", first[8])
        self.assertEqual(first, result["back"])
        for page in ("offline", "online", "analysis"):
            tiles = result[page]
            self.assertEqual(len(tiles), 9)
            self.assertIn("game.previous", tiles[0])
            self.assertIn("Two-Player Remote", tiles[1])
            self.assertEqual(tiles[2:], (["🌍 External"] + [""] * 6) if page == "online" else [""] * 7)
        self.assertEqual(result["actions"], ["mode-remote", "mode-external", "return"])

    def test_side_to_move_controls_change_backend_side_only_in_ponder(self):
        overlay_click_handler = _block(self.template, "overlay.addEventListener('click', function(e) {") + ");"
        result = self.run_node(
            ("_positionSubLabel", "_castlingSub", "_updatePositionParamSubs", "_applyPonderPositionSide",
             "renderPositionTiles"),
            r"""
var window = {_picoSystemInfo: {interaction_mode: 'normal'}};
var _positionSettings = {sideToMove: 'white', boardOrientation: 'normal', uci960: false, scannedFen: 'FEN0',
                         castling: {wk: true, wq: true, bk: true, bq: true}};
var posts = [];
function fetch(url, options) {
    posts.push({url: url, params: Object.fromEntries(options.body)});
    return Promise.resolve({json: function() { return {success: true, fen: 'FEN' + posts.length}; }});
}
function menuKey(key) { return key; }
function navigateTo() {}
function goBack() {}
function close() {}
var overlay = makeElement('div');
"""
            + overlay_click_handler
            + r"""
function clickTile() {
    renderPositionTiles();
    elementsById['ovl-pos-tile-grid'].children.find(function(t) {
        return labelOf(t).indexOf('Side to Move') >= 0;
    }).listeners.click();
}
function clickValue(value) {
    var btn = makeElement('button');
    btn.dataset = {posParam: 'side', posValue: value};
    overlay.listeners.click({target: {closest: function(selector) {
        return selector === '#ovl-pos-value-list .pico-picker-item[data-pos-param]' ? btn : null;
    }}});
}
var updates = {};
function count(name, click) {
    var before = posts.length;
    click();
    updates[name] = {count: posts.length - before, side: _positionSettings.sideToMove};
}
count('normal tile', clickTile);
count('normal list', function() { clickValue('white'); });
window._picoSystemInfo.interaction_mode = 'PONDER';
count('ponder tile', clickTile);
count('ponder list', function() { clickValue('white'); });
setTimeout(function() {
    console.log(JSON.stringify({updates: updates, posts: posts, fen: _positionSettings.scannedFen}));
}, 0);
""",
        )

        self.assertEqual(
            {
                "normal tile": {"count": 0, "side": "black"},
                "normal list": {"count": 0, "side": "white"},
                "ponder tile": {"count": 1, "side": "black"},
                "ponder list": {"count": 1, "side": "white"},
            },
            result["updates"],
        )
        self.assertEqual(
            [
                {"url": "/channel", "params": {"action": "set_position_side", "fen": "FEN0", "sideToPlay": side}}
                for side in ("false", "true")
            ],
            result["posts"],
        )
        self.assertEqual("FEN2", result["fen"])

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
var navigationRevision = 0, _engFavoriteRevision = 0, _engAllData, _engCatDefs = [];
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
function _showLevelsOnly() {}
function _showEngineList() { opened.push(['list'].concat(Array.from(arguments))); }
function _showManufacturerList(cat) { opened.push(['manufacturers', cat]); }
openEngineCat('retro'); // superseded before either fetch resolves
navigationRevision++;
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

    LEVEL_PAGE_SETUP = r"""
var narrow = NARROW;
var window = {
    matchMedia: function(query) { return {matches: narrow && query === '(max-width: 768px)'}; },
    requestAnimationFrame: function(fn) { fn(); }
};
var _engCatDefs = [{value: 'retro', fallbackLabel: 'Retro'}];
var _engLevelPageFile = null, _engFavoriteSaving = false;
var _engAllData = [
    {file: 'mame/mm4', name: 'Mephisto MM IV', category: 'retro', levels: ['Level 1']},
    {file: 'mame/polgar', name: 'Mephisto Polgar', category: 'retro', levels: ['Level 1', 'Level 2']},
    {file: 'mame/none', name: 'No Levels', category: 'retro', levels: []}
];
var calls = [], views = [];
function _engineCatLabel(def) { return def.fallbackLabel; }
function _isCurrentEngine(eng) { return eng.file === 'mame/mm4'; }
function _drawFavoriteStar() {}
function setOverlayPath() {}
function scrollSelectedMenuItem() { calls.push('scroll to current'); }
function navigateTo(fn) { views.push(fn); fn(); }
function populateLevels(file, levels, applyWhenEmpty) { calls.push(['levels', file, applyWhenEmpty !== false]); }
var list = document.getElementById('ovl-engine-list');
list.querySelectorAll = function() { return []; };
function row(i) {
    var r = list.children[i];
    r.scrollIntoView = function() { calls.push('scroll to row ' + i); };
    return r;
}
function engineColumn() { return document.getElementById('ovl-engine-col').style.display; }
"""
    LEVEL_PAGE_FUNCTIONS = (
        "_levelsNeedOwnPage", "_showLevelsOnly", "_showLevelPage", "_enginePickerRow", "_showEngineList",
    )

    def test_levels_open_on_their_own_page_on_a_narrow_screen(self):
        result = self.run_node(
            self.LEVEL_PAGE_FUNCTIONS,
            self.LEVEL_PAGE_SETUP.replace("NARROW", "true") + r"""
_showEngineList('retro', '', true);
var opened = calls.splice(0);
row(1).children[0].listeners.click();
var page = {calls: calls.splice(0), column: engineColumn(), views: views.length,
            engine: document.getElementById('ovl-level-engine').textContent};
row(2).children[0].listeners.click();
var withoutLevels = {calls: calls.splice(0), views: views.length};
console.log(JSON.stringify({opened: opened, page: page, withoutLevels: withoutLevels}));
""",
        )

        self.assertEqual(["scroll to current"], result["opened"])
        self.assertEqual(
            {"calls": [["levels", "mame/polgar", False]], "column": "none", "views": 1, "engine": "Mephisto Polgar"},
            result["page"],
        )
        self.assertEqual({"calls": [["levels", "mame/none", True]], "views": 1}, result["withoutLevels"])

    def test_back_from_the_level_page_returns_to_the_tapped_engine(self):
        result = self.run_node(
            self.LEVEL_PAGE_FUNCTIONS,
            self.LEVEL_PAGE_SETUP.replace("NARROW", "true") + r"""
var frames = [];
window.requestAnimationFrame = function(fn) { frames.push(fn); };
_showEngineList('retro', '', true);
row(1).children[0].listeners.click();
calls = [];
_showEngineList('retro', '', true);
row(1);
frames.forEach(function(fn) { fn(); });
var back = {calls: calls.splice(0), column: engineColumn()};
_showEngineList('retro', '', true);
console.log(JSON.stringify({back: back, again: calls}));
""",
        )

        self.assertEqual({"calls": ["scroll to row 1"], "column": ""}, result["back"])
        self.assertEqual(["scroll to current"], result["again"])

    def test_levels_stay_beside_the_engines_on_a_wide_screen(self):
        result = self.run_node(
            self.LEVEL_PAGE_FUNCTIONS,
            self.LEVEL_PAGE_SETUP.replace("NARROW", "false") + r"""
_showEngineList('retro', '', true);
row(1).children[0].listeners.click();
console.log(JSON.stringify({calls: calls, column: engineColumn(), views: views.length}));
""",
        )

        self.assertEqual(
            {
                "calls": ["scroll to current", ["levels", "mame/mm4", False], ["levels", "mame/polgar", True]],
                "column": "",
                "views": 0,
            },
            result,
        )

    def test_level_page_stays_open_when_a_pending_favorite_save_completes(self):
        for tapped in ("mame/polgar", "mame/mm4"):  # another engine, and the removed engine itself
            with self.subTest(tapped=tapped):
                result = self._save_favorites_while_opening(tapped, narrow=True)

                self.assertEqual({"level": "", "levels": 1, "engines": ["mame/polgar"]}, result)

    def test_removing_the_selected_favorite_closes_its_levels_on_a_wide_screen(self):
        other = self._save_favorites_while_opening("mame/polgar", narrow=False)
        removed = self._save_favorites_while_opening("mame/mm4", narrow=False)

        self.assertEqual({"level": "", "levels": 1, "engines": ["mame/polgar"]}, other)
        self.assertEqual({"level": "none", "levels": 0, "engines": ["mame/polgar"]}, removed)

    def _save_favorites_while_opening(self, tapped, narrow):
        """Remove the active engine from Favorites and open tapped before the save response arrives."""
        return self.run_node(
            self.LEVEL_PAGE_FUNCTIONS + ("_applyFavoriteIds", "_setFavoriteSaving", "_updateFavoriteRows"),
            self.LEVEL_PAGE_SETUP.replace("NARROW", "true" if narrow else "false")
            + _block(self.template, "async function _saveFavoriteStar(")
            + "\nvar tapped = " + json.dumps(tapped) + ";"
            + r"""
var _engFavoriteIds = ['mame/mm4', 'mame/polgar'], _engFavoriteRevision = 0;
_engAllData.forEach(function(eng) { eng.profile_id = eng.file; });
_applyFavoriteIds(_engFavoriteIds);
var levelCol = document.getElementById('ovl-level-col'), levelList = document.getElementById('ovl-level-list');
populateLevels = function() {
    levelCol.style.display = '';
    levelList.innerHTML = '';
    levelList.appendChild(makeElement('button'));
};
document.getElementById('ovl-engine-cat-grid').style.display = 'none';

// The shared stubs have no classes or queries; give the engine rows the few used here.
var makePlain = makeElement;
document.createElement = function(tag) {
    var el = makePlain(tag), classes = new Set(), attributes = {};
    el.classList = {add: function(c) { classes.add(c); }, remove: function(c) { classes.delete(c); }};
    el.setAttribute = function(key, value) { attributes[key] = value; };
    el.getAttribute = function(key) { return attributes[key]; };
    el.querySelector = function() {
        return el.children.find(function(c) { return c.isSelected && c.isSelected(); }) || null;
    };
    el.isSelected = function() { return classes.has('selected'); };
    el.closest = function() { return list.children.find(function(r) { return r.children.includes(el); }); };
    el.remove = function() { list.children.splice(list.children.indexOf(el), 1); };
    return el;
};
list.querySelector = function() { return null; };
list.querySelectorAll = function(selector) {
    return list.children.map(function(r) { return r.children[selector === '.pico-engine-favorite' ? 1 : 0]; });
};
function fileOf(r) { return r.children[1].dataset.profileId; }

var answer;
function post() { return new Promise(function(resolve) { answer = resolve; }); }
(async function() {
    _showEngineList('favorites', '', true);
    var saving = _saveFavoriteStar(list.children[0].children[1]);
    list.children.find(function(r) { return fileOf(r) === tapped; }).children[0].listeners.click();
    answer({ok: true, json: function() { return {success: true, engine_favorites: ['mame/polgar']}; }});
    await saving;
    console.log(JSON.stringify({level: levelCol.style.display, levels: levelList.children.length,
                                engines: list.children.map(fileOf)}));
})();
""",
        )

    def test_favorite_save_updates_existing_star_only_on_success(self):
        result = self.run_node(
            ("_applyFavoriteIds", "_drawFavoriteStar", "_setFavoriteSaving", "_updateFavoriteRows"),
            _block(self.template, "async function _saveFavoriteStar(") + """
let _engFavoriteSaving = false, _engFavoriteIds = [], _engFavoriteRevision = 0;
let _engAllData = [{category: 'modern', profile_id: 'a'}];
const list = document.getElementById('ovl-engine-list');
list.dataset.engineCategory = 'modern';
const star = list.appendChild(makeElement('button'));
star.dataset.profileId = 'a';
star.setAttribute = (key, value) => star[key] = value;
star.getAttribute = key => star[key];
_drawFavoriteStar(star, false);
list.querySelectorAll = () => [star];
document.getElementById('ovl-engine-cat-grid').style.display = 'none';
const level = document.getElementById('ovl-level-col');
level.style.display = 'flex';
let ok = true;
function post() { return {ok, json: () => ({success: true, engine_favorites: ['a']})}; }
(async () => {
    await _saveFavoriteStar(star);
    const saved = star.textContent;
    ok = false;
    await _saveFavoriteStar(star);
    console.log(JSON.stringify([saved, star.textContent, list.children[0] === star, level.style.display,
        document.getElementById('ovl-engine-favorite-status').textContent, _engFavoriteSaving]));
})();
""",
        )
        self.assertEqual(["★", "★", True, "flex", "Could not save engine favorites", False], result)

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

    def test_time_values_open_on_the_page_of_the_active_preset(self):
        result = self.run_node(
            ("currentTimeControl", "sameTimeValue", "tilePageForItem", "showTimeValues"),
            _block(self.template, "var TIME_DATA = {")
            + r"""
var window = {_picoCurrentSettings: {time_control: {mode: 'fischer', value: [0, 5]}}};
var rendered = [];
function setOverlayPath() {}
function scrollSelectedMenuItem() {}
function renderSubTileGrid(container, items, page, selectedVal) {
    rendered.push({page: page, selected: selectedVal, label: items[selectedVal].label});
}
showTimeValues('fischer');
console.log(JSON.stringify(rendered));
""",
        )

        # 0+5 is the ninth Fischer preset, the first one on the second page.
        self.assertEqual([{"page": 1, "selected": 8, "label": "0+5"}], result)


if __name__ == "__main__":
    unittest.main()
