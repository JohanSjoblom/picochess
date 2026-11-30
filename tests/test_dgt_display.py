import asyncio
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import chess
from board_position import compute_legal_fens
from mainloop import MainLoop

from dgt.api import Dgt, Event, Message
from dgt.display import DgtDisplay
from dgt.menu import DgtMenu, MenuState
from dgt.translate import DgtTranslate
from dgt.util import ClockSide, EBoard, GameResult, Mode, PicoCoach, PicoComment, PlayMode, TimeMode
from pgn import ModeInfo
from timecontrol import TimeControl
from uci.engine_provider import EngineProvider
from uci.read import read_engine_ini


class TestSerialClockReconnectOrder(unittest.IsolatedAsyncioTestCase):
    async def test_clock_version_keeps_running_side_after_resume(self):
        await self._check_reconnect_order(version_first=False)

    async def test_clock_resume_after_clock_version(self):
        await self._check_reconnect_order(version_first=True)

    async def test_clock_version_keeps_paused_game_stopped(self):
        clock = TimeControl(mode=TimeMode.BLITZ, blitz=5)
        display = DgtDisplay(DummyTranslate(), DummyMenu(), clock, asyncio.get_running_loop())
        display._exit_display = AsyncMock()
        version = Message.DGT_CLOCK_VERSION(main=2, sub=2, dev="ser", text=SimpleNamespace(devs={"ser"}))
        start = Message.CLOCK_START(turn=chess.WHITE, tc_init=clock.get_parameters(), devs={"ser", "web"})
        with patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock) as fire:
            await display._process_message(start)
            await display._process_message(Message.CLOCK_STOP(devs={"ser", "web"}))
            await display._process_message(version)
        starts = [call.args[0] for call in fire.await_args_list if isinstance(call.args[0], Dgt.CLOCK_START)]
        self.assertEqual(ClockSide.NONE, starts[-1].side)

    async def _check_reconnect_order(self, version_first):
        clock = TimeControl(mode=TimeMode.BLITZ, blitz=5)
        display = DgtDisplay(DummyTranslate(), DummyMenu(), clock, asyncio.get_running_loop())
        display._exit_display = AsyncMock()
        version = Message.DGT_CLOCK_VERSION(main=2, sub=2, dev="ser", text=SimpleNamespace(devs={"ser"}))
        start = Message.CLOCK_START(turn=chess.WHITE, tc_init=clock.get_parameters(), devs={"ser", "web"})
        with patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock) as fire:
            await display._process_message(Message.CLOCK_STOP(devs={"ser", "web"}))
            if version_first:
                await display._process_message(version)
                await display._process_message(start)
            else:
                await display._process_message(start)
                await display._process_message(version)
        starts = [call.args[0] for call in fire.await_args_list if isinstance(call.args[0], Dgt.CLOCK_START)]
        self.assertEqual(ClockSide.LEFT, starts[-1].side)


