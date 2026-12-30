"""Exercise Set Pos acknowledgement interleavings without starting hardware."""

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import chess

import mainloop
from dgt.util import EBoard, Mode, PlayMode
from dgt.api import Event, Message


class TestSetPositionAck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        names = {"_clear_set_position_ack", "_begin_set_position_ack",
                 "_finish_set_position_ack", "_begin_mame_start_board_check", "_check_mame_start_board",
                 "_placement_board_connected", "process_fen", "process_main_events", "_process_local_event"}
        self.show = AsyncMock()
        self.sleep = AsyncMock()
        show_patch = patch.object(mainloop.DisplayMsg, "show", self.show)
        show_patch.start()
        self.addCleanup(show_patch.stop)
        sleep_patch = patch.object(mainloop.asyncio, "sleep", self.sleep)
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        controller_type = type(
            "AckController",
            (),
            {name: getattr(mainloop.MainLoop, name) for name in names},
        )
        self.controller = controller_type()
        self.board = chess.Board()
        self.board.push_uci("e2e4")
        self.target = self.board.board_fen()
        self.state = SimpleNamespace(
            game=self.board, get_board_fen=self.board.board_fen,
            get_move_check_board=lambda: self.board, get_variant_board=lambda: None,
            set_position_ack_target_fen=self.target, set_position_ack_pending=True,
            set_position_ack_mame_start=False, set_position_ack_ready=True, stop_fen_timer=Mock(), position_mode=False,
            position_checkpoint_restore_pending=False, variant="chess", game_started=False,
            last_legal_fens=[], legal_fens=mainloop.compute_legal_fens(self.board),
            done_computer_fen=None, interaction_mode=Mode.NORMAL, game_generation=0,
        )
        self.controller.state = self.state
        self.controller.kings_lift_completed = Mock(return_value=False)
        self.controller.board_type = EBoard.CERTABO
        self.controller.engine = SimpleNamespace(has_chess960=lambda: False, is_mame_engine=lambda: False)
        self.controller.reset_setpieces_window_switch = Mock()

    async def test_recovery_events_clear_setup_before_engine_work(self):
        class EngineWorkFailed(Exception):
            pass

        self.controller._clear_position_checkpoint = Mock()
        self.controller.shared = {}

        async def engine_work():
            self.assertEqual("", self.state.set_position_ack_target_fen)
            self.assertFalse(self.state.set_position_ack_pending)
            self.assertFalse(self.state.set_position_ack_ready)
            self.assertIsNone(self.state.error_fen)
            self.state.stop_fen_timer.assert_called_once()
            raise EngineWorkFailed()

        self.controller.get_rid_of_engine_move = AsyncMock(side_effect=engine_work)
        self.controller.emulation_mode = Mock(return_value=False)
        self.state.engine_file = "stockfish"
        for event in (Event.NEW_GAME(pos960=518), Event.NEW_ENGINE()):
            with self.subTest(event=type(event).__name__):
                self.state.set_position_ack_target_fen = self.target
                self.state.set_position_ack_pending = True
                self.state.set_position_ack_ready = True
                self.state.error_fen = chess.STARTING_BOARD_FEN
                self.state.stop_fen_timer.reset_mock()
                with self.assertRaises(EngineWorkFailed):
                    await self.controller.process_main_events(event)
                # A failed engine operation must not bring the setup guard back.
                self.assertEqual("", self.state.set_position_ack_target_fen)
                await self.controller._finish_set_position_ack(self.target)
                self.show.assert_not_awaited()

    async def test_engine_selection_clears_previous_mame_correction_before_engine_work(self):
        self.state.engine_file = "/engines/mame/ivant"
        self.state.position_mode = True
        self.state.fen_error_occured = True
        self.state.delay_fen_error = 1
        self.controller.emulation_mode = Mock(return_value=True)

        class EngineWorkStarted(Exception):
            pass

        async def engine_work():
            self.state.stop_fen_timer.assert_called_once()
            self.controller.reset_setpieces_window_switch.assert_called_once()
            self.assertFalse(self.state.position_mode)
            self.assertFalse(self.state.fen_error_occured)
            self.assertEqual(4, self.state.delay_fen_error)
            raise EngineWorkStarted()

        self.controller.get_rid_of_engine_move = AsyncMock(side_effect=engine_work)
        with self.assertRaises(EngineWorkStarted):
            await self.controller.process_main_events(Event.NEW_ENGINE())

    async def test_mame_new_game_discards_search_before_force_move_path(self):
        class NewGamePrepared(Exception):
            pass

        self.controller._clear_position_checkpoint = Mock()
        self.controller.shared = {}
        self.state.engine_search_revision = 0
        self.controller._invalidate_engine_search_results = (
            mainloop.MainLoop._invalidate_engine_search_results.__get__(self.controller)
        )
        self.controller.get_rid_of_engine_move = (
            mainloop.MainLoop.get_rid_of_engine_move.__get__(self.controller)
        )
        self.controller.eng_plays = lambda: True
        self.controller._set_game_started = Mock(side_effect=NewGamePrepared)
        thinking = True

        async def discard_search():
            nonlocal thinking
            thinking = False
            return True

        self.controller.engine = SimpleNamespace(
            is_mame_engine=lambda: True, is_thinking=lambda: thinking,
            discard_search_for_mame_reset=AsyncMock(side_effect=discard_search),
            force_move=Mock(),
        )
        with self.assertRaises(NewGamePrepared):
            await self.controller.process_main_events(Event.NEW_GAME(pos960=518))
        self.controller.engine.discard_search_for_mame_reset.assert_awaited_once_with()
        self.controller.engine.force_move.assert_not_called()
        self.assertEqual(1, self.state.engine_search_revision)

    async def test_mame_new_game_resets_search_at_untouched_start_position(self):
        class EngineReset(Exception):
            pass

        controller = object.__new__(mainloop.MainLoop)
        controller.shared = {}
        controller.state = Mock(
            game=chess.Board(), game_generation=0, engine_search_revision=0,
            interaction_mode=Mode.NORMAL, play_mode=PlayMode.USER_WHITE,
            best_move_posted=False, done_computer_fen=None, game_declared=False,
            variant="chess", stop_clock=AsyncMock(),
        )
        controller._clear_set_position_ack = Mock()
        controller._clear_position_checkpoint = Mock()
        controller._set_game_started = Mock()
        controller._set_pgn_replay_autoplay = Mock()
        controller._reset_loaded_pgn_lifecycle = Mock()
        controller.reset_setpieces_window_switch = Mock()
        controller._update_variant_shared = Mock()
        controller.game_end_event = Mock()
        controller.eng_plays = lambda: True
        controller.emulation_mode = lambda: True
        controller.pgn_mode = lambda: False
        controller.online_mode = lambda: False
        thinking = True

        async def discard_search():
            nonlocal thinking
            thinking = False
            return True

        controller.engine = SimpleNamespace(
            is_mame_engine=lambda: True, is_thinking=lambda: thinking,
            is_waiting=lambda: not thinking, has_chess960=lambda: False,
            discard_search_for_mame_reset=AsyncMock(side_effect=discard_search),
            force_move=Mock(), newgame=AsyncMock(side_effect=EngineReset),
        )
        with patch.object(mainloop.ModeInfo, "get_game_ending", return_value="*"):
            with self.assertRaises(EngineReset):
                await controller.process_main_events(Event.NEW_GAME(pos960=518))
        controller.engine.newgame.assert_awaited_once()
        controller.engine.force_move.assert_not_called()

    async def test_legal_move_at_ok_is_accepted_and_ack_is_not_repeated(self):
        move = chess.Move.from_uci("e7e5")
        moved = self.board.copy()
        moved.push(move)
        legal_fens_before_move = list(self.state.legal_fens)

        async def accept_move(move, sliding, legal_fens_before_move):
            self.board.push(move)
            return True

        self.controller.user_move = AsyncMock(side_effect=accept_move)

        async def on_ok(message):
            self.assertEqual("POSOK", message.eval_str)
            self.assertFalse(hasattr(message, "game"))
            await self.controller.process_fen(moved.board_fen(), self.state)
            await self.controller._finish_set_position_ack(self.target)

        self.show.side_effect = on_ok
        await self.controller._finish_set_position_ack(self.target)

        self.controller.user_move.assert_awaited_once_with(
            move,
            sliding=False,
            legal_fens_before_move=legal_fens_before_move,
        )
        self.assertEqual(moved.fen(), self.board.fen())
        self.assertEqual(moved.move_stack, self.board.move_stack)
        self.show.assert_awaited_once()
        self.assertFalse(self.state.set_position_ack_pending)
        self.assertEqual("", self.state.set_position_ack_target_fen)

    async def test_mame_start_correction_ignores_legal_intermediate_move(self):
        self.board.reset()
        old_game = self.board.copy()
        old_game.push_uci("e2e4")
        intermediate = old_game.board_fen()
        old_game.push_uci("e7e5")
        self.state.legal_fens = mainloop.compute_legal_fens(self.board)
        self.controller.board_type = EBoard.DGT
        self.state.legal_fens_after_cmove = []
        self.state.dgtmenu = SimpleNamespace(get_dgt_fen=old_game.board_fen, get_flip_board=lambda: False)
        self.controller.dgtboard = SimpleNamespace(is_connected=lambda: True)
        self.controller.start_fen_timer = Mock()
        self.controller.user_move = AsyncMock(return_value=True)
        self.controller._begin_mame_start_board_check()
        self.show.assert_not_awaited()

        with patch.object(mainloop.Observable, "fire", new_callable=AsyncMock) as fire:
            await self.controller.process_fen(intermediate, self.state)
            self.controller.user_move.assert_not_awaited()
            self.controller.start_fen_timer.assert_not_called()
            self.show.assert_not_awaited()
            await self.controller._check_mame_start_board()
            self.assertIsInstance(self.show.await_args.args[0], Message.WRONG_FEN)
            await self.controller.process_fen(intermediate, self.state)
            self.controller.user_move.assert_not_awaited()
            self.assertEqual(intermediate, self.state.error_fen)
            self.assertTrue(self.state.set_position_ack_pending)
            await self.controller.process_fen(self.board.board_fen(), self.state)
            fire.assert_not_awaited()
        self.assertEqual("POSOK", self.show.await_args.args[0].eval_str)
        self.assertFalse(self.state.set_position_ack_pending)
        await self.controller.process_fen(intermediate, self.state)
        self.controller.user_move.assert_awaited_once()

    async def test_mame_start_restored_before_prompt_releases_input_silently(self):
        self.board.reset()
        self.state.dgtmenu = SimpleNamespace(get_dgt_fen=lambda: self.target)
        self.controller.dgtboard = SimpleNamespace(is_connected=lambda: True)
        self.controller._begin_mame_start_board_check()
        self.assertTrue(self.state.set_position_ack_pending)
        await self.controller.process_fen(self.board.board_fen(), self.state)
        self.assertEqual("", self.state.set_position_ack_target_fen)
        self.assertFalse(self.state.set_position_ack_mame_start)
        self.show.assert_not_awaited()

    async def test_move_only_boards_accept_first_move_after_mame_reset(self):
        self.board.reset()
        self.state.legal_fens = mainloop.compute_legal_fens(self.board)
        self.state.legal_fens_after_cmove = []
        self.state.dgtmenu = SimpleNamespace(get_dgt_fen=lambda: self.target)
        self.controller._clear_set_position_ack()
        for board_type in (EBoard.CITRINE, EBoard.OSA, EBoard.NOEBOARD):
            with self.subTest(board=board_type):
                self.controller.board_type = board_type
                self.controller.user_move = AsyncMock(return_value=True)
                self.controller._begin_mame_start_board_check()
                await self.controller.process_fen(self.target, self.state)
                self.controller.user_move.assert_awaited_once()
                self.assertFalse(self.state.set_position_ack_mame_start)

    async def test_old_ack_sleep_does_not_clear_new_setup_for_same_target(self):
        async def during_sleep(delay):
            self.controller._begin_set_position_ack(self.target, chess.STARTING_BOARD_FEN)

        self.sleep.side_effect = during_sleep
        await self.controller._finish_set_position_ack(self.target)

        self.assertTrue(self.state.set_position_ack_pending)
        self.assertEqual(self.target, self.state.set_position_ack_target_fen)
        self.assertFalse(self.state.set_position_ack_ready)


