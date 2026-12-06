import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import chess
import chess.variant

from dgt.menu import DgtMenu
from dgt.translate import DgtTranslate
from dgt.util import GameResult, PlayMode
from mainloop import MainLoop
from pgn import ModeInfo, PgnDisplay
from picostate import PicochessState
from timecontrol import TimeControl
from uci.engine import UciEngine


class TestVariantContracts(unittest.TestCase):
    """Exercise the board, legality, and result contract for every variant."""

    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.state = PicochessState(
            self.loop,
            Mock(spec=DgtTranslate),
            Mock(spec=DgtMenu),
        )
        self.state.time_control = TimeControl()

    def _assert_result(self, expected):
        message = self.state.check_game_state()
        self.assertTrue(message)
        self.assertEqual(expected, message.result)

    def test_variant_boards_keep_push_pop_and_checkpoint_in_sync(self):
        variants = {
            "atomic": chess.variant.AtomicBoard,
            "3check": chess.variant.ThreeCheckBoard,
            "racingkings": chess.variant.RacingKingsBoard,
            "antichess": chess.variant.AntichessBoard,
        }
        for name, board_class in variants.items():
            with self.subTest(variant=name):
                state = PicochessState(
                    self.loop,
                    Mock(spec=DgtTranslate),
                    Mock(spec=DgtMenu),
                )
                board = board_class()
                state.variant = name
                fen_parts = board.fen().split()
                if name == "3check":
                    fen_parts.pop(4)
                state.game = chess.Board(" ".join(fen_parts))
                setattr(state, {
                    "atomic": "_atomic_board",
                    "3check": "_threecheck_board",
                    "racingkings": "_racingkings_board",
                    "antichess": "_antichess_board",
                }[name], board)

                first_move = next(iter(board.legal_moves))
                state.push_move(first_move)
                state.save_position_checkpoint()
                checkpoint_fen = board.fen()
                second_move = next(iter(board.legal_moves))
                state.push_move(second_move)

                self.assertTrue(state.restore_position_checkpoint())
                self.assertEqual(checkpoint_fen, state.get_fen())
                self.assertEqual([first_move], state.game.move_stack)
                self.assertEqual([first_move], state.get_variant_board().move_stack)

                self.assertEqual(first_move, state.pop_move())
                self.assertEqual([], state.game.move_stack)
                self.assertEqual([], state.get_variant_board().move_stack)

                state.push_move(first_move)
                state.reset_variant_board()
                self.assertEqual([], state.get_variant_board().move_stack)

    def test_replacing_the_game_syncs_every_variant_board(self):
        # A root that is legal in every variant: no checks, kings on the first and last rank.
        root_fen = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"
        move = chess.Move.from_uci("a1a7")
        attributes = {
            "atomic": ("_atomic_board", chess.variant.AtomicBoard),
            "3check": ("_threecheck_board", chess.variant.ThreeCheckBoard),
            "racingkings": ("_racingkings_board", chess.variant.RacingKingsBoard),
            "antichess": ("_antichess_board", chess.variant.AntichessBoard),
        }
        for name, (attribute, board_class) in attributes.items():
            with self.subTest(variant=name):
                state = PicochessState(
                    self.loop,
                    Mock(spec=DgtTranslate),
                    Mock(spec=DgtMenu),
                )
                state.variant = name
                old_board = board_class()
                old_board.push(next(iter(old_board.legal_moves)))
                setattr(state, attribute, old_board)

                state.game = chess.Board(root_fen)
                state.game.push(move)
                state.sync_variant_board()

                variant_board = state.get_variant_board()
                self.assertIs(old_board, variant_board)
                self.assertEqual([move], variant_board.move_stack)
                self.assertEqual(state.game.board_fen(), variant_board.board_fen())
                self.assertEqual(root_fen.split()[0], variant_board.root().board_fen())

    def test_sync_replays_atomic_explosions_from_the_root(self):
        fen = "7k/6p1/8/8/8/8/6Q1/K7 w - - 0 1"
        self.state.variant = "atomic"
        self.state._atomic_board = chess.variant.AtomicBoard()
        self.state.game = chess.Board(fen)
        self.state.game.push(chess.Move.from_uci("g2g7"))

        self.state.sync_variant_board()

        self.assertIsNone(self.state._atomic_board.king(chess.BLACK))

    def test_mainloop_selects_one_variant_board_and_clears_the_others(self):
        variants = {
            "atomic": chess.variant.AtomicBoard,
            "3check": chess.variant.ThreeCheckBoard,
            "racingkings": chess.variant.RacingKingsBoard,
            "antichess": chess.variant.AntichessBoard,
            "kingofthehill": None,
        }
        attributes = (
            "_atomic_board",
            "_threecheck_board",
            "_racingkings_board",
            "_antichess_board",
        )
        for name, board_class in variants.items():
            with self.subTest(variant=name):
                controller = object.__new__(MainLoop)
                controller.state = PicochessState(
                    self.loop,
                    Mock(spec=DgtTranslate),
                    Mock(spec=DgtMenu),
                )
                controller.state._atomic_board = chess.variant.AtomicBoard()
                controller.state.variant = "atomic"
                controller.engine = SimpleNamespace(variant=name)
                controller.shared = {}
                controller._clear_position_checkpoint = Mock()

                with patch("mainloop.ModeInfo.set_variant") as set_variant:
                    controller._init_variant_from_engine()

                self.assertEqual(name, controller.state.variant)
                self.assertEqual(name, controller.shared["variant"])
                set_variant.assert_called_once_with(name)
                for attribute in attributes:
                    selected = getattr(controller.state, attribute)
                    if board_class is not None and isinstance(selected, board_class):
                        self.assertIs(controller.state.get_variant_board(), selected)
                    else:
                        self.assertIsNone(selected)

    def test_switching_back_to_chess_clears_variant_state(self):
        controller = object.__new__(MainLoop)
        controller.state = self.state
        controller.state.variant = "atomic"
        controller.state._atomic_board = chess.variant.AtomicBoard()
        controller.engine = SimpleNamespace(variant="chess")
        controller.shared = {}
        controller._clear_position_checkpoint = Mock()

        with patch("mainloop.ModeInfo.set_variant"):
            controller._init_variant_from_engine()

        self.assertEqual("chess", controller.state.variant)
        self.assertIsNone(controller.state.get_variant_board())
        self.assertEqual(chess.STARTING_FEN, controller.state.game.fen())

    def test_atomic_move_uses_explosion_rules_and_ends_game(self):
        fen = "7k/6p1/8/8/8/8/6Q1/K7 w - - 0 1"
        self.state.variant = "atomic"
        self.state.game = chess.Board(fen)
        self.state._atomic_board = chess.variant.AtomicBoard(fen)
        move = chess.Move.from_uci("g2g7")

        self.assertTrue(self.state.get_move_check_board().is_legal(move))
        self.state.push_move(move)

        self.assertIsNone(self.state._atomic_board.king(chess.BLACK))
        self.assertIsNotNone(self.state.game.king(chess.BLACK))
        self._assert_result(GameResult.ATOMIC_WHITE)

    def test_threecheck_third_check_ends_game_and_preserves_counter(self):
        variant_fen = "7k/8/8/8/8/8/5R2/K7 w - - 1+3 0 1"
        self.state.variant = "3check"
        self.state.game = chess.Board("7k/8/8/8/8/8/5R2/K7 w - - 0 1")
        self.state._threecheck_board = chess.variant.ThreeCheckBoard(variant_fen)
        move = chess.Move.from_uci("f2f8")

        self.assertTrue(self.state.get_move_check_board().is_legal(move))
        self.state.push_move(move)

        self.assertTrue(self.state._threecheck_board.is_variant_end())
        self.assertIn("0+3", self.state.get_fen())
        self._assert_result(GameResult.THREE_CHECK_WHITE)

    def test_racing_kings_back_rank_move_ends_game(self):
        fen = "8/K7/8/8/8/8/7k/8 w - - 0 1"
        self.state.variant = "racingkings"
        self.state.game = chess.Board(fen)
        self.state._racingkings_board = chess.variant.RacingKingsBoard(fen)
        move = chess.Move.from_uci("a7a8")

        self.assertTrue(self.state.get_move_check_board().is_legal(move))
        self.state.push_move(move)

        self.assertTrue(self.state._racingkings_board.is_variant_end())
        self._assert_result(GameResult.RK_WHITE)

    def test_king_of_the_hill_center_move_ends_game(self):
        fen = "7k/8/8/8/8/3K4/8/8 w - - 0 1"
        self.state.variant = "kingofthehill"
        self.state.game = chess.Board(fen)
        move = chess.Move.from_uci("d3d4")

        self.assertIs(self.state.game, self.state.get_move_check_board())
        self.assertTrue(self.state.get_move_check_board().is_legal(move))
        self.state.push_move(move)

        self._assert_result(GameResult.KOTH_WHITE)

    def test_chess960_castling_uses_the_live_chess960_board(self):
        board = chess.Board.from_chess960_pos(0)
        for square, piece in list(board.piece_map().items()):
            if piece.color == chess.WHITE and piece.piece_type not in (chess.KING, chess.ROOK):
                board.remove_piece_at(square)
            elif piece.color == chess.BLACK and piece.piece_type != chess.KING:
                board.remove_piece_at(square)
        self.state.game = board
        castle = chess.Move.from_uci("g1f1")

        self.assertTrue(self.state.game.chess960)
        self.assertIs(self.state.game, self.state.get_move_check_board())
        self.assertTrue(self.state.get_move_check_board().is_castling(castle))
        self.assertTrue(self.state.get_move_check_board().is_legal(castle))
        self.state.push_move(castle)

        self.assertEqual(chess.KING, self.state.game.piece_type_at(chess.C1))
        self.assertEqual(chess.ROOK, self.state.game.piece_type_at(chess.D1))

    def test_antichess_piece_exhaustion_ends_game(self):
        fen = "8/8/8/8/8/8/8/7k w - - 0 1"
        self.state.variant = "antichess"
        self.state.game = chess.Board(fen)
        self.state._antichess_board = chess.variant.AntichessBoard(fen)

        self.assertTrue(self.state.get_move_check_board().is_variant_end())
        self._assert_result(GameResult.ANTICHESS_WHITE)

    def test_bestmove_0000_uses_each_variant_terminal_result(self):
        boards = {}

        boards["atomic"] = chess.variant.AtomicBoard("7k/6p1/8/8/8/8/6Q1/K7 w - - 0 1")
        boards["atomic"].push_uci("g2g7")
        boards["3check"] = chess.variant.ThreeCheckBoard("7k/8/8/8/8/8/5R2/K7 w - - 1+3 0 1")
        boards["3check"].push_uci("f2f8")
        boards["racingkings"] = chess.variant.RacingKingsBoard("8/K7/8/8/8/8/7k/8 w - - 0 1")
        boards["racingkings"].push_uci("a7a8")
        boards["kingofthehill"] = chess.variant.KingOfTheHillBoard("7k/8/8/8/8/3K4/8/8 w - - 0 1")
        boards["kingofthehill"].push_uci("d3d4")
        boards["antichess"] = chess.variant.AntichessBoard("8/8/8/8/8/8/8/7k w - - 0 1")

        engine = object.__new__(UciEngine)
        for name, board in boards.items():
            with self.subTest(variant=name):
                result = self.loop.run_until_complete(
                    engine.handle_bestmove_0000(chess.Board(), variant_board=board)
                )
                self.assertEqual(board.result(), result)

    def test_saved_pgn_round_trip_preserves_variant_and_custom_root(self):
        variant_names = {
            "atomic": "Atomic",
            "3check": "Three-Check",
            "racingkings": "Racing Kings",
            "kingofthehill": "King of the Hill",
            "antichess": "Antichess",
        }
        root_fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
        message = SimpleNamespace(
            game=chess.Board(root_fen),
            play_mode=PlayMode.USER_WHITE,
            tc_init=TimeControl().get_parameters(),
        )
        ModeInfo.set_game_ending(result="*")

        for variant, header in variant_names.items():
            with self.subTest(variant=variant):
                display = PgnDisplay("unused.pgn", None, {"variant": variant}, self.loop)
                saved = display._pgn_game_from_message(message)
                reparsed = chess.pgn.read_game(io.StringIO(str(saved)))

                self.assertEqual(header, saved.headers["Variant"])
                self.assertEqual("1", saved.headers["SetUp"])
                self.assertEqual(root_fen, saved.headers["FEN"])
                self.assertIsNotNone(reparsed)
                self.assertEqual(header, reparsed.headers["Variant"])
                self.assertEqual(root_fen, reparsed.headers["FEN"])

    def test_opening_book_policy_is_explicit_for_every_variant(self):
        policies = {
            "atomic": False,
            "3check": True,
            "racingkings": False,
            "kingofthehill": True,
            "antichess": False,
            "chess960": True,
        }
        for variant, should_use_book in policies.items():
            with self.subTest(variant=variant):
                controller = object.__new__(MainLoop)
                controller.bookreader = object()
                controller.state = SimpleNamespace(
                    engine_search_revision=0,
                    variant=variant,
                    game=chess.Board(),
                    searchmoves=SimpleNamespace(book=Mock(return_value=None)),
                    pgn_book_test=False,
                    pending_engine_result=None,
                    _threecheck_board=(chess.variant.ThreeCheckBoard() if variant == "3check" else None),
                    get_fen=Mock(return_value=chess.STARTING_FEN),
                )
                controller._apply_pending_mame_recovery_rebase = AsyncMock(return_value=False)
                controller._set_game_started = Mock()
                controller._prepare_engine_for_search = AsyncMock(return_value=False)
                controller._publish_engine_search_failure = AsyncMock()
                controller.emulation_mode = Mock(return_value=False)
                controller.online_mode = Mock(return_value=False)
                controller.pgn_mode = Mock(return_value=False)

                with patch("mainloop.logger.error"):
                    self.loop.run_until_complete(controller.think(None))

                if should_use_book:
                    controller.state.searchmoves.book.assert_called_once()
                else:
                    controller.state.searchmoves.book.assert_not_called()

    def test_threecheck_non_playing_analysis_reads_the_variant_board(self):
        self.state.variant = "3check"
        self.state._threecheck_board = chess.variant.ThreeCheckBoard()
        analysed_fen = self.state.get_fen()
        self.assertNotEqual(analysed_fen, self.state.game.fen())
        info = {
            "depth": 14,
            "pv": [chess.Move.from_uci("e2e4"), chess.Move.from_uci("e7e5")],
            "score": chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
        }

        async def get_analysis(board):
            # same FEN guard as UciEngine.get_analysis
            if board.fen() == analysed_fen:
                return {"info": [info], "fen": analysed_fen}
            return {"info": [], "fen": ""}

        controller = object.__new__(MainLoop)
        controller.state = self.state
        controller.engine = SimpleNamespace(get_analysis=get_analysis, is_thinking=Mock(return_value=False))
        controller.state.picotutor = SimpleNamespace(can_use_coach_analyser=Mock(return_value=False))
        controller.playing_game_analysis_stopped = Mock(return_value=False)
        controller.is_coach_analyser = Mock(return_value=False)
        controller.eng_plays = Mock(return_value=False)
        controller.pgn_mode = Mock(return_value=False)
        controller._start_or_stop_analysis_as_needed = AsyncMock()
        controller.send_web_analysis = AsyncMock()

        with patch("mainloop.Observable.fire", AsyncMock()) as fire:
            result = self.loop.run_until_complete(controller.analyse(allow_autoplay=False))

        self.assertIs(info, result)
        controller.send_web_analysis.assert_awaited_once()
        self.assertEqual(3, fire.await_count)
        self.assertEqual(14, self.state.best_sent_depth.last_seen_depth)


if __name__ == "__main__":
    unittest.main()