class TestVariantFenPresentation(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.display = DgtDisplay(DummyTranslate(), DummyMenu(), TimeControl(), self.loop)

    def test_atomic_replay_starts_from_custom_game_root(self):
        root_fen = "4k3/8/8/8/8/8/8/R3K3 b Q - 0 1"
        game = chess.Board(root_fen)
        game.push_uci("e8e7")
        game.push_uci("a1a2")
        self.display._current_variant = "atomic"

        variant, presented_fen = self.display._variant_fen_from_game(game)

        expected = chess.variant.AtomicBoard(root_fen)
        expected.push_uci("e8e7")
        expected.push_uci("a1a2")
        self.assertEqual("atomic", variant)
        self.assertEqual(expected.fen(), presented_fen)


START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
PGNREPLAY_MODE_FEN = "rnbqkbnr/pppppppp/8/1Q6/8/8/PPPPPPPP/RNBQKBNR"


class DummyTranslate:
    language = "en"
    capital = False
    notation = False

    def text(self, *_args, **_kwargs):
        return SimpleNamespace(
            large_text="",
            medium_text="",
            small_text="",
            web_text="",
            wait=False,
            beep=None,
            maxtime=0,
        )

    def bl(self, *_args, **_kwargs):
        return None


class DummyMenu:
    def __init__(self):
        self.tc_fixed_map = {}
        self.tc_blitz_map = {}
        self.tc_fisch_map = {}
        self.all_books = []
        self.installed_engines = []
        self.remote_engine = False
        self._dgt_fen = ""
        self._flip_board = False
        self._engine_has_960 = False
        self._engine_rdisplay = False
        self._mode = Mode.PONDER

    def set_position_reverse_flipboard(self, flip_board, _play_mode):
        self._flip_board = flip_board

    def get_flip_board(self):
        return self._flip_board

    def get_dgt_fen(self):
        return self._dgt_fen

    def set_dgt_fen(self, fen):
        self._dgt_fen = fen

    def get_engine_has_960(self):
        return self._engine_has_960

    def get_engine_rdisplay(self):
        return self._engine_rdisplay

    def get_mode(self):
        return self._mode


class TestDgtDisplayStartPositionRouting(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        ModeInfo.set_game_ending(result="*")
        self.addCleanup(lambda: ModeInfo.set_game_ending(result="*"))
        self.menu = DummyMenu()
        self.display = DgtDisplay(
            dgttranslate=DummyTranslate(),
            dgtmenu=self.menu,
            time_control=TimeControl(mode=TimeMode.FIXED, fixed=0),
            loop=loop,
        )
        self.display.play_mode = PlayMode.USER_WHITE

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_standard_start_position_triggers_new_game(self, observable_fire):
        self.display.last_pos_start = False

        await self.display._process_fen(Message.DGT_FEN(fen=chess.STARTING_BOARD_FEN, raw=False))

        event = observable_fire.await_args.args[0]
        self.assertIsInstance(event, Event.NEW_GAME)
        self.assertEqual(518, event.pos960)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_kings_lifted_from_the_start_position_stay_board_positions(self, observable_fire):
        fens = (
            "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR",
            "rnbq1bnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR",
            "rnbq1bnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR",
            chess.STARTING_BOARD_FEN,
        )
        with patch("dgt.api.monotonic", side_effect=[0, 1, 2, 3, 4]):
            await self.display._process_fen(Message.DGT_FEN(fen=chess.STARTING_BOARD_FEN, raw=True))
            observable_fire.reset_mock()
            for fen in fens:
                await self.display._process_fen(Message.DGT_FEN(fen=fen, raw=True))
        events = [call.args[0] for call in observable_fire.await_args_list]
        self.assertEqual(list(fens), [event.fen for event in events if isinstance(event, Event.FEN)])
        self.assertEqual(len(fens), len(events))  # no New Game
        self.assertFalse(any(event.artwork_lift_return for event in events))

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_physical_king_lift_at_start_confirms_one_return(self, observable_fire):
        start = chess.STARTING_BOARD_FEN
        lifted = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR"
        with patch("dgt.api.monotonic", side_effect=[0, 0.1, 1, 1.1, 1.25, 1.3]):
            for fen in (start, start, lifted, lifted, start, start):
                await self.display._process_fen(Message.DGT_FEN(fen=fen, raw=True))

        initial, lift, restored = [call.args[0] for call in observable_fire.await_args_list]
        self.assertIsInstance(initial, Event.NEW_GAME)
        self.assertEqual(lifted, lift.fen)
        self.assertFalse(lift.artwork_lift_return)
        self.assertEqual(start, restored.fen)
        self.assertTrue(restored.artwork_lift_return)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_lift_timing_is_independent_of_display_queue_delays(self, observable_fire):
        start = chess.STARTING_BOARD_FEN
        lifted = start.replace("RNBQKBNR", "RNBQ1BNR")
        self.menu.inside_updt_menu = lambda: False
        for return_time, processing_gap, expected in ((1.01, 0.25, False), (1.25, 0.05, True)):
            with self.subTest(return_time=return_time), patch("dgt.api.monotonic") as clock:
                self.display._reset_artwork_lift()
                self.menu.set_dgt_fen("")
                messages = []
                for timestamp, fen in ((0, start), (1, lifted), (return_time, start)):
                    clock.return_value = timestamp
                    messages.append(Message.DGT_FEN(fen=fen, raw=True))
                for index, message in enumerate(messages):
                    clock.return_value = 20 + index * processing_gap
                    await self.display._process_message(message)
                self.assertEqual(observable_fire.await_args.args[0].artwork_lift_return, expected)

    def test_software_fen_has_creation_timestamp(self):
        with patch("dgt.api.monotonic", return_value=42.5):
            message = Message.DGT_FEN(fen=chess.STARTING_BOARD_FEN, raw=False)
        self.assertEqual(message.timestamp, 42.5)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_incomplete_physical_gestures_do_not_confirm_a_return(self, observable_fire):
        start = chess.STARTING_BOARD_FEN
        lifted = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR"
        other_piece_removed = "rnbq1bnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQ1BNR"
        for case in ("short", "expired", "intervening change", "software input", "disconnect"):
            with self.subTest(case=case), patch("dgt.api.monotonic") as clock:
                self.display._reset_artwork_lift()
                observable_fire.reset_mock()
                clock.return_value = 0
                await self.display._process_fen(Message.DGT_FEN(fen=start, raw=True))
                clock.return_value = 1
                await self.display._process_fen(Message.DGT_FEN(fen=lifted, raw=True))
                clock.return_value = 1.25
                if case == "intervening change":
                    await self.display._process_fen(Message.DGT_FEN(fen=other_piece_removed, raw=True))
                elif case == "software input":
                    await self.display._process_fen(Message.DGT_FEN(fen=lifted, raw=False))
                elif case == "disconnect":
                    await self.display._process_message(Message.EBOARD_CONNECTION(connected=False))
                clock.return_value = {"short": 1.1, "expired": 17}.get(case, 1.5)
                await self.display._process_fen(Message.DGT_FEN(fen=start, raw=True))

                event = observable_fire.await_args.args[0]
                self.assertIsInstance(event, Event.FEN)
                self.assertEqual(start, event.fen)
                self.assertFalse(event.artwork_lift_return)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_ended_game_start_position_triggers_new_game(self, observable_fire):
        ModeInfo.set_game_ending(result="0-1")
        self.display.last_pos_start = False

        await self.display._process_fen(Message.DGT_FEN(fen=chess.STARTING_BOARD_FEN, raw=False))

        event = observable_fire.await_args.args[0]
        self.assertIsInstance(event, Event.NEW_GAME)
        self.assertEqual(518, event.pos960)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_different_chess960_start_still_triggers_new_game(self, observable_fire):
        self.menu._engine_has_960 = True
        self.display.last_pos_start = False
        chess960_fen = chess.Board.from_chess960_pos(0).board_fen()

        await self.display._process_fen(Message.DGT_FEN(fen=chess960_fen, raw=False))

        event = observable_fire.await_args.args[0]
        self.assertIsInstance(event, Event.NEW_GAME)
        self.assertEqual(0, event.pos960)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_start_position_without_move_history_still_triggers_new_game(self, observable_fire):
        self.display.last_pos_start = False

        await self.display._process_fen(Message.DGT_FEN(fen=chess.STARTING_BOARD_FEN, raw=False))

        event = observable_fire.await_args.args[0]
        self.assertIsInstance(event, Event.NEW_GAME)
        self.assertEqual(518, event.pos960)

    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_early_legal_move_is_retried_after_engine_move(self, observable_fire):
        # dgt.display and mainloop share the Observable class, so one mock sees both.
        early_fen = "r1bqkbnr/pppp1ppp/2n5/3Pp3/4P3/8/PPP2PPP/RNBQKBNR"
        await self.display._process_fen(Message.DGT_FEN(fen=early_fen, raw=False))
        self.assertEqual(1, observable_fire.await_count)

        # The board sends the position only once; the retry must not wait for another scan.
        controller = object.__new__(MainLoop)
        controller.state = SimpleNamespace(
            error_fen=early_fen, legal_fens=[early_fen], dgtmenu=self.menu, game=chess.Board()
        )
        await controller._retry_early_user_fen()

        self.assertEqual(2, observable_fire.await_count)
        event = observable_fire.await_args.args[0]
        self.assertIsInstance(event, Event.FEN)
        self.assertEqual(early_fen, event.fen)
        # A repeated scan of the same position is still ignored by the display.
        await self.display._process_fen(Message.DGT_FEN(fen=early_fen, raw=False))
        self.assertEqual(2, observable_fire.await_count)

    @patch("mainloop.Observable.fire", new_callable=AsyncMock)
    async def test_early_move_retry_skips_newer_or_illegal_scan(self, mainloop_fire):
        controller = object.__new__(MainLoop)
        early_fen = "r1bqkbnr/pppp1ppp/2n5/3Pp3/4P3/8/PPP2PPP/RNBQKBNR"
        controller.state = SimpleNamespace(
            error_fen=early_fen, legal_fens=[], dgtmenu=self.menu
        )
        self.menu.set_dgt_fen(early_fen)
        await controller._retry_early_user_fen()
        mainloop_fire.assert_not_awaited()

        controller.state.legal_fens = [early_fen]
        self.menu.set_dgt_fen("newer scan")
        await controller._retry_early_user_fen()
        mainloop_fire.assert_not_awaited()

        controller.state.error_fen = None
        self.menu.set_dgt_fen(early_fen)
        await controller._retry_early_user_fen()
        mainloop_fire.assert_not_awaited()

    async def _queue_early_move_retry(self, before_fen, early_fen):
        """Queue a retry for early_fen after 1.e4 e6, as mainloop does after the engine move."""
        game = chess.Board()
        for move in ("e2e4", "e7e6"):
            game.push_uci(move)
        with patch("dgt.display.Observable.fire", new_callable=AsyncMock):
            await self.display._process_fen(Message.DGT_FEN(fen=before_fen, raw=False))
            await self.display._process_fen(Message.DGT_FEN(fen=early_fen, raw=False))
        controller = object.__new__(MainLoop)
        controller.state = SimpleNamespace(
            error_fen=early_fen,
            legal_fens=[early_fen],
            dgtmenu=self.menu,
            game=game,
            position_checkpoint_restore_pending=False,
        )
        controller.process_fen = AsyncMock()
        with patch("mainloop.Observable.fire", new_callable=AsyncMock) as mainloop_fire:
            await controller._retry_early_user_fen()
        event = mainloop_fire.await_args.args[0]
        self.assertIsInstance(event, Event.FEN)
        self.assertTrue(event.retry)
        self.assertEqual(game.fen(), event.source_fen)
        return controller, event

    async def test_queued_early_move_retry_is_processed(self):
        after_e6 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR"
        after_nf3 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/5N2/PPPP1PPP/RNBQKB1R"
        controller, event = await self._queue_early_move_retry(after_e6, after_nf3)

        await controller.process_main_events(event)

        controller.process_fen.assert_awaited_once_with(after_nf3, controller.state, False)

    async def test_queued_early_move_retry_dropped_when_piece_put_back(self):
        # 1.e4 e6 2.Nf3 seen early; the knight goes back to g1 after the retry was
        # queued but before it is handled.
        after_e6 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR"
        after_nf3 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/5N2/PPPP1PPP/RNBQKB1R"
        controller, event = await self._queue_early_move_retry(after_e6, after_nf3)

        with patch("dgt.display.Observable.fire", new_callable=AsyncMock):
            await self.display._process_fen(Message.DGT_FEN(fen=after_e6, raw=False))
        await controller.process_main_events(event)

        controller.process_fen.assert_not_awaited()

    async def test_queued_early_move_retry_dropped_when_game_changed(self):
        after_e6 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR"
        after_nf3 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/5N2/PPPP1PPP/RNBQKB1R"
        controller, event = await self._queue_early_move_retry(after_e6, after_nf3)

        controller.state.legal_fens = []
        await controller.process_main_events(event)

        controller.process_fen.assert_not_awaited()

    async def test_queued_early_move_retry_dropped_when_source_position_changed(self):
        # g1f3 is queued after 1.e4 e6, then the game is replaced by one with the knight
        # on e5. The same final placement is legal from there too (Ne5-f3), so only the
        # source position shows that the retry no longer applies.
        after_e6 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/8/PPPP1PPP/RNBQKBNR"
        after_nf3 = "rnbqkbnr/pppp1ppp/4p3/8/4P3/5N2/PPPP1PPP/RNBQKB1R"
        controller, event = await self._queue_early_move_retry(after_e6, after_nf3)

        knight_e5 = chess.Board("rnbqkbnr/pppp1ppp/4p3/4N3/4P3/8/PPPP1PPP/RNBQKB1R w KQkq - 0 3")
        controller.state.game = knight_e5
        controller.state.legal_fens = compute_legal_fens(knight_e5)
        self.assertIn(after_nf3, controller.state.legal_fens)
        self.assertEqual(after_nf3, self.menu.get_dgt_fen())
        await controller.process_main_events(event)

        controller.process_fen.assert_not_awaited()


class TestDgtDisplay(unittest.IsolatedAsyncioTestCase):
    def create_display(self, board_connected=None) -> DgtDisplay:
        with patch("platform.machine", return_value=".." + os.sep + "tests"), patch("subprocess.run"):
            EngineProvider.modern_engines = read_engine_ini(filename="engines.ini")
            EngineProvider.retro_engines = read_engine_ini(filename="retro.ini")
            EngineProvider.favorite_engines = read_engine_ini(filename="favorites.ini")
            EngineProvider.installed_engines = list(
                EngineProvider.modern_engines + EngineProvider.retro_engines + EngineProvider.favorite_engines
            )

            trans = DgtTranslate("none", 0, "en", "version")
            menu = DgtMenu(
                clockside="",
                disable_confirm=False,
                ponder_interval=0,
                user_voice="",
                comp_voice="",
                speed_voice=0,
                enable_capital_letters=False,
                disable_short_move=False,
                log_file="",
                engine_server=None,
                rol_disp_norm=False,
                volume_voice=0,
                board_type=EBoard.DGT,
                theme_type="dark",
                rspeed=1.0,
                rsound=True,
                rdisplay=False,
                rwindow=False,
                rol_disp_brain=False,
                show_enginename=False,
                picocoach=PicoCoach.COACH_OFF,
                picowatcher=False,
                picoexplorer=False,
                picocomment=PicoComment.COM_OFF,
                picocomment_prob=0,
                contlast=False,
                altmove=False,
                dgttranslate=trans,
            )

        return DgtDisplay(
            trans,
            menu,
            TimeControl(),
            asyncio.get_running_loop(),
            board_connected=board_connected,
        )

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_picotutor_message_uses_requested_display_duration(self, dispatch_fire):
        display = self.create_display()

        await display._process_message(
            Message.PICOTUTOR_MSG(eval_str="THREATNf3", display_maxtime=5.0)
        )

        dispatched_text = dispatch_fire.await_args.args[0]
        self.assertEqual(5.0, dispatched_text.maxtime)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_short_picotutor_message_keeps_translation_duration(self, dispatch_fire):
        display = self.create_display()

        await display._process_message(Message.PICOTUTOR_MSG(eval_str="!"))

        dispatched_text = dispatch_fire.await_args.args[0]
        self.assertEqual(1.0, dispatched_text.maxtime)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_exit_menu_restores_time_without_a_pending_engine_move(self, dispatch_fire):
        display = self.create_display()
        display.dgtmenu.set_mode(Mode.NORMAL)

        await display._process_message(Message.EXIT_MENU())

        dispatch_fire.assert_awaited_once()
        restored = dispatch_fire.await_args.args[0]
        self.assertIsInstance(restored, Dgt.DISPLAY_TIME)
        self.assertTrue(restored.force)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_exit_menu_keeps_a_pending_engine_move_authoritative(self, dispatch_fire):
        display = self.create_display()
        display.dgtmenu.set_mode(Mode.NORMAL)
        display.play_move = chess.Move.from_uci("e7e5")
        display.play_fen = chess.Board().fen()
        display.play_turn = chess.BLACK

        await display._process_message(Message.EXIT_MENU())

        self.assertEqual(2, dispatch_fire.await_count)
        lights, restored = (call.args[0] for call in dispatch_fire.await_args_list)
        self.assertIsInstance(lights, Dgt.LIGHT_SQUARES)
        self.assertEqual("e7e5", lights.uci_move)
        self.assertIsInstance(restored, Dgt.DISPLAY_MOVE)
        self.assertEqual(display.play_move, restored.move)

    @patch("dgt.display.Rev2Info.get_web_only", return_value=True)
    async def test_web_only_analysis_text_gives_the_clock_a_readable_score(self, _web_only):
        # A DGT3000 on a DGT board runs in "web only" mode and shows medium_text; it used to
        # get the raw centipawns, e.g. "42" for 0.42 (#539).
        display = self.create_display()
        display.hint_move = chess.Move.from_uci("g1f3")
        display.hint_fen = chess.STARTING_FEN

        for centipawns, depth, medium, small in (
            (42, 4, " 4  0.42", " 4 042"),
            (-153, 12, "12 -1.53", "12-153"),
            (1287, 10, "10 12.87", "10 999"),
        ):
            with self.subTest(centipawns=centipawns):
                display.depth = depth
                display.score = display.dgttranslate.text("N10_score", centipawns)
                for text in (display._combine_depth_and_score_and_hint(), display._combine_depth_and_score()):
                    self.assertEqual(medium, text.medium_text)
                    self.assertEqual(small, text.small_text)
                    self.assertIn("{:.2f}".format(centipawns / 100), text.web_text or text.large_text)
                # The stored raw score is not changed.
                self.assertEqual(str(centipawns).rjust(8), display.score.medium_text)

        display.score = display.dgttranslate.text("N10_mate", "3")
        mate_text = display.score.medium_text
        self.assertEqual(mate_text, display._combine_depth_and_score_and_hint().medium_text)

    @patch("dgt.display.Rev2Info.get_web_only", return_value=True)
    async def test_web_only_analysis_hint_uses_the_variant_board(self, _web_only):
        # A 3check FEN carries a "+3+3" field that a standard chess.Board cannot parse.
        display = self.create_display()
        display._current_variant = "3check"
        display.hint_move = chess.Move.from_uci("g1f3")
        display.hint_fen = chess.variant.ThreeCheckBoard().fen()
        display.depth = 6
        display.score = display.dgttranslate.text("N10_score", 42)

        self.assertIn("Nf3", display._combine_depth_and_score_and_hint().web_text)

        # A hint that does not fit the board shows no move instead of raising every second.
        display.hint_move = chess.Move.from_uci("e3e4")
        self.assertIn(" - ", display._combine_depth_and_score_and_hint().web_text)

    @patch("dgt.display.Rev2Info.get_web_only", return_value=True)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_web_only_analysis_rotates_the_standalone_clock_to_the_pv(self, dispatch_fire, _web_only):
        display = self.create_display()
        display.dgtmenu.set_mode(Mode.PONDER)
        display.dgtmenu.set_ponder_interval(2)
        display.hint_move = chess.Move.from_uci("g1f3")
        display.hint_fen = chess.STARTING_FEN
        display.hint_turn = chess.WHITE
        display.depth = 6
        display.score = display.dgttranslate.text("N10_score", -325)

        await display._process_once_per_second()

        dispatch_fire.assert_awaited_once()
        score_text = dispatch_fire.await_args.args[0]
        self.assertIsInstance(score_text, Dgt.DISPLAY_TEXT)
        self.assertEqual(" 6 -3.25", score_text.medium_text)
        self.assertIn("ser", score_text.devs)
        self.assertIn("web", score_text.devs)

        dispatch_fire.reset_mock()
        display.show_move_or_value = display.dgtmenu.get_ponderinterval()

        await display._process_once_per_second()

        self.assertEqual(2, dispatch_fire.await_count)
        web_text, clock_move = (call.args[0] for call in dispatch_fire.await_args_list)
        self.assertIsInstance(web_text, Dgt.DISPLAY_TEXT)
        self.assertEqual({"web"}, web_text.devs)
        self.assertIn("Nf3", web_text.web_text)
        self.assertIsInstance(clock_move, Dgt.DISPLAY_MOVE)
        self.assertEqual(chess.Move.from_uci("g1f3"), clock_move.move)
        self.assertEqual({"ser"}, clock_move.devs)

    @patch("dgt.display.Rev2Info.get_web_only", return_value=True)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_web_only_kibitz_does_not_rotate_to_the_pv(self, dispatch_fire, _web_only):
        display = self.create_display()
        display.dgtmenu.set_mode(Mode.KIBITZ)
        display.dgtmenu.set_ponder_interval(1)
        display.show_move_or_value = 1
        display.hint_move = chess.Move.from_uci("g1f3")
        display.hint_fen = chess.STARTING_FEN

        await display._process_once_per_second()

        self.assertFalse(
            any(isinstance(call.args[0], Dgt.DISPLAY_MOVE) for call in dispatch_fire.await_args_list)
        )

    @patch("dgt.display.Rev2Info.get_web_only", return_value=False)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_dgtpi_analysis_keeps_its_existing_pv_rotation(self, dispatch_fire, _web_only):
        display = self.create_display()
        display.dgtmenu.set_mode(Mode.PONDER)
        display.dgtmenu.set_ponder_interval(2)
        display.show_move_or_value = 2
        display.hint_move = chess.Move.from_uci("g1f3")
        display.hint_fen = chess.STARTING_FEN
        display.hint_turn = chess.WHITE

        await display._process_once_per_second()

        dispatch_fire.assert_awaited_once()
        clock_move = dispatch_fire.await_args.args[0]
        self.assertIsInstance(clock_move, Dgt.DISPLAY_MOVE)
        self.assertEqual({"ser", "i2c", "web"}, clock_move.devs)

    @patch("dgt.display.asyncio.sleep", new_callable=AsyncMock)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_koth_engine_win_remains_visible(self, dispatch_fire, _sleep):
        display = self.create_display()

        await display._process_message(
            Message.GAME_ENDS(
                tc_init={},
                result=GameResult.KOTH_BLACK,
                play_mode=PlayMode.USER_WHITE,
                game=chess.Board(),
                mode=Mode.NORMAL,
            )
        )

        result_text = dispatch_fire.await_args_list[-1].args[0]
        self.assertEqual("King in center. 0-1", result_text.web_text)
        self.assertEqual(0, result_text.maxtime)
        self.assertTrue(result_text.wait)

    @patch("dgt.display.Rev2Info.get_web_only", return_value=False)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_ponder_rotation_keeps_game_result_visible(self, dispatch_fire, _web_only):
        display = self.create_display()
        display._inside_main_menu = Mock(return_value=False)
        display.dgtmenu.set_mode(Mode.PONDER)
        display.dgtmenu.set_ponder_interval(1)
        display.depth = 40
        display.score = display.dgttranslate.text("N10_mate", "1")
        ModeInfo.set_game_ending(result="1-0")
        self.addCleanup(lambda: ModeInfo.set_game_ending(result="*"))

        await display._process_once_per_second()

        dispatch_fire.assert_not_awaited()

        ModeInfo.set_game_ending(result="*")
        await display._process_once_per_second()

        dispatch_fire.assert_awaited_once()

    @patch("mainloop.DisplayMsg.show", new_callable=AsyncMock)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_flexible_ponder_setup_clears_result_and_resumes_rotation(
        self, dispatch_fire, _display_show
    ):
        controller = object.__new__(MainLoop)
        previous_game = chess.Board("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
        state = SimpleNamespace(
            error_fen=chess.STARTING_BOARD_FEN,
            kings_lifted_fen="",
            fen_timer_running=True,
            get_board_fen=previous_game.board_fen,
            set_position_ack_target_fen=None,
            position_checkpoint_restore_pending=False,
            interaction_mode=Mode.PONDER,
            flag_flexible_ponder=True,
            coach_triggered=False,
            newgame_happened=False,
            flag_startup=False,
            game=previous_game,
            dgtmenu=SimpleNamespace(
                get_picocoach=Mock(return_value=PicoCoach.COACH_OFF)
            ),
            variant="standard",
            sync_variant_board=Mock(),
            best_sent_depth=SimpleNamespace(reset=Mock()),
            done_computer_fen="stale",
            done_move=chess.Move.from_uci("h8g8"),
            pb_move=chess.Move.from_uci("h8g8"),
            searchmoves=SimpleNamespace(reset=Mock()),
            game_declared=True,
            legal_fens=[],
            legal_fens_after_cmove=[],
            last_legal_fens=[],
            set_position_ack_pending=False,
        )
        state.get_variant_board = lambda: state.game
        state.engine_board_copy = lambda: state.game.copy()
        state.new_game_msg = Mock(return_value=object())
        controller.state = state
        controller.engine = SimpleNamespace(newgame=AsyncMock())
        controller._update_variant_shared = Mock()
        controller.set_picotutor_position = AsyncMock()
        controller._start_or_stop_analysis_as_needed = AsyncMock()
        ModeInfo.set_game_ending(result="1-0")
        self.addCleanup(lambda: ModeInfo.set_game_ending(result="*"))

        await controller.expired_fen_timer()

        self.assertEqual("*", ModeInfo.get_game_ending())
        display = self.create_display()
        display._inside_main_menu = Mock(return_value=False)
        display.dgtmenu.set_mode(Mode.PONDER)
        display.dgtmenu.set_ponder_interval(1)
        display.depth = 12
        display.score = display.dgttranslate.text("N10_score", 25)
        await display._process_once_per_second()
        dispatch_fire.assert_awaited()

    @patch("mainloop.DisplayMsg.show", new_callable=AsyncMock)
    async def test_ponder_side_change_clears_recorded_result(self, _display_show):
        controller = object.__new__(MainLoop)
        state = SimpleNamespace(
            position_mode=False,
            fen_timer_running=False,
            game=chess.Board(),
            dgtmenu=SimpleNamespace(get_dgt_fen=Mock(return_value="")),
            stop_fen_timer=Mock(),
            error_fen="stale",
            fen_error_occured=True,
            best_sent_depth=SimpleNamespace(reset=Mock()),
            done_computer_fen="stale",
            done_move=chess.Move.from_uci("e2e4"),
            pb_move=chess.Move.from_uci("e2e4"),
            searchmoves=SimpleNamespace(reset=Mock()),
            game_declared=True,
            takeback_active=True,
            automatic_takeback=True,
            legal_fens=[],
            legal_fens_after_cmove=[],
            last_legal_fens=[],
        )
        state.get_board_fen = state.game.board_fen
        state.set_ponder_turn = lambda turn: setattr(state.game, "turn", turn) is None
        state.engine_board_copy = lambda: state.game.copy()
        state.new_game_msg = Mock(return_value=object())
        controller.state = state
        controller.board_type = EBoard.NOEBOARD
        controller.engine = SimpleNamespace(newgame=AsyncMock())
        controller._start_or_stop_analysis_as_needed = AsyncMock()
        ModeInfo.set_game_ending(result="0-1")
        self.addCleanup(lambda: ModeInfo.set_game_ending(result="*"))

        await controller._set_ponder_turn(chess.BLACK)

        self.assertEqual("*", ModeInfo.get_game_ending())
        self.assertEqual(chess.BLACK, state.game.turn)

    @patch("dgt.menu.DispatchDgt.fire", new_callable=AsyncMock)
    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_position_scan_uses_physical_fen_after_early_move_retry(
        self, observable_fire, _dispatch_fire
    ):
        display = self.create_display()
        early_fen = "r1bqkbnr/pppp1ppp/2n5/3Pp3/4P3/8/PPP2PPP/RNBQKBNR"
        await display._process_fen(Message.DGT_FEN(fen=early_fen, raw=False))
        controller = object.__new__(MainLoop)
        controller.state = SimpleNamespace(
            error_fen=early_fen, legal_fens=[early_fen], dgtmenu=display.dgtmenu, game=chess.Board()
        )
        with patch("mainloop.Observable.fire", new_callable=AsyncMock):
            await controller._retry_early_user_fen()

        display.dgtmenu.state = MenuState.POS_READ
        observable_fire.reset_mock()
        await display.dgtmenu.main_down()

        self.assertEqual(early_fen, display.dgtmenu.get_dgt_fen())
        setup = observable_fire.await_args.args[0]
        self.assertIsInstance(setup, Event.SETUP_POSITION)
        self.assertEqual(early_fen, setup.fen.split()[0])

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_middle_button_in_position_menu_sets_up_position(self, observable_fire, dispatch_fire):
        display = self.create_display()
        display.dgtmenu.set_dgt_fen(chess.STARTING_BOARD_FEN)
        display.dgtmenu.state = MenuState.POS

        await display._process_button2("ser")

        events = [call.args[0] for call in observable_fire.await_args_list]
        self.assertIsInstance(events[0], Event.SETUP_POSITION)
        self.assertIsInstance(events[-1], Event.EXIT_MENU)
        dispatch_fire.assert_not_awaited()

    @staticmethod
    def no_eboard_message():
        text = SimpleNamespace(
            web_text="no DGT e-Board/",
            large_text="DGT eBoard/",
            medium_text="DGT/",
            small_text="/",
            wait=True,
            beep=False,
            maxtime=0.1,
            devs={"i2c", "web"},
        )
        return Message.DGT_NO_EBOARD_ERROR(text=text)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_stale_no_eboard_spinner_is_discarded_after_connection(self, dispatch_fire):
        display = self.create_display(board_connected=lambda: True)

        await display._process_message(self.no_eboard_message())

        dispatch_fire.assert_not_awaited()

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_no_eboard_spinner_is_displayed_while_disconnected(self, dispatch_fire):
        display = self.create_display(board_connected=lambda: False)
        message = self.no_eboard_message()

        await display._process_message(message)

        dispatch_fire.assert_awaited_once_with(message.text)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_lost_on_time_remains_until_next_display_action(self, dispatch_fire):
        display = self.create_display()
        text = SimpleNamespace(maxtime=1)
        display.dgttranslate.text = Mock(return_value=text)

        await display._process_message(Message.LOST_ON_TIME())

        self.assertEqual(0, text.maxtime)
        dispatch_fire.assert_awaited_once_with(text)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_loaded_mame_capabilities_are_shown_as_timed_retro_info(self, dispatch_fire):
        display = self.create_display()

        await display._process_message(Message.ENGINE_RETRO_INFO(features="pos + edit + info"))

        text = dispatch_fire.await_args.args[0]
        self.assertEqual("Engine-Features:pos + edit + info", text.web_text)
        self.assertEqual("pos + ed", text.medium_text)
        self.assertFalse(text.beep)
        self.assertEqual(3, text.maxtime)
        self.assertFalse(text.wait)

    @patch("dgt.display.asyncio.sleep", new_callable=AsyncMock)
    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_board_connection_restores_cached_startup_engine_name(self, dispatch_fire, _sleep):
        display = self.create_display(board_connected=lambda: True)
        engine_name = SimpleNamespace(
            web_text="Stockfish",
            large_text="Stockfish",
            medium_text="Stockfsh",
            small_text="Stockf",
        )

        await display._process_message(Message.ENGINE_NAME(engine_name=engine_name))
        dispatch_fire.reset_mock()
        connection_text = SimpleNamespace(
            web_text="BT e-Board",
            large_text="BT e-Board",
            medium_text="BT board",
            small_text="ok bt",
            wait=True,
            beep=False,
            maxtime=1.1,
            devs={"i2c", "web"},
        )

        await display._process_message(Message.DGT_EBOARD_VERSION(text=connection_text, channel="BT"))

        self.assertEqual(3, dispatch_fire.await_count)
        self.assertIs(connection_text, dispatch_fire.await_args_list[0].args[0])
        self.assertEqual("DGT_DISPLAY_TIME", repr(dispatch_fire.await_args_list[1].args[0]))
        restored = dispatch_fire.await_args_list[2].args[0]
        self.assertEqual("Stockfish", restored.web_text)
        self.assertEqual({"i2c", "web"}, restored.devs)
        self.assertTrue(restored.wait)
        self.assertIsNone(display._startup_engine_name_text)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_midgame_reconnection_does_not_replay_startup_engine_name(self, dispatch_fire):
        display = self.create_display(board_connected=lambda: True)
        display.have_seen_a_fen = True
        display._startup_engine_name_text = SimpleNamespace(web_text="Stockfish")
        connection_text = SimpleNamespace(
            web_text="BT e-Board",
            large_text="BT e-Board",
            medium_text="BT board",
            small_text="ok bt",
            wait=True,
            beep=False,
            maxtime=1.1,
            devs={"i2c", "web"},
        )

        await display._process_message(Message.DGT_EBOARD_VERSION(text=connection_text, channel="BT"))

        self.assertEqual(2, dispatch_fire.await_count)
        self.assertIs(connection_text, dispatch_fire.await_args_list[0].args[0])
        self.assertEqual("DGT_DISPLAY_TIME", repr(dispatch_fire.await_args_list[1].args[0]))

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_reconnection_restores_last_move_and_arrow(self, dispatch_fire):
        display = self.create_display(board_connected=lambda: True)
        display.have_seen_a_fen = True
        display.last_move = chess.Move.from_uci("e2e4")
        display.last_fen = chess.Board().fen()
        display.last_turn = chess.WHITE
        connection_text = SimpleNamespace(web_text="BT e-Board")

        await display._process_message(Message.DGT_EBOARD_VERSION(text=connection_text, channel="BT"))

        self.assertEqual(3, dispatch_fire.await_count)
        restored = dispatch_fire.await_args_list[1].args[0]
        self.assertEqual("DGT_DISPLAY_MOVE", repr(restored))
        self.assertEqual(display.last_move, restored.move)
        self.assertEqual({"i2c", "web"}, restored.devs)
        arrow = dispatch_fire.await_args_list[2].args[0]
        self.assertEqual("DGT_LIGHT_SQUARES", repr(arrow))
        self.assertEqual("e2e4", arrow.uci_move)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    async def test_reconnection_keeps_menu_instead_of_restoring_move(self, dispatch_fire):
        display = self.create_display(board_connected=lambda: True)
        display.last_move = chess.Move.from_uci("e2e4")
        display.last_fen = chess.Board().fen()
        display._inside_main_menu = Mock(return_value=True)
        display._exit_display = AsyncMock()

        await display._process_message(
            Message.DGT_EBOARD_VERSION(text=SimpleNamespace(web_text="BT e-Board"), channel="BT")
        )

        display._exit_display.assert_awaited_once_with(devs={"i2c", "web"})
        dispatch_fire.assert_awaited_once()

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_mode_command_restore_to_start_uses_fen_not_new_game(self, observable_fire, _dispatch_fire):
        display = self.create_display()

        await display._process_fen(Message.DGT_FEN(fen=PGNREPLAY_MODE_FEN, raw=False))
        await display._process_fen(Message.DGT_FEN(fen=START_FEN, raw=False))

        self.assertEqual(2, observable_fire.await_count)

        mode_event = observable_fire.await_args_list[0].args[0]
        self.assertEqual("EVT_SET_INTERACTION_MODE", mode_event._type)
        self.assertEqual(Mode.PGNREPLAY, mode_event.mode)

        restore_event = observable_fire.await_args_list[1].args[0]
        self.assertEqual("EVT_FEN", restore_event._type)
        self.assertEqual(START_FEN, restore_event.fen)

    @patch("dgt.display.DispatchDgt.fire", new_callable=AsyncMock)
    @patch("dgt.display.Observable.fire", new_callable=AsyncMock)
    async def test_start_position_still_triggers_new_game_without_mode_command(self, observable_fire, _dispatch_fire):
        display = self.create_display()

        await display._process_fen(Message.DGT_FEN(fen=START_FEN, raw=False))

        self.assertEqual(1, observable_fire.await_count)
        new_game_event = observable_fire.await_args_list[0].args[0]
        self.assertEqual("EVT_NEW_GAME", new_game_event._type)
        self.assertEqual(518, new_game_event.pos960)

    async def test_non_brain_coach_clears_brain_hint_display_cache(self):
        display = self.create_display()
        display.dgtmenu.res_picotutor_picocoach = PicoCoach.COACH_BRAIN
        display._brain_hint_text = object()
        display._brain_hint_until = float("inf")

        await display._process_message(Message.PICOCOACH(picocoach=3))
        self.assertIsNotNone(display._brain_hint_text)

        display.dgtmenu.res_picotutor_picocoach = PicoCoach.COACH_HAND
        await display._process_message(Message.PICOCOACH(picocoach=4))

        self.assertIsNone(display._brain_hint_text)
        self.assertEqual(0.0, display._brain_hint_until)