class TestMameStartBoard(unittest.IsolatedAsyncioTestCase):
    async def test_delayed_check_uses_latest_connected_board_position(self):
        start = chess.STARTING_BOARD_FEN
        board = chess.Board()
        board.push_uci("e2e4")
        previous_game_fen = board.board_fen()
        for connected, physical_fen, game_fen, expected in (
            (True, previous_game_fen, start, True),
            (True, start, start, False),
            (False, previous_game_fen, start, False),
            (True, "", start, False),
            (True, previous_game_fen, previous_game_fen, False),
        ):
            with self.subTest(connected=connected, physical=physical_fen, game=game_fen):
                controller = object.__new__(mainloop.MainLoop)
                controller.loop = None
                controller.board_type = EBoard.DGT
                controller.dgtboard = SimpleNamespace(is_connected=Mock(return_value=True))
                menu = SimpleNamespace(get_dgt_fen=Mock(return_value=previous_game_fen))
                state = SimpleNamespace(
                    position_mode=False, dgtmenu=menu, get_board_fen=Mock(return_value=start),
                    error_fen=None, stop_fen_timer=Mock(),
                )
                controller.state = state
                controller._begin_mame_start_board_check()
                check = controller._check_mame_start_board
                with patch.object(mainloop, "AsyncRepeatingTimer") as timer, patch.object(
                    mainloop.DisplayMsg, "show", new_callable=AsyncMock
                ) as show:
                    controller.start_fen_timer(check)
                    timer.assert_called_once_with(4, check, None, repeating=False)
                    timer.return_value.start.assert_called_once()
                    self.assertTrue(state.fen_timer_running)
                    menu.get_dgt_fen.return_value = physical_fen
                    controller.dgtboard.is_connected.return_value = connected
                    state.get_board_fen.return_value = game_fen
                    await timer.call_args.args[1]()

                self.assertFalse(state.fen_timer_running)
                self.assertEqual(expected, state.position_mode)
                if expected:
                    show.assert_awaited_once()
                    self.assertIsInstance(show.await_args.args[0], Message.WRONG_FEN)
                    self.assertEqual(physical_fen, state.error_fen)
                    self.assertEqual(start, state.set_position_ack_target_fen)
                else:
                    show.assert_not_awaited()
                    self.assertFalse(state.set_position_ack_mame_start)
                    self.assertIsNone(state.error_fen)
