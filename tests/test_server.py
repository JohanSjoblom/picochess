import ast
import base64
import json
import asyncio
import re
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

import chess
import tornado.web
from configobj import ConfigObj

import picotutor_constants as picotutor_c
from dgt.api import DgtApi, Event, EventApi, Message
from dgt.translate import DgtTranslate
from dgt.util import EBoard as EBoardType
from dgt.util import GameResult, Mode, PicoCoach, PlayMode, TimeMode
from server import (
    ChannelHandler,
    EventHandler,
    RetroClockHandler,
    ServerRequestHandler,
    WebDisplay,
    OBOOKSRV_BOOK_FILE,
    OBOOKSRV_BOOK_LABEL,
    _apply_web_analysis_state,
    _build_scanned_setup_board,
    _cached_setup_position_fen,
    _channel_action_requires_remote_auth,
    _is_cross_origin_request,
    _clock_event,
    _clock_menu_active,
    _coach_event_value,
    _coach_setting,
    _bounded_tutor_choice,
    _bounded_tutor_threads,
    _tutor_settings_from_shared,
    _board_from_web_pgn_prefix,
    _configured_engine_book_file,
    _current_engine_menu_settings,
    _display_text_from_label,
    _engine_book_choices,
    _engine_change_events,
    _current_engine_metadata,
    _engine_menu_labels,
    _engine_menu_payload,
    _get_ini_path,
    _get_picochess_config,
    _apply_engine_menu_sort,
    _mode_text,
    mame_set_position_is_engine_turn,
    clear_preserved_mame_history,
    mame_history_will_be_rebased,
    _orient_scanned_board_fen,
    publish_preserved_mame_history,
    _retag_setup_position_side,
    _require_auth_if_remote,
    _resolve_web_theme,
    _select_engine_book,
    _select_web_book,
    _supports_linux_host_integration,
    _time_control_text,
    _web_time_control_settings,
    _update_web_book_selection,
    _validate_setup_position_fen,
    _web_book_choices,
)
from timecontrol import TimeControl
from uci.engine_provider import EngineProvider
from utilities import version as pico_version


class TestSettingsTemplate(unittest.TestCase):
    def test_engine_info_shows_current_elo_and_level(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        self.assertIn("var engineElo = settings.engine_elo", template)
        self.assertIn("var engineLevel = settings.engine_level", template)
        self.assertIn("[menuKey('game.elo'), engineElo]", template)
        self.assertIn("[menuKey('engine.level'), engineLevel]", template)

    def test_beep_config_uses_valid_ini_values(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/settings.html").read_text(encoding="utf-8")

        self.assertIn('return ["none", "some", "all", "sample"];', template)
        self.assertNotIn('return ["none", "Never", "Sometimes", "Always", "Sample"];', template)

    def test_clock_template_exposes_clock_dependent_theme_preferences(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        self.assertIn("var currentThemeSetting = {% raw theme_setting_json %};", template)
        self.assertIn("['🕘 Time',  'time']", template)
        self.assertIn("if (val === 'auto' || val === 'time')", template)

    def test_wayland_kiosk_hides_labwc_cursor(self):
        root = Path(__file__).parents[1]
        template = (root / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")
        kiosk_script = (root / "kiosk.sh").read_text(encoding="utf-8")
        installer = (root / "install-kiosk.sh").read_text(encoding="utf-8")

        self.assertIn("ydotool key 56:1 125:1 35:1 35:0 125:0 56:0", kiosk_script)
        self.assertIn('YDOTOOL_SOCKET="$YDOTOOL_SOCKET" ydotool', kiosk_script)
        self.assertIn("Unable to hide Wayland cursor with ydotool", kiosk_script)
        self.assertIn("hide_wayland_cursor", kiosk_script)
        self.assertIn('action name="HideCursor"', installer)
        self.assertIn('key="A-W-h"', installer)
        self.assertIn("cp /etc/xdg/labwc/rc.xml", installer)
        self.assertIn("no labwc configuration found", installer)
        self.assertNotIn("pico-kiosk", template)

    def test_game_settings_are_persistent_toggles(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        self.assertIn("'continue_game'", template)
        self.assertIn("'alt_move'", template)
        self.assertIn("'display&ponder=8'", template)
        self.assertIn("'&enabled=' + (enabled ? 'true' : 'false')", template)

    def test_position_scan_status_uses_menu_translations(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        for key in (
            "position.scanning",
            "common.please_wait",
            "position.invalid",
            "position.invalid_position",
            "position.check_board_retry",
            "position.scan_failed",
            "position.check_connection",
        ):
            with self.subTest(key=key):
                self.assertIn(f"menuKey('{key}')", template)

        self.assertNotIn("Invalid position</strong>", template)
        self.assertNotIn("'⚠ Invalid'", template)

    def test_dynamic_menu_labels_with_icons_are_translated(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        self.assertIn("var translatedTrimmed = menuText(trimmed);", template)
        self.assertIn("if (!trimmed) continue;", template)
        self.assertIn("source.replace(trimmed, translatedTrimmed)", template)
        self.assertNotIn("if (!trimmed || !menuTextMap[trimmed]) continue;", template)

    def test_retro_clock_preserves_clock_menu_when_returning(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/retro_clock.html").read_text(encoding="utf-8")

        self.assertIn("backButton.addEventListener('click', () => window.location.assign('/'))", template)
        self.assertNotIn("clock_menu_exit", template)

    def test_clock_only_menu_offers_all_three_displays(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")

        for label, value in (
            ("Retro touch display", "retro"),
            ("DGT 3000 Original", "original"),
            ("DGT 3000 Limited Edition", "limited"),
        ):
            self.assertIn(f"['{label}', '{value}']", template)
        self.assertIn("showDisplayCat(cat.key)", template)
        self.assertIn("val === 'retro' ? '/clock' : '/clock?artwork=' + val", template)

    def test_clock_only_artwork_is_validated_and_renders(self):
        from tornado.template import Loader

        root = Path(__file__).parents[1]
        loader = Loader(str(root))
        clock_template = loader.load("web/picoweb/templates/retro_clock.html")
        for requested, selected in (("original", "original"), ("limited", "limited"), ("unknown", "")):
            with self.subTest(requested=requested):
                handler = Mock()
                handler.get_query_argument.return_value = requested
                RetroClockHandler.get(handler)
                handler.render.assert_called_once_with(
                    "web/picoweb/templates/retro_clock.html", theme=handler.theme, artwork=selected
                )
                rendered = clock_template.generate(theme="dark", artwork=selected).decode("utf-8")
                if selected:
                    self.assertIn(f"/static/img/dgt3000-{selected}.webp", rendered)
                    self.assertIn('id="photo-rocker"', rendered)
                    self.assertIn("bindClockPhotoRocker", rendered)
                else:
                    self.assertIn('id="lever"', rendered)
                    self.assertNotIn("clock-photo.js", rendered)

    def test_normal_web_clock_exposes_contextual_menu_back_button(self):
        template = (Path(__file__).parents[1] / "web/picoweb/templates/clock.html").read_text(encoding="utf-8")
        script = (Path(__file__).parents[1] / "web/picoweb/static/js/app.js").read_text(encoding="utf-8")
        stylesheet = (Path(__file__).parents[1] / "web/picoweb/static/css/base.css").read_text(encoding="utf-8")

        self.assertIn('id="clockMenuBackBtn"', template)
        self.assertLess(template.index('id="clockSwitchSidesBtn"'), template.index('id="clockMenuBackBtn"'))
        self.assertLess(template.index('id="clockMenuBackBtn"'), template.index('id="clockEvalBtn"'))
        self.assertLess(template.index('id="clockHintBtn"'), template.index('id="clockMenuForwardBtn"'))
        self.assertIn("$('#clockMenuBackBtn').on('click', clockButton0);", script)
        self.assertIn("$('#clockMenuForwardBtn').on('click', clockButton4);", script)
        self.assertIn("action: 'get_clock_menu_state'", script)

        self.assertIn("setClockMenuActive(Boolean(data.menu_active))", script)
        self.assertIn("switchSidesButton.hidden = active", script)
        self.assertIn("backButton.hidden = !active", script)
        self.assertIn("evaluationIcon.classList.toggle('fa-minus', active)", script)
        self.assertIn("hintIcon.classList.toggle('fa-plus', active)", script)
        self.assertIn("forwardIcon.classList.toggle('fa-bars', !active)", script)
        self.assertIn("forwardIcon.classList.toggle('fa-chevron-right', active)", script)
        self.assertIn("$('#clockEvalBtn').on('click', clockShowEvaluation);", script)
        self.assertIn("$('#clockHintBtn').on('click', clockShowHint);", script)
        self.assertIn("(min-width: 769px) and (max-width: 1100px) and (orientation: landscape)", stylesheet)
        self.assertIn("grid-template-columns: 0.75rem minmax(0, 1fr) auto", stylesheet)
        self.assertIn("(max-height: 520px) and (orientation: landscape)", stylesheet)
        self.assertIn("transform: translateX(-1.5rem)", stylesheet)

    def test_first_move_button_is_plain_navigation(self):
        root = Path(__file__).parents[1]
        script = (root / "web/picoweb/static/js/app.js").read_text()
        template = (root / "web/picoweb/templates/clock.html").read_text()
        self.assertNotIn("preservedMameHistory", script)
        self.assertIn("$('#startBtn').on('click', goToStart)", script)
        # Any version works; pinning one made every release edit this test.
        self.assertRegex(template, r'app\.js\?v=\d+')
        self.assertRegex(template, r'base\.css\?v=\d+')
        self.assertIn("ws.onopen = function ()", script)
        self.assertIn("getAllInfo();\n                stopAnalysisClock();", script)

    def test_eboard_disconnect_status_is_red(self):
        root = Path(__file__).parents[1]
        script = (root / "web/picoweb/static/js/app.js").read_text(encoding="utf-8")
        stylesheet = (root / "web/picoweb/static/css/base.css").read_text(encoding="utf-8")

        self.assertIn("dgtEl.classList.add('footer-disconnected')", script)
        self.assertIn("dgtEl.classList.remove('footer-disconnected')", script)
        self.assertIn("#picoFooterDgt.footer-disconnected::before", stylesheet)
        self.assertIn("color: #dc3545", stylesheet)


class TestWebThemeResolution(unittest.IsolatedAsyncioTestCase):
    async def test_auto_theme_is_recalculated_for_each_page_load(self):
        resolver = Mock()
        resolver.needs_location_lookup.return_value = False
        resolver.resolve.side_effect = ["light", "dark"]

        self.assertEqual("light", await _resolve_web_theme("auto", "dark", resolver))
        self.assertEqual("dark", await _resolve_web_theme("auto", "dark", resolver))
        self.assertEqual(2, resolver.resolve.call_count)


class TestServerEventHandler(unittest.TestCase):
    class Client:
        def __init__(self, shared):
            self.shared = shared
            self.messages = []
            self.request = type("Request", (), {"remote_ip": "127.0.0.1"})()

        def real_ip(self):
            return self.request.remote_ip

        def write_message(self, message):
            self.messages.append(message)

    def test_open_sends_current_headers_after_cached_board_state(self):
        cached = {
            "event": "Game",
            "pgn": '[White "User"]\n[Black "Old Engine"]',
            "fen": chess.STARTING_FEN,
        }
        headers = {"White": "User", "Black": "New Engine", "Result": "*"}
        client = self.Client({"last_dgt_move_msg": cached, "headers": headers})

        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)

        self.assertEqual(cached, client.messages[0])
        self.assertEqual({"event": "Header", "headers": headers}, client.messages[1])

    def test_open_sends_no_header_event_before_there_are_headers(self):
        client = self.Client({"headers": {}})

        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)

        self.assertNotIn("Header", [message.get("event") for message in client.messages])

    def test_open_does_not_send_separate_history_snapshot(self):
        snapshot = {
            "event": "MameHistory",
            "pgn": '[Result "*"]\n\n1. e4 *',
            "fen": chess.Board().fen(),
            "reason": "engine_recovery",
        }
        client = self.Client({"preserved_mame_history": snapshot})

        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)

        self.assertNotIn(snapshot, client.messages)

    def test_open_does_not_send_legacy_history_clear(self):
        client = self.Client({})

        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)

        self.assertEqual([], client.messages)

    def test_open_preserves_result_tag_on_cached_clock(self):
        shared = {}
        _clock_event(shared, "Checkmate", game_result=True)
        client = self.Client(shared)
        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)
        clock = next(msg for msg in client.messages if msg["event"] == "Clock")
        self.assertTrue(clock["game_result"])
        self.assertEqual("Checkmate", clock["msg"])

    def test_open_restores_clock_and_eboard_status(self):
        shared = {
            "clock_text": "Texel 1.11",
            "clock_running": True,
            "eboard_status": {"event": "Status", "eboard": "connected"},
        }
        client = self.Client(shared)

        with patch.object(EventHandler, "clients", set()), patch("server.client_ips", []):
            EventHandler.open(client)

        self.assertIn(
            {
                "event": "Clock",
                "msg": "Texel 1.11",
                "running": True,
                "menu_active": False,
            },
            client.messages,
        )
        self.assertIn({"event": "Status", "eboard": "connected"}, client.messages)


class TestMameHistoryPreservation(unittest.TestCase):
    def test_rebase_requires_pos_only_mame(self):
        shared = {
            "system_info": {
                "is_mame": True,
                "mame_capabilities": {"position": True, "edit": False, "info": False},
            }
        }

        self.assertTrue(mame_history_will_be_rebased(shared))

        shared["system_info"]["mame_capabilities"]["edit"] = True
        self.assertFalse(mame_history_will_be_rebased(shared))

        shared["system_info"]["mame_capabilities"]["edit"] = False
        shared["system_info"]["is_mame"] = False
        self.assertFalse(mame_history_will_be_rebased(shared))

    @patch("server.EventHandler.write_to_clients")
    def test_preservation_is_server_owned(self, write_to_clients):
        shared = {}

        published = publish_preserved_mame_history(
            shared,
            '[SetUp "1"]\n[FEN "8/8/8/8/8/8/8/K6k w - - 0 1"]\n\n*',
            "8/8/8/8/8/8/8/K6k w - - 0 1",
            "read_game",
        )

        self.assertTrue(published)
        self.assertIn("scope", shared["preserved_mame_history"])
        self.assertEqual("read_game", shared["preserved_mame_history"]["reason"])
        write_to_clients.assert_not_called()

    @patch("server.EventHandler.write_to_clients")
    def test_clear_discards_server_snapshot(self, write_to_clients):
        shared = {"preserved_mame_history": {"event": "MameHistory", "pgn": "old"}}

        removed = clear_preserved_mame_history(shared)

        self.assertTrue(removed)
        self.assertNotIn("preserved_mame_history", shared)
        write_to_clients.assert_not_called()


class TestMameSetPositionTurnGuard(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def shared(turn="b", play_mode="user_white", **system_overrides):
        system_info = {
            "is_mame": True,
            "interaction_mode": "normal",
            "play_mode": play_mode,
            "pending_engine_move": False,
        }
        system_info.update(system_overrides)
        return {
            "system_info": system_info,
            "last_dgt_move_msg": {
                "fen": f"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR {turn} KQkq - 0 1"
            },
        }

    def test_guard_uses_live_side_to_move_and_user_color(self):
        self.assertTrue(mame_set_position_is_engine_turn(self.shared()))
        self.assertFalse(mame_set_position_is_engine_turn(self.shared(turn="w")))
        self.assertTrue(
            mame_set_position_is_engine_turn(self.shared(turn="w", play_mode="user_black"))
        )
        self.assertFalse(
            mame_set_position_is_engine_turn(self.shared(turn="b", play_mode="user_black"))
        )

    def test_guard_is_limited_to_mame_playing_modes(self):
        self.assertFalse(mame_set_position_is_engine_turn(self.shared(is_mame=False)))
        self.assertFalse(mame_set_position_is_engine_turn(self.shared(interaction_mode="ponder")))
        shared = self.shared()
        shared["last_dgt_move_msg"]["fen"] = "not a fen"
        self.assertFalse(mame_set_position_is_engine_turn(shared))

    async def test_rejected_set_position_requests_current_engine_move(self):
        handler = Mock()
        handler.shared = self.shared()
        handler.get_argument.return_value = "set_position"

        with patch("server.Observable.fire", new_callable=AsyncMock) as fire:
            await ChannelHandler.post(handler)

        fire.assert_awaited_once()
        self.assertEqual(EventApi.PAUSE_RESUME, repr(fire.await_args.args[0]))
        handler.set_status.assert_called_once_with(409)
        handler.write.assert_called_once_with(
            {"success": False, "error": "Set Pos is only for your turn"}
        )

    async def test_pending_engine_move_is_rejected_without_requesting_alternative(self):
        handler = Mock()
        handler.shared = self.shared(pending_engine_move=True)
        handler.get_argument.return_value = "set_position"

        with patch("server.Observable.fire", new_callable=AsyncMock) as fire:
            await ChannelHandler.post(handler)

        fire.assert_not_awaited()
        handler.set_status.assert_called_once_with(409)
        handler.write.assert_called_once_with(
            {"success": False, "error": "Set Pos is only for your turn"}
        )

    async def test_root_set_position_defers_history_change_until_backend_accepts(self):
        root_fen = "8/8/8/8/8/8/4K3/7k w - - 0 1"
        root_pgn = f'[SetUp "1"]\n[FEN "{root_fen}"]\n[Result "*"]\n\n*'
        handler = Mock()
        handler.shared = self.shared(
            turn="w",
            mame_capabilities={"position": True, "edit": False},
        )
        arguments = {
            "action": "set_position",
            "fen": root_fen,
            "pgn": root_pgn,
            "preserved_pgn": "",
            "uci960": "false",
        }
        handler.get_argument.side_effect = lambda name, default=None: arguments.get(name, default)

        with (
            patch("server.clear_preserved_mame_history") as clear_history,
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)

        clear_history.assert_not_called()
        fire.assert_awaited_once()
        handler.write.assert_called_once_with(
            {"success": True, "fen": root_fen, "uci960": False}
        )

    async def test_variant_set_position_rejects_history_the_variant_board_cannot_replay(self):
        # Legal in standard chess, but in atomic the pawn explodes on 2. exd5, so 3. d6 has no pawn
        board = chess.Board()
        for san in ("e4", "d5", "exd5", "Nf6", "d6"):
            board.push_san(san)
        arguments = {
            "action": "set_position",
            "fen": board.fen(),
            "pgn": str(chess.pgn.Game.from_board(board)),
            "uci960": "false",
        }
        for variant, accepted in (("atomic", False), ("chess", True)):
            with self.subTest(variant=variant):
                handler = Mock()
                handler.shared = self.shared(turn="w", is_mame=False)
                handler.shared["variant"] = variant
                handler.get_argument.side_effect = lambda name, default=None: arguments.get(name, default)

                with patch("server.Observable.fire", new_callable=AsyncMock) as fire:
                    await ChannelHandler.post(handler)

                if accepted:
                    fire.assert_awaited_once()
                    handler.set_status.assert_not_called()
                else:
                    fire.assert_not_awaited()
                    handler.set_status.assert_called_once_with(400)
                    handler.write.assert_called_once_with({"error": "Move 3. d6 is illegal in atomic"})


class TestServerDisplayTextHelpers(unittest.TestCase):
    def setUp(self):
        self.translate = DgtTranslate("none", 0, "en", "version")

    def assert_display_text(self, text):
        self.assertEqual(DgtApi.DISPLAY_TEXT, repr(text))
        self.assertTrue(hasattr(text, "devs"))
        self.assertTrue(hasattr(text, "large_text"))

    def test_mode_text_uses_typed_display_text(self):
        text = _mode_text(Mode.PGNREPLAY, self.translate)
        self.assert_display_text(text)

    def test_mode_text_fallback_still_uses_typed_display_text(self):
        text = _mode_text(Mode.PONDER, None)
        self.assert_display_text(text)
        self.assertEqual("Analysis", text.large_text)

    def test_mode_text_fallback_uses_playing_mode_labels(self):
        expected = {
            Mode.BRAIN: "Ponder On",
            Mode.ANALYSIS: "Move Hint",
            Mode.KIBITZ: "Eval.Score",
            Mode.PONDER: "Analysis",
        }
        for mode, label in expected.items():
            with self.subTest(mode=mode):
                text = _mode_text(mode, None)
                self.assert_display_text(text)
                self.assertEqual(label, text.large_text)

    def test_time_control_text_uses_typed_display_text(self):
        tc_init = {
            "mode": TimeMode.FISCHER,
            "fixed": 0,
            "blitz": 5,
            "fischer": 3,
            "moves_to_go": 0,
            "blitz2": 0,
            "depth": 0,
            "node": 0,
            "internal_time": None,
        }
        text = _time_control_text(tc_init, self.translate)
        self.assert_display_text(text)

    def test_display_text_from_label_creates_typed_display_text(self):
        text = _display_text_from_label("PGN Replay")
        self.assert_display_text(text)
        self.assertEqual("PGN Replay", text.web_text)

    def test_web_time_control_settings_are_json_safe_and_picker_exact(self):
        cases = [
            ({"mode": TimeMode.FIXED, "fixed": 10}, {"mode": "fixed", "value": 10}),
            ({"mode": TimeMode.BLITZ, "blitz": 5}, {"mode": "blitz", "value": 5}),
            (
                {"mode": TimeMode.FISCHER, "blitz": 5, "fischer": 3},
                {"mode": "fischer", "value": [5, 3]},
            ),
            (
                {"mode": TimeMode.FISCHER, "moves_to_go": 40, "blitz": 90, "blitz2": 60, "fischer": 30},
                {"mode": "tournament", "value": "40 90 60 30"},
            ),
            ({"mode": TimeMode.FIXED, "depth": 15}, {"mode": "depth", "value": 15}),
            ({"mode": TimeMode.FIXED, "node": 250}, {"mode": "nodes", "value": 250}),
        ]
        for tc_init, expected in cases:
            with self.subTest(expected=expected):
                result = _web_time_control_settings(tc_init)
                self.assertEqual(expected, result)
                json.dumps(result)


class TestEngineMenuHelpers(unittest.TestCase):
    def setUp(self):
        self.original_modern = EngineProvider.modern_engines
        self.original_retro = EngineProvider.retro_engines
        self.original_favorites = EngineProvider.favorite_engines
        self.original_starred = EngineProvider.starred_engines
        self.original_starred_ids = EngineProvider.starred_profile_ids
        self.original_sort = EngineProvider.engine_menu_sort
        EngineProvider.modern_engines = [
            {"profile_id": "modern", "name": "Modern", "file": "modern", "level_dict": {}}
        ]
        EngineProvider.favorite_engines = [
            {"profile_id": "special", "name": "Special", "file": "special", "level_dict": {}}
        ]
        EngineProvider.starred_engines = []
        EngineProvider.starred_profile_ids = []

    def tearDown(self):
        EngineProvider.modern_engines = self.original_modern
        EngineProvider.retro_engines = self.original_retro
        EngineProvider.favorite_engines = self.original_favorites
        EngineProvider.starred_engines = self.original_starred
        EngineProvider.starred_profile_ids = self.original_starred_ids
        EngineProvider.engine_menu_sort = self.original_sort

    def test_payload_uses_grouped_presentation_order_and_original_files(self):
        EngineProvider.retro_engines = [
            {"name": "Zulu", "file": "retro-0", "level_dict": {}, "manufacturer": "Novag"},
            {"name": "Beta", "file": "retro-1", "level_dict": {}, "manufacturer": "Mephisto"},
            {"name": "Alpha", "file": "retro-2", "level_dict": {}, "manufacturer": "Novag"},
        ]
        EngineProvider.set_engine_menu_sort("manufacturer")

        payload = _engine_menu_payload()
        retro = [entry for entry in payload["engines"] if entry["category"] == "retro"]

        self.assertEqual("manufacturer", payload["engine_menu_sort"])
        self.assertEqual(["retro-1", "retro-2", "retro-0"], [entry["file"] for entry in retro])
        self.assertEqual(["Mephisto", "Novag", "Novag"], [entry["manufacturer"] for entry in retro])

    def test_payload_keeps_legacy_retro_entries_flat(self):
        EngineProvider.retro_engines = [
            {"name": "Zulu", "file": "retro-0", "level_dict": {}},
            {"name": "Alpha", "file": "retro-1", "level_dict": {}},
        ]
        EngineProvider.set_engine_menu_sort("engine")

        payload = _engine_menu_payload()
        retro = [entry for entry in payload["engines"] if entry["category"] == "retro"]

        self.assertEqual(["retro-1", "retro-0"], [entry["file"] for entry in retro])
        self.assertEqual("", retro[0]["manufacturer"])

    def test_current_engine_settings_use_file_identity(self):
        EngineProvider.modern_engines = [
            {"name": "Shared Name", "file": "modern-engine", "level_dict": {}},
        ]
        EngineProvider.retro_engines = [
            {
                "name": "Shared Name",
                "file": "retro-engine",
                "manufacturer": "Novag",
                "level_dict": {},
            },
        ]
        menu = Mock()
        menu.get_engine.return_value = EngineProvider.retro_engines[0]

        settings = _current_engine_menu_settings(
            {"dgtmenu": menu, "system_info": {"engine_name": "Shared Name"}}
        )

        self.assertEqual("retro-engine", settings["engine_file"])
        self.assertEqual("retro", settings["engine_category"])
        self.assertEqual("Novag", settings["engine_manufacturer"])

    def test_payload_groups_modern_and_special_when_metadata_exists(self):
        EngineProvider.modern_engines = [
            {"name": "Zulu", "file": "modern-0", "level_dict": {}, "manufacturer": ""},
            {"name": "Alpha", "file": "modern-1", "level_dict": {}, "manufacturer": "Maker"},
        ]
        EngineProvider.retro_engines = []
        EngineProvider.favorite_engines = [
            {"name": "Beta", "file": "fav-0", "level_dict": {}, "manufacturer": "Studio"},
        ]
        EngineProvider.set_engine_menu_sort("manufacturer")

        payload = _engine_menu_payload()
        modern = [entry for entry in payload["engines"] if entry["category"] == "modern"]
        special = [entry for entry in payload["engines"] if entry["category"] == "special"]

        self.assertEqual(["modern-1", "modern-0"], [entry["file"] for entry in modern])
        self.assertEqual(["Maker", "Other"], [entry["manufacturer"] for entry in modern])
        self.assertEqual(["Studio"], [entry["manufacturer"] for entry in special])

    def test_payload_adds_ordered_flat_favorites_once(self):
        modern = {"profile_id": "shared", "name": "Modern", "file": "modern", "level_dict": {}}
        EngineProvider.modern_engines = [modern]
        EngineProvider.favorite_engines = [dict(modern)]
        EngineProvider.starred_profile_ids = ["shared"]
        EngineProvider.starred_engines = [modern]

        payload = _engine_menu_payload()
        favorites = [entry for entry in payload["engines"] if entry["category"] == "favorites"]

        self.assertEqual(["shared"], [entry["profile_id"] for entry in favorites])
        self.assertTrue(favorites[0]["is_favorite"])

    def test_engine_menu_labels_default_to_english_web_translations(self):
        labels = _engine_menu_labels(DgtTranslate("none", 0, "en", "version"))
        self.assertEqual("Engine Info", labels["categories"]["info"])

        self.assertEqual("Modern", labels["categories"]["modern"])
        self.assertEqual("Retro", labels["categories"]["retro"])
        self.assertEqual("Special", labels["categories"]["special"])
        self.assertEqual("Favorites", labels["categories"]["favorites"])
        self.assertEqual("Sort Order", labels["categories"]["sort"])

    def test_engine_menu_labels_use_web_menu_translations(self):
        labels = _engine_menu_labels(DgtTranslate("none", 0, "es", "version"))

        self.assertEqual("Moderno", labels["categories"]["modern"])
        self.assertEqual("Información del motor", labels["categories"]["info"])
        self.assertEqual("Retro", labels["categories"]["retro"])
        self.assertEqual("Especial", labels["categories"]["special"])
        self.assertEqual("Favoritos", labels["categories"]["favorites"])
        self.assertEqual("Orden", labels["categories"]["sort"])
        self.assertEqual("Nombre del motor", labels["sort_options"]["engine"])

    @patch("server.write_picochess_ini")
    def test_apply_sort_updates_live_dgt_menu_and_persists(self, write_ini):
        class FakeDgtMenu:
            def __init__(self):
                self.value = None

            def set_engine_menu_sort(self, value):
                self.value = value
                return EngineProvider.set_engine_menu_sort(value)

        menu = FakeDgtMenu()
        shared = {"dgtmenu": menu}

        result = _apply_engine_menu_sort(shared, "engine")

        self.assertEqual("engine", result)
        self.assertEqual("engine", menu.value)
        self.assertEqual("engine", shared["system_info"]["engine_menu_sort"])
        write_ini.assert_called_once_with("engine-menu-sort", "engine")

    @patch("server.write_picochess_ini")
    def test_apply_sort_rejects_unknown_value(self, write_ini):
        self.assertIsNone(_apply_engine_menu_sort({}, "elo"))
        write_ini.assert_not_called()


class TestEngineFavoriteAction(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original = {
            "profiles": EngineProvider.profiles_by_id,
            "ids": EngineProvider.starred_profile_ids,
            "starred": EngineProvider.starred_engines,
        }
        self.engine = {"profile_id": "script/turing", "file": "/engines/script/turing"}
        EngineProvider.profiles_by_id = {self.engine["profile_id"]: self.engine}
        EngineProvider.starred_profile_ids = []
        EngineProvider.starred_engines = []

    def tearDown(self):
        EngineProvider.profiles_by_id = self.original["profiles"]
        EngineProvider.starred_profile_ids = self.original["ids"]
        EngineProvider.starred_engines = self.original["starred"]

    async def test_star_persists_and_does_not_switch_engine(self):
        handler = Mock()
        menu = Mock()
        refresh_text = Mock()
        menu.sync_starred_engines.return_value = refresh_text
        handler.shared = {"dgtmenu": menu}
        arguments = {
            "action": "set_engine_favorite",
            "profile_id": self.engine["profile_id"],
            "favorite": "true",
        }
        handler.get_argument.side_effect = lambda name, default=None: arguments.get(name, default)

        with (
            TemporaryDirectory() as directory,
            patch("server._require_auth_if_remote", return_value=True),
            patch("server._get_ini_path", return_value=str(Path(directory) / "picochess.ini")),
            patch("server.EventHandler.write_to_clients") as write_clients,
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
            patch("server.DispatchDgt.fire", new_callable=AsyncMock) as dispatch,
        ):
            ini = Path(directory) / "picochess.ini"
            ini.write_text(
                "# Retain existing settings\nengine-favorites = '[\"script/unavailable\"]'\n", encoding="utf-8"
            )
            await ChannelHandler.post(handler)
            stored = ConfigObj(str(ini), encoding="utf-8")["engine-favorites"]
            self.assertEqual(["script/unavailable", "script/turing"], json.loads(stored))
            self.assertIn("# Retain existing settings", ini.read_text(encoding="utf-8"))

        self.assertEqual([self.engine["profile_id"]], EngineProvider.starred_profile_ids)
        menu.sync_starred_engines.assert_called_once_with()
        write_clients.assert_called_once()
        fire.assert_not_awaited()
        dispatch.assert_awaited_once_with(refresh_text)
        handler.write.assert_called_once_with(
            {"success": True, "engine_favorites": [self.engine["profile_id"]]}
        )

    async def test_invalid_ini_does_not_change_favorites(self):
        handler = Mock()
        handler.shared = {}
        arguments = {
            "action": "set_engine_favorite",
            "profile_id": self.engine["profile_id"],
            "favorite": "true",
        }
        handler.get_argument.side_effect = arguments.get

        with (
            TemporaryDirectory() as directory,
            patch("server._require_auth_if_remote", return_value=True),
            patch("server._get_ini_path", return_value=str(Path(directory) / "picochess.ini")),
            patch("server.EventHandler.write_to_clients") as write_clients,
            self.assertLogs("server", level="ERROR"),
        ):
            ini = Path(directory) / "picochess.ini"
            duplicate = "engine-favorites = []\nengine-favorites = []\n"
            ini.write_text(duplicate, encoding="utf-8")
            await ChannelHandler.post(handler)
            self.assertEqual(duplicate, ini.read_text(encoding="utf-8"))
        self.assertEqual([], EngineProvider.starred_profile_ids)
        write_clients.assert_not_called()
        handler.set_status.assert_called_once_with(500)
        handler.write.assert_called_once_with({"success": False, "error": "Could not save engine favorites"})


class TestServerClockMenuHelpers(unittest.TestCase):
    class ClockMenu:
        def __init__(self, main=False, update=False):
            self.main = main
            self.update = update

        def inside_main_menu(self):
            return self.main

        def inside_updt_menu(self):
            return self.update

    def test_clock_menu_active_only_for_clock_menus(self):
        self.assertFalse(_clock_menu_active({}))
        self.assertTrue(_clock_menu_active({"dgtmenu": self.ClockMenu(main=True)}))
        self.assertTrue(_clock_menu_active({"dgtmenu": self.ClockMenu(update=True)}))
        self.assertFalse(_clock_menu_active({"dgtmenu": self.ClockMenu()}))

    @patch("configobj.ConfigObj")
    def test_picochess_config_uses_the_ini_beside_the_code(self, config_obj):
        # Settings reads and writes must agree with Configuration, independent of the working directory.
        _get_picochess_config()

        self.assertEqual(_get_ini_path(), config_obj.call_args.args[0])


class TestServerTutorCoachHelpers(unittest.TestCase):
    def test_brain_and_hand_coach_settings_round_trip(self):
        cases = {
            PicoCoach.COACH_BRAIN: "brain",
            PicoCoach.COACH_HAND: "hand",
            PicoCoach.COACH_LIFT: "lift",
            PicoCoach.COACH_ON: "on",
            PicoCoach.COACH_OFF: "off",
        }
        for enum_value, setting in cases.items():
            with self.subTest(setting=setting):
                self.assertEqual(setting, _coach_setting(enum_value))
                self.assertEqual(enum_value, _coach_event_value(setting))

    def test_tutor_threads_accept_only_session_choices(self):
        with patch("server.platform.machine", return_value="x86_64"):
            self.assertEqual(1, _bounded_tutor_threads("1"))
            self.assertEqual(4, _bounded_tutor_threads("4"))
            self.assertIsNone(_bounded_tutor_threads("5"))
        with patch("server.platform.machine", return_value="aarch64"):
            self.assertEqual(2, _bounded_tutor_threads("2"))
            self.assertIsNone(_bounded_tutor_threads("3"))
        with patch("server.platform.machine", return_value="arm64"):
            self.assertEqual(4, _bounded_tutor_threads("4"))
        self.assertIsNone(_bounded_tutor_threads("1.5"))
        self.assertIsNone(_bounded_tutor_threads(True))

    def test_tutor_analysis_settings_accept_only_offered_choices(self):
        for value in picotutor_c.DEEP_MULTIPV_CHOICES:
            self.assertEqual(value, _bounded_tutor_choice(str(value), picotutor_c.DEEP_MULTIPV_CHOICES))
        for value in picotutor_c.DEEP_DEPTH_CHOICES:
            self.assertEqual(value, _bounded_tutor_choice(str(value), picotutor_c.DEEP_DEPTH_CHOICES))
        self.assertIsNone(_bounded_tutor_choice("6", picotutor_c.DEEP_MULTIPV_CHOICES))
        self.assertIsNone(_bounded_tutor_choice("18", picotutor_c.DEEP_DEPTH_CHOICES))

    def test_tutor_settings_report_live_requested_threads(self):
        tutor = Mock()
        tutor.get_deep_thread_choices.return_value = (1, 2, 3, 4)
        tutor.get_requested_deep_threads.return_value = 2
        tutor.get_requested_deep_multipv.return_value = 15
        tutor.get_requested_deep_depth.return_value = 28

        settings = _tutor_settings_from_shared({"picotutor": tutor})

        self.assertEqual(2, settings["tutor_threads"])
        self.assertEqual([1, 2, 3, 4], settings["tutor_thread_choices"])
        self.assertEqual(15, settings["tutor_multipv"])
        self.assertEqual(28, settings["tutor_depth"])


class TestServerWebDisplayStartup(unittest.IsolatedAsyncioTestCase):
    async def test_early_client_receives_board_authority_when_startup_finishes(self):
        for board_type, mode, play_mode in (
            (EBoardType.NOEBOARD, Mode.NORMAL, PlayMode.USER_WHITE),
            (EBoardType.DGT, Mode.NORMAL, PlayMode.USER_WHITE),
            (EBoardType.DGT, Mode.REMOTE, PlayMode.USER_BLACK),
        ):
            with self.subTest(board_type=board_type, mode=mode):
                shared = {}
                display = WebDisplay(shared, asyncio.get_running_loop())
                client_info = {}
                positions = []

                def receive(payload):
                    if payload.get("event") == "SystemInfo":
                        client_info.update(json.loads(json.dumps(payload["msg"])))
                    elif payload.get("event") in ("Game", "Fen"):
                        positions.append(payload)

                with (
                    patch("server.ModeInfo.get_eboard_type", return_value=board_type),
                    patch("server.EventHandler.write_to_clients", side_effect=receive),
                ):
                    await display.task(Message.SYSTEM_INFO(info={
                        "engine_name": "Mephisto MM V",
                        "is_mame": True,
                        "mame_capabilities": {"position": True, "edit": False, "info": True},
                    }))
                    await display.task(Message.STARTUP_INFO(info={
                        "game": chess.Board(),
                        "interaction_mode": mode,
                        "play_mode": play_mode,
                        "books": [],
                        "book_index": None,
                    }))

                self.assertEqual(board_type != EBoardType.NOEBOARD, client_info["has_board"])
                self.assertEqual("No e-board" if board_type == EBoardType.NOEBOARD else "DGT", client_info["eboard_name"])
                self.assertEqual(mode.name.lower(), client_info["interaction_mode"])
                self.assertEqual(play_mode.name.lower(), client_info["play_mode"])
                self.assertEqual("Mephisto MM V", client_info["engine_name"])
                self.assertFalse(client_info["mame_capabilities"]["edit"])
                self.assertNotIn("game", shared["game_info"])
                self.assertEqual(
                    {
                        "event": "Game",
                        "play": "newgame",
                        "move": "0000",
                        "fen": chess.STARTING_FEN,
                        "variant": "chess",
                    },
                    {
                        key: shared["last_dgt_move_msg"][key]
                        for key in ("event", "play", "move", "fen", "variant")
                    },
                )
                self.assertTrue(shared["last_dgt_move_msg"]["pgn"])
                self.assertEqual([shared["last_dgt_move_msg"]], positions)


class TestServerWebDisplayConsumer(unittest.IsolatedAsyncioTestCase):
    async def test_backlog_is_drained_without_throttling_sleep_per_message(self):
        with patch("utilities.msgdisplay_devices", []):
            display = WebDisplay({}, asyncio.get_running_loop())
        display.task = AsyncMock()
        for _ in range(20):
            display.msg_queue.put_nowait(Message.CLOCK_TIME(time_white=1, time_black=1, low_time=False))
        sleep = AsyncMock()

        with patch("server.asyncio.sleep", sleep):
            consumer = asyncio.create_task(display.message_consumer())
            try:
                await asyncio.wait_for(display.msg_queue.join(), timeout=1)
            finally:
                consumer.cancel()
                await asyncio.gather(consumer, return_exceptions=True)

        self.assertEqual(20, display.task.await_count)
        delays = [call.args[0] for call in sleep.await_args_list]
        self.assertEqual([0] * 19 + [0.05], delays)


class TestServerWebDisplayTutorCoach(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_receives_active_eboard_name(self):
        for board_type, label in (
            (EBoardType.CHESSNUT, "Chessnut"),
            (EBoardType.NOEBOARD, "No e-board"),
        ):
            with self.subTest(board_type=board_type):
                shared = {}
                display = WebDisplay(shared, asyncio.get_running_loop())
                client = TestServerEventHandler.Client(shared)
                with (
                    patch("server.ModeInfo.get_eboard_type", return_value=board_type),
                    patch.object(EventHandler, "clients", set()),
                    patch("server.client_ips", []),
                ):
                    display._create_system_info()
                    EventHandler.open(client)

                info = next(msg["msg"] for msg in client.messages if msg["event"] == "SystemInfo")
                self.assertEqual(label, info["eboard_name"])

    async def test_system_info_includes_picochess_version(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())

        display._create_system_info()

        self.assertEqual(pico_version, shared["system_info"]["version"])

    async def test_non_brain_coach_clears_stale_brain_hint(self):
        shared = {"brain_hint": {"squares": ["e2"]}}
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.PICOCOACH(picocoach=4))

        self.assertNotIn("brain_hint", shared)
        write_to_clients.assert_any_call({"event": "BrainHint", "squares": []})

    async def test_rich_web_analysis_is_not_overwritten_by_legacy_pv1_events(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())
        rich_analysis = {
            "source": "engine",
            "depth": 18,
            "score": 30,
            "mate": 0,
            "pv": ["e4", "e5"],
            "lines": [
                {"multipv": 1, "depth": 18, "score": 30, "mate": 0, "pv": ["e4", "e5"]},
                {"multipv": 2, "depth": 17, "score": 20, "mate": 0, "pv": ["d4", "d5"]},
                {"multipv": 3, "depth": 17, "score": 10, "mate": 0, "pv": ["c4", "e5"]},
            ],
        }

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.WEB_ANALYSIS(analysis=rich_analysis))
            await display.task(Message.NEW_DEPTH(depth=18))
            await display.task(Message.NEW_PV(pv=[chess.Move.from_uci("e2e4")]))
            await display.task(Message.NEW_SCORE(score=30, mate=0))

        analysis_calls = [
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Analysis"
        ]
        self.assertEqual([{"event": "Analysis", "analysis": rich_analysis}], analysis_calls)

    async def test_time_control_publishes_structured_picker_state(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())
        tc_init = {
            "mode": TimeMode.FISCHER,
            "fixed": 0,
            "blitz": 5,
            "fischer": 3,
            "moves_to_go": 0,
            "blitz2": 0,
            "depth": 0,
            "node": 0,
            "internal_time": None,
        }

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.TIME_CONTROL(time_text=Mock(), show_ok=False, tc_init=tc_init))

        expected = {"mode": "fischer", "value": [5, 3]}
        self.assertEqual(expected, shared["system_info"]["time_control"])
        write_to_clients.assert_any_call(
            {"event": "SystemInfo", "msg": {"time_label": "5+3", "time_control": expected}}
        )


class TestServerWebDisplayGameEnd(unittest.IsolatedAsyncioTestCase):
    async def test_game_ends_publishes_inactive_game_before_final_fen(self):
        board = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4", "d8h4"):
            board.push(chess.Move.from_uci(move))
        shared = {"headers": {}, "system_info": {"game_started": True}}
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.MATE,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        calls = [call.args[0] for call in write_to_clients.call_args_list]
        self.assertEqual({"event": "SystemInfo", "msg": {"game_started": False}}, calls[0])
        self.assertEqual("0-1", shared["headers"]["Result"])
        self.assertEqual("Fen", calls[-2]["event"])
        self.assertEqual("reload", calls[-2]["play"])
        self.assertIn("0-1", calls[-2]["pgn"])
        self.assertTrue(calls[-2]["game_result"])
        self.assertEqual("Checkmate", calls[-2]["clock_text"])
        self.assertEqual({"event": "GameEnd", "result": "0-1", "clock_text": "Checkmate"}, calls[-1])
        self.assertFalse(shared["system_info"]["game_started"])

    async def test_game_ends_ignores_stale_pending_engine_move_after_mate(self):
        board = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4", "d8h4"):
            board.push(chess.Move.from_uci(move))
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "pending_computer_move": {"move": "e8e7"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.MATE,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertEqual(board.fen(), end_position["fen"])
        self.assertEqual("d8h4", end_position["move"])
        self.assertNotIn("Ke7", end_position["pgn"])

    async def test_game_ends_includes_legal_pending_engine_move(self):
        board = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4"):
            board.push(chess.Move.from_uci(move))
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "pending_computer_move": {"move": "d8h4"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.MATE,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertIn("Qh4#", end_position["pgn"])
        self.assertEqual("d8h4", end_position["move"])

    async def test_game_ends_includes_pending_move_legal_only_in_atomic(self):
        board = chess.Board()
        for move in ("e2e4", "d7d5", "e4d5"):
            board.push(chess.Move.from_uci(move))
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "variant": "atomic",
            # Standard rules: the d5 pawn blocks the queen. In Atomic, exd5
            # explodes both pawns, so the queen may travel d8-d4.
            "pending_computer_move": {"move": "d8d4"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.ABORT,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertEqual("d8d4", end_position["move"])

    async def test_game_ends_includes_pending_atomic_move_from_custom_root(self):
        root_fen = "4k3/8/8/8/8/8/8/R3K3 b Q - 0 1"
        board = chess.Board(root_fen)
        board.push_uci("e8e7")
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "variant": "atomic",
            "pending_computer_move": {"move": "a1a2"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.ABORT,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertEqual("a1a2", end_position["move"])
        self.assertEqual("8/4k3/8/8/8/8/R7/4K3", end_position["fen"].split()[0])
        self.assertIn(root_fen, end_position["pgn"])
        history = end_position["variant_history"]
        self.assertEqual(root_fen, history["root_fen"])
        self.assertEqual(["e8e7", "a1a2"], [move["uci"] for move in history["moves"]])
        self.assertEqual(["Ke7", "Ra2"], [move["san"] for move in history["moves"]])
        self.assertEqual(end_position["fen"], history["moves"][-1]["fen"])

    async def test_game_ends_ignores_pending_move_illegal_only_in_atomic(self):
        board = chess.Board()
        moves = (
            "a2a3",
            "e7e6",
            "g1h3",
            "b8c6",
            "h3f4",
            "d7d5",
            "f4h3",
            "d8f6",
            "h3g5",
            "f6b2",
        )
        for move in moves:
            board.push(chess.Move.from_uci(move))
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "variant": "atomic",
            # Standard rules leave the rook on a1 after Qxb2. In Atomic, the
            # capture on b2 explodes that rook, so a1-a2 must be rejected.
            "pending_computer_move": {"move": "a1a2"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.ABORT,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertEqual("f6b2", end_position["move"])
        self.assertNotIn("Ra2", end_position["pgn"])

    async def test_threecheck_browser_history_uses_web_compatible_fens(self):
        board = chess.Board()
        for move in ("e2e4", "e7e5", "f1b5", "b8c6"):
            board.push_uci(move)
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "variant": "3check",
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.ABORT,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        history = end_position["variant_history"]
        self.assertEqual(4, len(history["moves"]))
        self.assertTrue(all(len(move["fen"].split()) == 6 for move in history["moves"]))
        self.assertEqual(end_position["fen"], history["moves"][-1]["fen"])

    async def test_takeback_clears_threecheck_result_from_move_list(self):
        board = chess.Board()
        for move in ("e2e4", "e7e5", "f1b5", "b8c6"):
            board.push_uci(move)
        shared = {
            "headers": {},
            "system_info": {"game_started": True},
            "variant": "3check",
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.THREE_CHECK_WHITE,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )
            board.pop()
            write_to_clients.reset_mock()
            await display.task(Message.TAKE_BACK(game=board))

        position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertEqual("", WebDisplay.result_sav)
        self.assertEqual("*", shared["headers"]["Result"])
        self.assertNotIn("1-0", position["pgn"])
        self.assertIn("*", position["pgn"])

    async def test_takeback_discards_stale_pending_move_before_koth_win(self):
        board = chess.Board("8/p4p2/1p3k2/5r1p/5P2/4K3/PP5P/6R1 w - - 2 33")
        shared = {
            "headers": {},
            "system_info": {"game_started": True, "pending_engine_move": True},
            "variant": "kingofthehill",
            "pending_computer_move": {"move": "a7a6"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.TAKE_BACK(game=board))
            board.push_uci("e3d4")
            write_to_clients.reset_mock()
            await display.task(
                Message.GAME_ENDS(
                    tc_init={},
                    result=GameResult.KOTH_WHITE,
                    play_mode=PlayMode.USER_WHITE,
                    game=board,
                    mode=Mode.NORMAL,
                )
            )

        end_position = next(
            call.args[0]
            for call in write_to_clients.call_args_list
            if call.args[0].get("event") == "Fen"
        )
        self.assertNotIn("pending_computer_move", shared)
        self.assertEqual("e3d4", end_position["move"])
        self.assertIn("Kd4", end_position["pgn"])
        self.assertNotIn("a6", end_position["pgn"])


class TestServerWebDisplayLevelSnapshot(unittest.IsolatedAsyncioTestCase):
    """A level change must survive the next mode change and reach the headers at once (#520)."""

    def setUp(self):
        saved = {
            name: getattr(WebDisplay, name)
            for name in ("level_text_sav", "level_name_sav", "engine_elo_sav", "user_elo_sav", "result_sav")
        }
        for name in saved:
            setattr(WebDisplay, name, "")
        self.addCleanup(lambda: [setattr(WebDisplay, name, value) for name, value in saved.items()])
        patcher = patch("server.EventHandler.write_to_clients")
        patcher.start()
        self.addCleanup(patcher.stop)

    async def asyncSetUp(self):
        self.shared = {}
        self.display = WebDisplay(self.shared, asyncio.get_running_loop())

    async def start(self, level_name):
        await self.display.task(Message.SYSTEM_INFO(info={
            "engine_name": "Lc0", "engine_elo": "3000", "user_name": "Player", "user_elo": "1500",
        }))
        await self.display.task(Message.STARTUP_INFO(info={
            "game": chess.Board(),
            "interaction_mode": Mode.NORMAL,
            "play_mode": PlayMode.USER_WHITE,
            "books": [],
            "book_index": None,
            "level_text": Mock(large_text=level_name),
            "level_name": level_name,
        }))

    async def level(self, level_name):
        await self.display.task(
            Message.LEVEL(level_text=Mock(large_text=level_name), level_name=level_name, do_speak=False)
        )

    async def mode(self, mode):
        await self.display.task(Message.INTERACTION_MODE(mode=mode, mode_text=mode.name, show_ok=False))

    async def engine_without_levels(self):
        await self.display.task(Message.ENGINE_READY(
            eng={"elo": "2800"}, eng_text=Mock(), engine_name="NoLevels",
            has_levels=False, has_960=False, has_ponder=False, show_ok=False,
            is_mame=False, mame_capabilities={},
        ))

    async def test_repeat_selection_has_fresh_readiness_even_at_same_elo(self):
        await self.start("")
        info = self.shared["system_info"]
        self.assertEqual(0, info["engine_ready_revision"])
        for revision in (1, 2):
            await self.engine_without_levels()
            await self.display.task(Message.SYSTEM_INFO(info={"engine_elo": 3190}))
            self.assertEqual(revision, info["engine_ready_revision"])

    async def test_partial_system_info_keeps_engine_name_during_remote_mode(self):
        await self.start("")
        await self.mode(Mode.REMOTE)
        await self.display.task(Message.SYSTEM_INFO(info={"engine_elo": 2200}))
        await self.mode(Mode.NORMAL)
        self.assertEqual("Lc0", self.shared["system_info"]["engine_name"])

    async def test_level_change_survives_analysis_and_back(self):
        await self.start("Elo@2200")
        await self.level("Elo@1800")
        self.assertEqual("1800", self.shared["headers"]["BlackElo"], "headers follow the level at once")

        await self.mode(Mode.PONDER)
        await self.mode(Mode.NORMAL)

        self.assertEqual("Elo@1800", self.shared["game_info"]["level_name"])
        self.assertEqual("1800", self.shared["headers"]["BlackElo"])

    async def test_level_change_while_remote_is_restored_after_remote(self):
        await self.start("Elo@2200")
        await self.mode(Mode.REMOTE)
        await self.level("Elo@1800")

        await self.mode(Mode.NORMAL)

        self.assertEqual("Elo@1800", self.shared["game_info"]["level_name"])
        self.assertEqual("1800", self.shared["headers"]["BlackElo"])

    async def test_missing_level_text_during_engine_recovery(self):
        await self.start("")
        await self.display.task(Message.LEVEL(level_text=None, level_name="", do_speak=False))
        await self.mode(Mode.PONDER)

        self.assertNotIn("level_text", self.shared["game_info"])
        self.assertEqual("Lc0", self.shared["headers"]["Black"])
        self.assertEqual("3000", self.shared["headers"]["BlackElo"])

    async def test_cached_new_game_pgn_elo_updates_before_first_move(self):
        await self.start("Elo@2200")
        await self.display.task(Message.START_NEW_GAME(game=chess.Board(), newgame=True))
        before = dict(self.shared["last_dgt_move_msg"])
        await self.level("Elo@3190")
        after = self.shared["last_dgt_move_msg"]
        self.assertIn('[BlackElo "3190"]', after["pgn"])
        self.assertEqual(before["pgn"].split("\n\n", 1)[1], after["pgn"].split("\n\n", 1)[1])
        self.assertEqual(before["fen"], after["fen"])

    async def test_cached_pgn_engine_change_preserves_custom_root_and_variations(self):
        await self.start("Elo@2200")
        cached = self.shared["last_dgt_move_msg"]
        root_tags = '[SetUp "1"]\n[FEN "8/8/8/8/8/4k3/8/4K3 w - - 0 1"]\n'
        movetext = '1. Kd1 {keep this comment} (1. Kf1) Kd3 *'
        cached["pgn"] = root_tags + cached["pgn"].split("\n\n", 1)[0] + "\n\n" + movetext
        await self.engine_without_levels()
        updated = self.shared["last_dgt_move_msg"]["pgn"]
        self.assertIn('[Black "NoLevels"]', updated)
        self.assertIn('[BlackElo "2800"]', updated)
        self.assertTrue(updated.startswith(root_tags))
        self.assertEqual(movetext, updated.split("\n\n", 1)[1])

    async def test_engine_without_levels_clears_pending_level_snapshot(self):
        await self.start("Elo@2200")
        await self.level("")
        await self.engine_without_levels()
        await self.mode(Mode.PONDER)

        self.assertNotIn("level_text", self.shared["game_info"])
        self.assertNotIn("level_name", self.shared["game_info"])
        self.assertEqual("NoLevels", self.shared["headers"]["Black"])
        self.assertEqual("2800", self.shared["headers"]["BlackElo"])

    async def test_engine_without_levels_when_ready_arrives_before_level(self):
        await self.start("Elo@2200")
        await self.engine_without_levels()
        await self.level("")
        await self.mode(Mode.PONDER)

        self.assertNotIn("level_text", self.shared["game_info"])
        self.assertNotIn("level_name", self.shared["game_info"])
        self.assertEqual("NoLevels", self.shared["headers"]["Black"])
        self.assertEqual("2800", self.shared["headers"]["BlackElo"])


class TestServerEngineMatchHeaders(unittest.IsolatedAsyncioTestCase):
    async def test_engine_match_uses_clean_local_and_remote_engine_names(self):
        shared = {
            "system_info": {
                "engine_name": "Boris",
                "engine_elo": "985",
                "engine_match_remote_engine_name": "Lc0 v0.32.0",
                "engine_match_remote_engine_elo": "2500",
            },
            "game_info": {
                "interaction_mode": Mode.ENGINE_MATCH,
                "play_mode": PlayMode.USER_BLACK,
                "level_text": Mock(large_text="2-Bad Gyal"),
                "level_name": "2-Bad Gyal",
            },
        }
        display = WebDisplay(shared, asyncio.get_running_loop())
        game = chess.pgn.Game()

        display._build_game_header(game)

        self.assertEqual("Boris", game.headers["White"])
        self.assertEqual("Lc0 v0.32.0", game.headers["Black"])
        self.assertEqual("985", game.headers["WhiteElo"])
        self.assertEqual("2500", game.headers["BlackElo"])

    async def test_remote_engine_metadata_rebuilds_live_headers(self):
        shared = {
            "headers": {},
            "system_info": {"engine_name": "Boris", "engine_elo": "985"},
            "game_info": {
                "interaction_mode": Mode.ENGINE_MATCH,
                "play_mode": PlayMode.USER_BLACK,
            },
        }
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(
                Message.SYSTEM_INFO(
                    info={
                        "engine_match_remote_engine_name": "Lc0",
                        "engine_match_remote_engine_elo": "2500",
                    }
                )
            )

        self.assertEqual("Boris", shared["headers"]["White"])
        self.assertEqual("Lc0", shared["headers"]["Black"])
        write_to_clients.assert_any_call(
            {"event": "Header", "headers": dict(shared["headers"])}
        )


class TestServerWebDisplayBattery(unittest.IsolatedAsyncioTestCase):
    async def test_battery_update_is_cached_and_pushed_to_clients(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.BATTERY(percent=42))

        self.assertEqual("42%", shared["system_info"]["battery"])
        write_to_clients.assert_called_once_with(
            {"event": "SystemInfo", "msg": {"battery": "42%"}}
        )

    async def test_unavailable_battery_is_cached_and_pushed_to_clients(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.BATTERY(percent=0x7F))

        self.assertEqual("N/A", shared["system_info"]["battery"])
        write_to_clients.assert_called_once_with(
            {"event": "SystemInfo", "msg": {"battery": "N/A"}}
        )

    async def test_unchanged_battery_is_pushed_but_not_logged_again(self):
        shared = {}
        display = WebDisplay(shared, asyncio.get_running_loop())

        with (
            patch("server.EventHandler.write_to_clients") as write_to_clients,
            patch("server.logger.info") as log_info,
        ):
            await display.task(Message.BATTERY(percent=42))
            await display.task(Message.BATTERY(percent=42))
            await display.task(Message.BATTERY(percent=41))

        self.assertEqual(2, log_info.call_count)
        self.assertEqual(3, write_to_clients.call_count)
        self.assertEqual("41%", shared["system_info"]["battery"])


class TestServerWebDisplayEboardStatus(unittest.IsolatedAsyncioTestCase):
    async def test_no_eboard_message_marks_board_disconnected(self):
        shared = {
            "eboard_status": {"event": "Status", "eboard": "connected"},
        }
        display = WebDisplay(shared, asyncio.get_running_loop())
        text = Mock()

        with patch("server.ModeInfo.get_eboard_type", return_value=EBoardType.DGT), patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.DGT_NO_EBOARD_ERROR(text=text))
            await display.task(Message.DGT_NO_EBOARD_ERROR(text=text))

        disconnected = {"event": "Status", "eboard": "disconnected"}
        self.assertEqual(disconnected, shared["eboard_status"])
        write_to_clients.assert_called_once_with(disconnected)

    async def test_non_dgt_board_uses_explicit_connection_state(self):
        shared = {"eboard_status": {"event": "Status", "eboard": "disconnected"}}
        display = WebDisplay(shared, asyncio.get_running_loop())
        with patch("server.ModeInfo.get_eboard_type", return_value=EBoardType.CHESSNUT), patch("server.EventHandler.write_to_clients") as write_to_clients:
            await display.task(Message.DGT_NO_EBOARD_ERROR(text=Mock()))
            await display.task(Message.EBOARD_CONNECTION(connected=True))
            await display.task(Message.DGT_NO_EBOARD_ERROR(text=Mock()))  # battery warning
            await display.task(Message.EBOARD_CONNECTION(connected=True))
            await display.task(Message.EBOARD_CONNECTION(connected=False))
        self.assertEqual("disconnected", shared["eboard_status"]["eboard"])
        self.assertEqual(2, write_to_clients.call_count)


class TestServerWebBookSelection(unittest.TestCase):
    def test_web_book_choices_include_obooksrv_first(self):
        books = _web_book_choices()
        self.assertTrue(books)
        self.assertEqual(0, books[0]["index"])
        self.assertEqual(OBOOKSRV_BOOK_FILE, books[0]["file"])
        json.dumps({"books": books})

    def test_select_web_book_zero_index_keeps_obooksrv_pseudo_entry(self):
        selected = _select_web_book(0)
        self.assertEqual(OBOOKSRV_BOOK_FILE, selected["file"])

    def test_update_web_book_selection_only_updates_web_shared_state(self):
        shared = {}
        selected = _update_web_book_selection(shared, 0)
        self.assertEqual(OBOOKSRV_BOOK_FILE, shared["web_book_file"])
        self.assertEqual(OBOOKSRV_BOOK_FILE, selected["file"])
        self.assertNotIn("system_info", shared)

    @patch("server.get_opening_books")
    def test_web_books_are_alphabetical_after_obooksrv(self, get_opening_books):
        get_opening_books.return_value = [
            {"file": "zulu.bin", "text": "Zulu"},
            {"file": "alpha.bin", "text": "Alpha"},
            {"file": "beta.bin", "text": "beta"},
        ]

        books = _web_book_choices()

        self.assertEqual(
            [OBOOKSRV_BOOK_LABEL, "Alpha", "beta", "Zulu"],
            [book["label"] for book in books],
        )
        self.assertEqual([0, 1, 2, 3], [book["index"] for book in books])


class TestServerWebEngineSelection(unittest.TestCase):
    def setUp(self):
        self.translate = DgtTranslate("none", 0, "en", "version")
        self.engine_text = _display_text_from_label("Engine")
        self.engine = {
            "file": "/opt/picochess/engines/test/engine",
            "text": self.engine_text,
            "level_dict": {
                "Elo@1600": {"UCI_Elo": 1600},
                "Elo@1800": {"UCI_Elo": 1800},
            },
        }

    def assert_display_text(self, text):
        self.assertEqual(DgtApi.DISPLAY_TEXT, repr(text))

    def test_engine_change_events_apply_selected_level_before_engine_switch(self):
        level_event, engine_event = _engine_change_events(self.engine, "Elo@1600", self.translate)

        self.assertEqual(EventApi.LEVEL, repr(level_event))
        self.assertEqual("Elo@1600", level_event.level_name)
        self.assert_display_text(level_event.level_text)
        self.assertEqual(EventApi.NEW_ENGINE, repr(engine_event))
        self.assertEqual({"UCI_Elo": 1600}, engine_event.options)
        self.assertIs(self.engine, engine_event.eng)
        self.assertIs(self.engine_text, engine_event.eng_text)

    def test_engine_change_events_clear_stale_level_when_selection_is_missing(self):
        level_event, engine_event = _engine_change_events(self.engine, "", self.translate)

        self.assertEqual(EventApi.LEVEL, repr(level_event))
        self.assertEqual("", level_event.level_name)
        self.assert_display_text(level_event.level_text)
        self.assertEqual(EventApi.NEW_ENGINE, repr(engine_event))
        self.assertEqual({}, engine_event.options)
        self.assertIs(self.engine, engine_event.eng)

    def test_engine_change_events_clear_invalid_levels(self):
        level_event, engine_event = _engine_change_events(self.engine, "Missing", self.translate)

        self.assertEqual("", level_event.level_name)
        self.assertEqual({}, engine_event.options)

    def test_current_engine_metadata_uses_live_engine_state(self):
        shared = {
            "system_info": {"engine_name": "Stockfish", "engine_elo": 2500},
            "game_info": {"level_name": "Elo@1800"},
        }

        self.assertEqual(
            {"engine_name": "Stockfish", "engine_elo": 2500, "engine_level": "Elo@1800"},
            _current_engine_metadata(shared),
        )


class TestServerEngineBookSelection(unittest.TestCase):
    def setUp(self):
        books = patch("server.get_opening_books", return_value=[
            {"file": "books/alpha.bin", "text": "Alpha"},
            {"file": "books/beta.bin", "text": "Beta"},
        ])
        books.start()
        self.addCleanup(books.stop)

    def test_engine_book_choices_exclude_obooksrv_and_are_json_safe(self):
        books = _engine_book_choices()
        self.assertEqual(["books/alpha.bin", "books/beta.bin"], [book["file"] for book in books])
        json.dumps({"books": books})

    def test_engine_book_choices_exclude_web_only_obooksrv_entry(self):
        self.assertEqual(len(_web_book_choices()) - 1, len(_engine_book_choices()))
        self.assertIsNone(_select_engine_book(OBOOKSRV_BOOK_FILE))

    def test_select_engine_book_resolves_known_book_file(self):
        selected = _select_engine_book("books/alpha.bin")

        self.assertIsNotNone(selected)
        self.assertEqual("books/alpha.bin", selected["file"])
        self.assertEqual("Alpha", selected["label"])

    def test_select_engine_book_resolves_configured_book_file(self):
        entries = {"book": {"value": "books/alpha.bin", "enabled": True}}
        with patch("server._load_ini_entries", return_value=("picochess.ini", [], [], entries)):
            selected = _select_engine_book(_configured_engine_book_file())
        self.assertIsNotNone(selected)
        self.assertEqual("books/alpha.bin", selected["file"])
        self.assertEqual("Alpha", selected["label"])

    @patch("server.get_opening_books")
    def test_engine_books_are_alphabetical(self, get_opening_books):
        get_opening_books.return_value = [
            {"file": "zulu.bin", "text": "Zulu"},
            {"file": "alpha.bin", "text": "Alpha"},
            {"file": "beta.bin", "text": "beta"},
        ]

        books = _engine_book_choices()

        self.assertEqual(["Alpha", "beta", "Zulu"], [book["label"] for book in books])
        self.assertEqual([0, 1, 2], [book["index"] for book in books])


class TestServerWebAnalysisModeTransition(unittest.IsolatedAsyncioTestCase):
    async def test_play_trims_cached_and_late_engine_multipv(self):
        analysis = {
            "source": "engine",
            "depth": 18,
            "pv": ["e4"],
            "lines": [
                {"multipv": 1, "depth": 18, "pv": ["e4"]},
                {"multipv": 2, "depth": 17, "pv": ["d4"]},
                {"multipv": 3, "depth": 16, "pv": ["Nf3"]},
            ],
        }
        shared = {
            "game_info": {"interaction_mode": Mode.PONDER},
            "system_info": {"engine_name": "Texel", "engine_elo": "2200", "user_name": "Player", "user_elo": "1500"},
        }
        _apply_web_analysis_state(shared, analysis)
        display = WebDisplay(shared, asyncio.get_running_loop())

        with patch("server.EventHandler.write_to_clients") as send:
            await display.task(Message.INTERACTION_MODE(mode=Mode.NORMAL, mode_text="Play", show_ok=False))

        self.assertEqual(1, len(shared["analysis_state_engine"]["lines"]))
        published = [item.args[0] for item in send.call_args_list if item.args[0].get("event") == "Analysis"]
        self.assertEqual([shared["analysis_state_engine"]], [item["analysis"] for item in published])

        # A delayed snapshot from the previous search must not refill the cache.
        late_payload = _apply_web_analysis_state(shared, analysis)
        self.assertEqual(1, len(late_payload["lines"]))
        self.assertEqual(1, len(shared["analysis_state_engine"]["lines"]))
        self.assertEqual(3, len(analysis["lines"]))


class TestServerWebAnalysisState(unittest.TestCase):
    def test_none_analysis_clears_cached_state(self):
        shared = {
            "analysis_state": {"source": "engine", "depth": 12},
            "analysis_state_engine": {"source": "engine", "depth": 12},
            "analysis_state_tutor": {"source": "tutor", "depth": 10},
            "suppress_engine_analysis": True,
        }
        reset_calls = []

        payload = _apply_web_analysis_state(shared, None, reset_engine_analysis_state=lambda: reset_calls.append(True))

        self.assertIsNone(payload)
        self.assertNotIn("analysis_state", shared)
        self.assertNotIn("analysis_state_engine", shared)
        self.assertNotIn("analysis_state_tutor", shared)
        self.assertNotIn("suppress_engine_analysis", shared)
        self.assertTrue(shared["analysis_web_enabled"])
        self.assertEqual([True], reset_calls)

    def test_tutor_analysis_fills_missing_fen_and_preserves_engine_cache(self):
        shared = {
            "analysis_state_engine": {"source": "engine", "depth": 8},
            "last_dgt_move_msg": {"fen": "some-fen"},
        }

        payload = _apply_web_analysis_state(shared, {"source": "tutor", "depth": 14}, reset_engine_analysis_state=None)

        self.assertEqual("some-fen", payload["fen"])
        self.assertEqual(payload, shared["analysis_state_tutor"])
        self.assertEqual({"source": "engine", "depth": 8}, shared["analysis_state_engine"])

    def test_analysis_cache_preserves_multipv_lines(self):
        shared = {"analysis_state": {"source": "engine", "depth": 12, "pv": ["e4"]}}
        analysis = {
            "source": "engine",
            "depth": 18,
            "pv": ["e4", "e5"],
            "lines": [
                {"multipv": 1, "depth": 18, "score": 30, "pv": ["e4", "e5"]},
                {"multipv": 2, "depth": 17, "score": 20, "pv": ["d4", "d5"]},
                {"multipv": 3, "depth": 17, "score": 10, "pv": ["c4", "e5"]},
            ],
        }

        payload = _apply_web_analysis_state(shared, analysis)

        self.assertEqual(analysis["lines"], payload["lines"])
        self.assertEqual(payload, shared["analysis_state_engine"])
        self.assertNotIn("analysis_state", shared)


class TestServerClockState(unittest.TestCase):
    def test_clock_event_caches_text_and_running_state(self):
        shared = {}

        event = _clock_event(shared, "<span>1:00</span>", running=True)

        self.assertEqual(
            {"event": "Clock", "msg": "<span>1:00</span>", "running": True, "menu_active": False}, event
        )
        self.assertEqual("<span>1:00</span>", shared["clock_text"])
        self.assertTrue(shared["clock_running"])

    def test_clock_event_reports_shared_menu_state(self):
        menu = Mock()
        menu.inside_main_menu.return_value = True
        menu.inside_updt_menu.return_value = False

        event = _clock_event({"dgtmenu": menu}, "Mode", running=False)

        self.assertTrue(event["menu_active"])


class TestServerChannelAuth(unittest.TestCase):
    def test_linux_host_integration_is_disabled_on_desktop_ports(self):
        self.assertTrue(_supports_linux_host_integration("Linux"))
        self.assertFalse(_supports_linux_host_integration("Darwin"))
        self.assertFalse(_supports_linux_host_integration("Windows"))

    def test_high_impact_channel_actions_require_remote_auth(self):
        for action in (
            "new_engine",
            "set_engine_favorite",
            "engine_menu_sort",
            "new_engine_book",
            "new_time",
            "set_mode",
            "sys_shutdown",
            "sys_reboot",
            "sys_exit",
            "sys_update",
            "sys_update_engines",
            "eboard",
            "wifi_hotspot",
            "bt_toggle",
            "bt_fix",
        ):
            self.assertTrue(_channel_action_requires_remote_auth(action), action)

    def test_gameplay_and_web_book_actions_remain_unauthenticated(self):
        for action in (
            "move",
            "promotion",
            "new_game",
            "take_back",
            "altmove",
            "contlast",
            "new_book",
            "pause_resume",
            "restore_position_checkpoint",
            "scan_board",
            "set_position_side",
        ):
            self.assertFalse(_channel_action_requires_remote_auth(action), action)


class TestServerEngineUpdate(unittest.IsolatedAsyncioTestCase):
    async def test_engine_update_leaves_reboot_to_mainloop(self):
        handler = Mock(shared={})
        handler.get_argument.side_effect = {"action": "sys_update_engines"}.get
        with (
            patch("platform.system", return_value="Linux"),
            patch("server._require_auth_if_remote", return_value=True),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)
        fire.assert_awaited_once()
        self.assertIsInstance(fire.await_args.args[0], Event.UPDATE_ENGINES)
        self.assertEqual("web", fire.await_args.args[0].dev)


class TestServerEboardSetting(unittest.IsolatedAsyncioTestCase):
    async def test_saved_board_change_uses_host_restart_policy(self):
        selections = (("chessnut", EBoardType.CHESSNUT), ("none", EBoardType.NOEBOARD), ("dgt", EBoardType.DGT))
        for manual in (True, False):
            for selection, board in selections:
                with self.subTest(manual=manual, selection=selection):
                    menu = Mock()
                    handler = Mock(shared={"dgtmenu": menu})
                    arguments = {"action": "eboard", "type": selection}
                    handler.get_argument.side_effect = arguments.get

                    with (
                        patch("server._require_auth_if_remote", return_value=True),
                        patch("server.ModeInfo.get_eboard_type", return_value=EBoardType.DGT),
                        patch("server.write_picochess_ini", return_value=True) as write_ini,
                        patch("server.Observable.fire", new_callable=AsyncMock) as fire,
                        patch(
                            "server.eboard_change_requires_manual_restart", new_callable=AsyncMock, return_value=manual
                        ),
                    ):
                        await ChannelHandler.post(handler)

                    write_ini.assert_called_once_with("board-type", board.name.lower())
                    menu.set_board_type.assert_called_once_with(board)
                    result = handler.write.call_args.args[0]
                    self.assertEqual(board.name.lower(), result["board_type"])
                    if board != EBoardType.DGT and not manual:
                        fire.assert_awaited_once()
                        self.assertIsInstance(fire.await_args.args[0], Event.RESTART)
                    else:
                        fire.assert_not_awaited()
                    if board != EBoardType.DGT and manual:
                        self.assertIn("stop and start PicoChess", result["restart_message"])
                    else:
                        self.assertNotIn("restart_message", result)

    async def test_reverted_selection_during_service_query_does_not_restart(self):
        # DGT is active: select Chessnut, then DGT again before systemctl answers.
        service_answer = asyncio.Event()

        async def slow_service_query(_dgtpi):
            await service_answer.wait()
            return False

        def request(board_name):
            handler = Mock(shared={"dgtmenu": Mock()})
            handler.get_argument.side_effect = {"action": "eboard", "type": board_name}.get
            return handler

        chessnut, dgt = request("chessnut"), request("dgt")
        with (
            patch("server._require_auth_if_remote", return_value=True),
            patch("server.ModeInfo.get_eboard_type", return_value=EBoardType.DGT),
            patch("server.write_picochess_ini", return_value=True) as write_ini,
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
            patch("server.eboard_change_requires_manual_restart", side_effect=slow_service_query),
        ):
            first = asyncio.create_task(ChannelHandler.post(chessnut))
            await asyncio.sleep(0)
            await ChannelHandler.post(dgt)
            service_answer.set()
            await first

        self.assertEqual(("board-type", "dgt"), write_ini.call_args.args)
        fire.assert_not_awaited()
        self.assertNotIn("restart_message", chessnut.write.call_args.args[0])

    async def test_failed_save_does_not_change_menu_or_request_restart(self):
        menu = Mock()
        handler = Mock(shared={"dgtmenu": menu})
        handler.get_argument.side_effect = {"action": "eboard", "type": "none"}.get
        with (
            patch("server._require_auth_if_remote", return_value=True),
            patch("server.write_picochess_ini", return_value=False),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)
        handler.set_status.assert_called_once_with(500)
        self.assertNotIn("restart_message", handler.write.call_args.args[0])
        menu.set_board_type.assert_not_called()
        fire.assert_not_awaited()


class TestLoadGameAcknowledgement(unittest.IsolatedAsyncioTestCase):
    async def test_waiting_clients_receive_only_their_own_result(self):
        events = asyncio.Queue()

        async def load(slot):
            handler = Mock(shared={})
            handler.get_argument.side_effect = {"action": "load_game", "slot": slot, "wait": "1"}.get
            await ChannelHandler.post(handler)
            return handler.write.call_args.args[0]

        with patch("utilities.evt_queue", events):
            first = asyncio.create_task(load("1"))
            second = asyncio.create_task(load("2"))
            one = await asyncio.wait_for(events.get(), 1)
            two = await asyncio.wait_for(events.get(), 1)
            self.assertEqual("picochess_game_1.pgn", one.pgn_filename)
            two.on_complete("second")
            self.assertEqual({"gameid": "second"}, await second)
            self.assertFalse(first.done())
            one.on_complete(None)
            self.assertIn("error", await first)

    async def test_browser_load_still_returns_immediately(self):
        handler = Mock(shared={})
        handler.get_argument.side_effect = {"action": "load_game", "slot": "4"}.get
        with patch("server.Observable.fire", new_callable=AsyncMock) as fire:
            await ChannelHandler.post(handler)
        event = fire.await_args.args[0]
        self.assertEqual("last_replay.pgn", event.pgn_filename)
        self.assertFalse(hasattr(event, "on_complete"))
        handler.write.assert_not_called()


class TestServerTournamentTimeControl(unittest.IsolatedAsyncioTestCase):
    async def _post_tournament(self, tournament):
        handler = Mock()
        handler.shared = {}
        arguments = {"action": "new_time", "time_mode": "3", "tournament": tournament}
        handler.get_argument.side_effect = lambda name, default=None: arguments.get(name, default)

        with (
            patch("server._require_auth_if_remote", return_value=True),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)

        return fire.await_args.args[0].tc_init

    @staticmethod
    def _web_tournament_presets():
        """The raw values the web clock's tournament picker sends."""
        html = (Path(__file__).parents[1] / "web" / "picoweb" / "templates" / "clock.html").read_text(encoding="utf-8")
        entry = re.search(r"tournament:\s*\{.*?raw:\s*\[([^\]]*)\]", html, re.S).group(1)
        return re.findall(r"'([^']*)'", entry)

    @staticmethod
    def _dgt_tournament_presets():
        """The TimeControl arguments of DgtMenu.tc_tournaments, read from dgt/menu.py."""
        tree = ast.parse((Path(__file__).parents[1] / "dgt" / "menu.py").read_text(encoding="utf-8"))
        presets = next(
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Attribute) and target.attr == "tc_tournaments" for target in node.targets)
        )
        result = []
        for call in presets.elts:
            preset = {"blitz": 0, "fischer": 0, "moves_to_go": 0, "blitz2": 0}
            preset["mode"] = getattr(TimeMode, call.args[0].attr)
            preset.update({keyword.arg: ast.literal_eval(keyword.value) for keyword in call.keywords})
            result.append(preset)
        return result

    async def test_every_web_tournament_preset_runs_its_dgt_preset(self):
        web_presets = self._web_tournament_presets()
        dgt_presets = self._dgt_tournament_presets()
        self.assertEqual(9, len(dgt_presets))
        self.assertEqual(len(dgt_presets), len(web_presets))
        for raw, expected in zip(web_presets, dgt_presets):
            with self.subTest(raw=raw):
                tc_init = await self._post_tournament(raw)
                self.assertEqual(expected, {key: tc_init[key] for key in expected})
                self.assertGreater(TimeControl(**tc_init).clock_time[chess.WHITE], 0)


class TestServerRemoteAuthOffLoop(unittest.IsolatedAsyncioTestCase):
    async def test_pam_authenticate_runs_off_the_event_loop_thread(self):
        loop_thread = threading.current_thread()
        auth_threads = []

        def authenticate(username, password):
            auth_threads.append(threading.current_thread())
            return username == "pi" and password == "secret"

        pam_module = Mock()
        pam_module.pam.return_value.authenticate.side_effect = authenticate
        handler = Mock()
        handler.request.headers = {"Authorization": "Basic " + base64.b64encode(b"pi:secret").decode()}

        with (
            patch("server._is_local_request", return_value=False),
            patch("server.pam", pam_module),
        ):
            self.assertTrue(await _require_auth_if_remote(handler, "Settings"))

        self.assertEqual("pi", handler.current_user)
        self.assertEqual(1, len(auth_threads))
        self.assertIsNot(loop_thread, auth_threads[0])


class TestServerCrossOriginGuard(unittest.TestCase):
    @staticmethod
    def _request(method="POST", host="localhost:8080", origin=None, protocol="http", forwarded_proto=None):
        request = Mock()
        request.method = method
        request.host = host
        request.protocol = protocol
        request.headers = {} if origin is None else {"Origin": origin}
        if forwarded_proto is not None:
            request.headers["X-Forwarded-Proto"] = forwarded_proto
        return request

    def test_same_origin_and_non_browser_requests_are_allowed(self):
        self.assertFalse(_is_cross_origin_request(self._request(origin="http://localhost:8080")))
        mixed_case = self._request(host="PicoChess.local", origin="http://picochess.local")
        self.assertFalse(_is_cross_origin_request(mixed_case))
        self.assertFalse(_is_cross_origin_request(self._request()))

    def test_foreign_and_opaque_origins_are_cross_origin(self):
        self.assertTrue(_is_cross_origin_request(self._request(origin="http://evil.example")))
        self.assertTrue(_is_cross_origin_request(self._request(origin="http://localhost:9999")))
        self.assertTrue(_is_cross_origin_request(self._request(origin="null")))
        self.assertTrue(_is_cross_origin_request(self._request(origin="http://localhost:bad")))

    def test_scheme_mismatch_is_cross_origin(self):
        self.assertTrue(_is_cross_origin_request(self._request(origin="https://localhost:8080")))
        https_request = self._request(host="pico.local", origin="http://pico.local", protocol="https")
        self.assertTrue(_is_cross_origin_request(https_request))

    def test_default_ports_match_explicit_ports(self):
        for host, origin, protocol in (
            ("pico.local", "http://pico.local:80", "http"),
            ("pico.local:80", "http://pico.local", "http"),
            ("pico.local", "https://pico.local:443", "https"),
            ("[::1]", "http://[::1]:80", "http"),
        ):
            with self.subTest(host=host, origin=origin):
                self.assertFalse(_is_cross_origin_request(self._request(host=host, origin=origin, protocol=protocol)))
        self.assertTrue(_is_cross_origin_request(self._request(host="pico.local", origin="https://pico.local:80")))
        self.assertTrue(_is_cross_origin_request(self._request(host="pico.local:8080", origin="http://pico.local")))

    def test_tls_reverse_proxy_that_keeps_host(self):
        # e.g. nginx: proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto $scheme;
        proxied = self._request(host="chess.example", origin="https://chess.example", forwarded_proto="https")
        self.assertFalse(_is_cross_origin_request(proxied))
        plain_http_page = self._request(host="chess.example", origin="http://chess.example", forwarded_proto="https")
        self.assertTrue(_is_cross_origin_request(plain_http_page))
        rewritten_host = self._request(host="localhost:8080", origin="https://chess.example", forwarded_proto="https")
        self.assertTrue(_is_cross_origin_request(rewritten_host))

    def test_prepare_rejects_cross_origin_post_only(self):
        handler = Mock()
        handler.request = self._request(origin="http://evil.example")
        with self.assertRaises(tornado.web.HTTPError) as ctx:
            ServerRequestHandler.prepare(handler)
        self.assertEqual(403, ctx.exception.status_code)

        handler.request = self._request(method="GET", origin="http://evil.example")
        ServerRequestHandler.prepare(handler)
        handler.request = self._request(origin="http://localhost:8080")
        ServerRequestHandler.prepare(handler)


class TestServerModeSwitch(unittest.IsolatedAsyncioTestCase):
    async def _post_mode(self, mode_name):
        handler = Mock()
        handler.shared = {}
        arguments = {"action": "set_mode", "mode": mode_name}
        handler.get_argument.side_effect = lambda name, default=None: arguments.get(name, default)

        with (
            patch("server._require_auth_if_remote", return_value=True),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)

        fire.assert_awaited_once()
        return fire.await_args.args[0]

    async def test_analysis_selection_emits_ponder_mode_event(self):
        event = await self._post_mode("ponder")

        self.assertEqual(EventApi.SET_INTERACTION_MODE, repr(event))
        self.assertEqual(Mode.PONDER, event.mode)
        self.assertEqual("Analysis", event.mode_text.large_text)
        self.assertTrue(event.show_ok)

    async def test_play_selection_emits_normal_mode_event(self):
        event = await self._post_mode("normal")

        self.assertEqual(EventApi.SET_INTERACTION_MODE, repr(event))
        self.assertEqual(Mode.NORMAL, event.mode)
        self.assertEqual("Normal", event.mode_text.large_text)
        self.assertTrue(event.show_ok)


class TestServerRetroView(unittest.IsolatedAsyncioTestCase):
    async def test_retro_view_button_fires_next_view_event(self):
        handler = Mock()
        handler.shared = {}
        handler.get_argument.side_effect = lambda name, default=None: {"action": "rview"}.get(name, default)
        with (
            patch("server._require_auth_if_remote", return_value=True) as auth,
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)
        auth.assert_called_once()
        fire.assert_awaited_once()
        self.assertEqual(EventApi.NEXT_RETRO_VIEW, repr(fire.await_args.args[0]))


class TestServerUnsupportedHostActions(unittest.IsolatedAsyncioTestCase):
    async def test_macos_rejects_linux_system_action(self):
        handler = Mock()
        handler.shared = {}
        handler.get_argument.return_value = "sys_shutdown"

        with (
            patch("server._require_auth_if_remote", return_value=True),
            patch("server._supports_linux_host_integration", return_value=False),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            await ChannelHandler.post(handler)

        fire.assert_not_awaited()
        handler.set_status.assert_called_once_with(501)
        handler.write.assert_called_once_with(
            {"success": False, "error": "This system action is available only on Linux"}
        )


class TestServerSetPositionFromPgn(unittest.TestCase):
    def test_setup_position_event_accepts_explicit_scan_source(self):
        event = Event.SETUP_POSITION(
            fen=chess.STARTING_FEN,
            uci960=False,
            from_scan=True,
        )

        self.assertTrue(event.from_scan)

    def test_scanned_position_drops_unavailable_castling_rights(self):
        parsed = _build_scanned_setup_board(
            "8/8/8/8/8/8/4K3/7k",
            side_to_play=True,
            castling="KQkq",
            uci960_enabled=False,
        )

        self.assertTrue(parsed.is_valid())
        self.assertEqual("8/8/8/8/8/8/4K3/7k w - - 0 1", parsed.fen())

    def test_scanned_position_rejects_kingless_board(self):
        with self.assertRaisesRegex(ValueError, "No valid board position scanned"):
            _build_scanned_setup_board(
                "8/8/8/8/8/8/8/8",
                side_to_play=True,
                castling="KQkq",
                uci960_enabled=False,
            )

    def test_raw_dgt_scan_white_bottom_keeps_raw_coordinates(self):
        raw_spanish = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R"

        oriented = _orient_scanned_board_fen(
            raw_spanish,
            board_reversed=False,
            eboard_type=EBoardType.DGT,
            raw_board_fen=True,
        )

        self.assertEqual(raw_spanish, oriented)

    def test_raw_dgt_scan_black_bottom_flips_coordinates(self):
        raw_spanish = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R"

        oriented = _orient_scanned_board_fen(
            raw_spanish,
            board_reversed=True,
            eboard_type=EBoardType.DGT,
            raw_board_fen=True,
        )

        self.assertEqual("R2KQBNR/PPP1PPPP/2N5/3P4/3p2B1/5n2/ppp1pppp/rnbkqb1r", oriented)

    def test_non_dgt_scan_keeps_existing_orientation_rule(self):
        board_fen = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R"

        oriented = _orient_scanned_board_fen(
            board_fen,
            board_reversed=False,
            eboard_type=EBoardType.CHESSNUT,
            raw_board_fen=True,
        )

        self.assertEqual(board_fen, oriented)

    def test_normalized_dgt_scan_keeps_existing_orientation_rule(self):
        board_fen = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R"

        oriented = _orient_scanned_board_fen(
            board_fen,
            board_reversed=False,
            eboard_type=EBoardType.DGT,
            raw_board_fen=False,
        )

        self.assertEqual(board_fen, oriented)

    def test_retag_setup_position_side_changes_turn_only(self):
        fen = "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1"

        retagged, uci960 = _retag_setup_position_side(fen, side_to_play=False)

        self.assertFalse(uci960)
        self.assertEqual("r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R", retagged.board_fen())
        self.assertEqual(chess.BLACK, retagged.turn)
        self.assertEqual("KQkq", retagged.castling_xfen())

    def test_retag_setup_position_side_rejects_invalid_position(self):
        with self.assertRaisesRegex(ValueError, "Invalid FEN position"):
            _retag_setup_position_side("8/8/8/8/8/8/8/8 w - - 0 1", side_to_play=False)

    def test_cached_setup_position_fen_accepts_new_position_cache(self):
        shared = {
            "last_dgt_move_msg": {
                "event": "Game",
                "move": "0000",
                "fen": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1",
            }
        }

        self.assertEqual(shared["last_dgt_move_msg"]["fen"], _cached_setup_position_fen(shared))

    def test_cached_setup_position_fen_rejects_played_move_cache(self):
        shared = {
            "last_dgt_move_msg": {
                "event": "Fen",
                "move": "e1g1",
                "fen": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQ1RK1 b kq - 1 1",
            }
        }

        self.assertEqual("", _cached_setup_position_fen(shared))

    def test_web_pgn_prefix_reconstructs_selected_position_with_move_stack(self):
        pgn_text = """[Event "Example"]
[Site "?"]
[Date "2026.06.12"]
[Round "?"]
[White "White"]
[Black "Black"]
[Result "*"]

1. e4 e5 2. Nf3 *
"""
        board = chess.Board()
        for san in ("e4", "e5", "Nf3"):
            board.push_san(san)

        parsed, uci960 = _board_from_web_pgn_prefix(pgn_text, board.fen())

        self.assertFalse(uci960)
        self.assertEqual(board.fen(), parsed.fen())
        self.assertEqual(3, len(parsed.move_stack))

    def test_web_pgn_prefix_rejects_fen_mismatch(self):
        pgn_text = """[Event "Example"]
[Result "*"]

1. e4 *
"""
        wrong_board = chess.Board()
        wrong_board.push_san("d4")

        with self.assertRaisesRegex(ValueError, "does not end at the selected FEN"):
            _board_from_web_pgn_prefix(pgn_text, wrong_board.fen())

    def test_chess960_fen_validation_uses_variant_hint(self):
        board = chess.Board.from_chess960_pos(0)

        parsed, uci960 = _validate_setup_position_fen(board.fen(), uci960_hint=True)

        self.assertTrue(uci960)
        self.assertTrue(parsed.is_valid())

    def test_chess960_web_pgn_prefix_reconstructs_selected_position(self):
        board = chess.Board.from_chess960_pos(0)
        move = next(iter(board.legal_moves))
        san = board.san(move)
        board.push(move)
        pgn_text = f"""[Event "Chess960"]
[Variant "Chess960"]
[SetUp "1"]
[FEN "{chess.Board.from_chess960_pos(0).fen()}"]
[Result "*"]

1. {san} *
"""

        parsed, uci960 = _board_from_web_pgn_prefix(pgn_text, board.fen(), uci960_hint=True)

        self.assertTrue(uci960)
        self.assertEqual(board.fen(), parsed.fen())
        self.assertEqual(1, len(parsed.move_stack))


class TestServerBoardScan(unittest.IsolatedAsyncioTestCase):
    class Request:
        shared = {
            "dgt_fen": "8/8/8/8/8/8/4K3/7k",
            "dgt_fen_raw": False,
        }

        @staticmethod
        def get_argument(_name, default=None):
            return default

    async def test_scan_event_is_marked_for_snapshot_preservation(self):
        with (
            patch("server.ModeInfo.get_eboard_type", return_value=EBoardType.DGT),
            patch("server.Observable.fire", new_callable=AsyncMock) as fire,
        ):
            result = await ChannelHandler.process_board_scan(self.Request())

        self.assertEqual("8/8/8/8/8/8/4K3/7k w - - 0 1", result)
        event = fire.await_args.args[0]
        self.assertTrue(event.from_scan)
        self.assertEqual(result, event.fen)
