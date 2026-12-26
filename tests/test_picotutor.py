import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

import chess
import chess.pgn

import picotutor_constants as c
from picotutor import PicoTutor
from uci.engine import UciShell


class TestPicotutor(unittest.TestCase):
    def __init__(self, tests=()):
        super().__init__(tests)
        self.uci_shell = UciShell(hostname="", username="", key_file="", password="")

    def test_posted_engine_move_takeback_preserves_tutor_history(self):
        async def check():
            tutor = PicoTutor.__new__(PicoTutor)
            tutor.board = chess.Board()
            user_move = chess.Move.from_uci("e2e4")
            engine_move = chess.Move.from_uci("e7e5")
            tutor.board.push(user_move)
            tutor.board.push(engine_move)
            game = chess.Board()  # the user move has already been taken back
            tutor.op = ["e4", "e5"]
            tutor.coach_on = True
            tutor.watcher_on = False
            tutor.best_history = {
                chess.WHITE: [(None, engine_move, 0, None, 1)],
                chess.BLACK: [(None, user_move, 0, None, 1)],
            }
            tutor.obvious_history = {
                chess.WHITE: [(None, engine_move, 0, None)],
                chess.BLACK: [(None, user_move, 0, None)],
            }
            tutor.best_info = {chess.WHITE: ["white"], chess.BLACK: ["black"]}
            tutor._reset_history_vars = AsyncMock()
            tutor._start_or_stop_as_needed = AsyncMock()
            tutor.log_sync_info = Mock()

            self.assertTrue(await tutor.pop_posted_engine_move(game))
            self.assertEqual([user_move], tutor.board.move_stack)
            self.assertEqual(["e4"], tutor.op)
            self.assertEqual([], tutor.best_history[chess.WHITE])
            self.assertEqual([], tutor.obvious_history[chess.WHITE])
            self.assertEqual([user_move], [entry[1] for entry in tutor.best_history[chess.BLACK]])
            self.assertEqual(["white"], tutor.best_info[chess.WHITE])
            tutor._reset_history_vars.assert_not_awaited()

            self.assertTrue(await tutor.pop_last_move(game))
            self.assertEqual(game.fen(), tutor.board.fen())
            self.assertEqual([], tutor.op)
            self.assertEqual([], tutor.best_history[chess.BLACK])
            self.assertEqual([], tutor.obvious_history[chess.BLACK])
            self.assertEqual(["white"], tutor.best_info[chess.WHITE])
            tutor._reset_history_vars.assert_not_awaited()

        asyncio.run(check())

    def test_posted_engine_move_rejects_unrelated_history_without_mutation(self):
        async def check():
            tutor = PicoTutor.__new__(PicoTutor)
            tutor.board = chess.Board()
            tutor.board.push_uci("e2e4")
            tutor.board.push_uci("e7e5")
            tutor.op = ["e4", "e5"]
            tutor._reset_history_vars = AsyncMock()
            game = chess.Board()
            game.push_uci("d2d4")
            original = tutor.board.fen()

            self.assertFalse(await tutor.pop_posted_engine_move(game))
            self.assertEqual(original, tutor.board.fen())
            self.assertEqual(["e4", "e5"], tutor.op)
            tutor._reset_history_vars.assert_not_awaited()

        asyncio.run(check())

    def test_find_longest_matching_opening_kings_pawn(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        opening_name, _, _ = tutor._find_longest_matching_opening("e4")
        self.assertEqual(opening_name, "Kings Pawn")

    def test_find_longest_matching_opening_open_game(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        opening_name, _, _ = tutor._find_longest_matching_opening("e4 e5 Nf3 Nc6")
        self.assertEqual(opening_name, "Open Game")

    def test_find_longest_matching_opening_italian_game(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        opening_name, _, _ = tutor._find_longest_matching_opening("e4 e5 Nf3 Nc6 Bc4")
        self.assertEqual(opening_name, "Italian Game")

    def test_find_longest_matching_opening_can_be_called_multiple_times(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        opening_name, _, _ = tutor._find_longest_matching_opening("e4")
        self.assertEqual(opening_name, "Kings Pawn")

        opening_name, _, _ = tutor._find_longest_matching_opening("e4 e5")
        self.assertEqual(opening_name, "Open Game")

    def test_eval_user_move_preserves_color_keyed_best_pv(self):
        tutor = PicoTutor.__new__(PicoTutor)
        move = chess.Move.from_uci("e2e4")
        reply = chess.Move.from_uci("e7e5")
        tutor.board = chess.Board()
        tutor.board.push(move)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [{"pv": [move, reply], "depth": 12}],
        }
        tutor.obvious_info = {
            chess.WHITE: [],
            chess.BLACK: [{"pv": [move], "depth": 5}],
        }
        tutor.best_moves = {chess.WHITE: [], chess.BLACK: [(0, move, 25, 0)]}
        tutor.obvious_moves = {chess.WHITE: [], chess.BLACK: [(0, move, 10, 0)]}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: []}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: []}
        tutor.pv_user_move = {chess.WHITE: [], chess.BLACK: []}
        tutor.pv_best_move = {chess.WHITE: [], chess.BLACK: []}

        tutor.eval_user_move(move)

        self.assertEqual([], tutor.pv_best_move[chess.WHITE])
        self.assertEqual([move, reply], tutor.pv_best_move[chess.BLACK])
        self.assertEqual([move, reply], tutor.pv_user_move[chess.BLACK])

    def test_get_eval_mistakes_includes_impact_metadata(self):
        tutor = PicoTutor.__new__(PicoTutor)
        move = chess.Move.from_uci("e2e4")
        tutor.evaluated_moves = {
            (1, move, chess.BLACK): {
                "CPL": 126.4,
                "score": -84,
                "mate": -3,
                "user_move": "e4",
                "best_move": "Nf3",
                "nag": chess.pgn.NAG_MISTAKE,
                "depth": 16,
            }
        }

        self.assertEqual(
            tutor.get_eval_mistakes(),
            [
                {
                    "halfmove": 1,
                    "move_no": "1.",
                    "user_move": "e4",
                    "best_move": "Nf3",
                    "cpl": 126,
                    "centipawn_loss": 126,
                    "nag": "?",
                    "score": -84,
                    "mate": -3,
                    "depth": 16,
                }
            ],
        )

    def test_get_eval_mistakes_includes_zero_cpl_marked_move(self):
        tutor = PicoTutor.__new__(PicoTutor)
        move = chess.Move.from_uci("e2e4")
        tutor.evaluated_moves = {
            (1, move, chess.BLACK): {
                "CPL": 0,
                "user_move": "e4",
                "best_move": "e4",
                "nag": chess.pgn.NAG_GOOD_MOVE,
                "depth": 10,
            }
        }

        self.assertEqual(
            tutor.get_eval_mistakes(),
            [
                {
                    "halfmove": 1,
                    "move_no": "1.",
                    "user_move": "e4",
                    "best_move": "e4",
                    "cpl": 0,
                    "centipawn_loss": 0,
                    "nag": "!",
                    "depth": 10,
                }
            ],
        )

    def test_get_user_move_eval_stores_better_pv_variations(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.evaluated_moves = {}
        tutor.op = []
        tutor.hint_move = {chess.WHITE: chess.Move.null(), chess.BLACK: chess.Move.null()}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0, 10)]}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0)]}
        tutor.best_moves = {chess.WHITE: [], chess.BLACK: [(1, nf3, 1000, 0), (0, e4, 0, 0)]}
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [
                {"pv": [e4, chess.Move.from_uci("e7e5")], "depth": 10},
                {"pv": [nf3, chess.Move.from_uci("d7d5")], "depth": 10},
            ],
        }

        tutor.get_user_move_eval()

        value = tutor.evaluated_moves[(1, e4, chess.BLACK)]
        self.assertEqual(value["depth"], 10)
        self.assertEqual(value["variations"], [{"moves": ["g1f3", "d7d5"], "score": 1000, "mate": 0}])

    def test_get_user_move_eval_keeps_low_depth_as_internal_unrated_attempt(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.evaluated_moves = {}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0, 8)]}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0)]}
        tutor.best_moves = {chess.WHITE: [], chess.BLACK: [(1, nf3, 200, 0), (0, e4, 0, 0)]}
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [
                {"pv": [e4], "depth": 9},
                {"pv": [nf3], "depth": 8},
            ],
        }

        self.assertEqual(tutor.get_user_move_eval(), ("", 0))
        self.assertEqual(tutor.get_eval_moves(), {})
        self.assertEqual(tutor.get_eval_mistakes(), [])

    def test_get_user_move_eval_allows_low_depth_blunder_for_retro_takeback(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.evaluated_moves = {}
        tutor.op = []
        tutor.hint_move = {chess.WHITE: chess.Move.null(), chess.BLACK: chess.Move.null()}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0, 8)]}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0)]}
        tutor.best_moves = {chess.WHITE: [], chess.BLACK: [(1, nf3, 300, 0), (0, e4, 0, 0)]}
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [
                {"pv": [e4], "depth": 8},
                {"pv": [nf3], "depth": 9},
            ],
        }

        self.assertEqual(tutor.get_user_move_eval(), ("", 0))
        self.assertEqual(tutor.get_user_move_eval(allow_low_depth_blunder=True), ("??", 0))
        value = tutor.evaluated_moves[(1, e4, chess.BLACK)]
        self.assertEqual(value["quality_reason"], "retro_blunder_below_minimum_depth")
        self.assertEqual(value["CPL"], 300)
        self.assertEqual(tutor.get_eval_moves(), {})
        self.assertEqual(tutor.get_eval_mistakes(), [])

    def test_get_user_move_eval_reports_missing_analysis_as_unrated(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = False
        tutor.watcher_on = True
        tutor.evaluated_moves = {}
        tutor.best_info = {chess.WHITE: [], chess.BLACK: None}

        self.assertEqual(tutor.get_user_move_eval(), ("", 0))
        self.assertEqual(tutor.get_eval_mistakes(), [])

    def test_get_user_move_eval_ignores_depth_of_unrelated_multipv_line(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")
        d4 = chess.Move.from_uci("d2d4")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.evaluated_moves = {}
        tutor.op = []
        tutor.hint_move = {chess.WHITE: chess.Move.null(), chess.BLACK: chess.Move.null()}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0, 15)]}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0)]}
        tutor.best_moves = {
            chess.WHITE: [],
            chess.BLACK: [(1, nf3, 200, 0), (0, e4, 0, 0), (2, d4, -50, 0)],
        }
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [
                {"pv": [e4], "depth": 15},
                {"pv": [nf3], "depth": 16},
                {"pv": [d4], "depth": 8},
            ],
        }

        tutor.get_user_move_eval()

        value = tutor.evaluated_moves[(1, e4, chess.BLACK)]
        self.assertEqual(value["depth"], 15)
        self.assertNotEqual(value.get("quality"), "insufficient_depth")

    def test_get_user_move_eval_rejects_missing_deep_user_line(self):
        tutor = PicoTutor.__new__(PicoTutor)
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")
        tutor.board = chess.Board()
        tutor.board.push(e4)
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.evaluated_moves = {}
        tutor.best_history = {chess.WHITE: [], chess.BLACK: [(None, e4, 0, 0, 0)]}
        tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, e4, 0, 0)]}
        tutor.best_moves = {chess.WHITE: [], chess.BLACK: [(0, nf3, 200, 0), (1, nf3, 100, 0)]}
        tutor.best_info = {
            chess.WHITE: [],
            chess.BLACK: [
                {"pv": [nf3], "depth": 17},
                {"pv": [nf3], "depth": 17},
            ],
        }

        self.assertEqual(tutor.get_user_move_eval(), ("", 0))
        value = tutor.evaluated_moves[(1, e4, chess.BLACK)]
        self.assertEqual(value["quality_reason"], "missing_user_line")
        self.assertEqual(tutor.get_eval_moves(), {})

    def test_missing_shallow_line_allows_only_exact_deep_bad_move_evaluation(self):
        e4 = chess.Move.from_uci("e2e4")
        nf3 = chess.Move.from_uci("g1f3")

        def build_tutor(best_score, current_score):
            tutor = PicoTutor.__new__(PicoTutor)
            tutor.board = chess.Board()
            tutor.board.push(e4)
            tutor.coach_on = True
            tutor.watcher_on = False
            tutor.evaluated_moves = {}
            tutor.op = []
            tutor.hint_move = {chess.WHITE: chess.Move.null(), chess.BLACK: chess.Move.null()}
            tutor.best_history = {chess.WHITE: [], chess.BLACK: [(1, e4, current_score, 0, 10)]}
            tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(None, e4, 0, 0)]}
            tutor.best_moves = {
                chess.WHITE: [],
                chess.BLACK: [(0, nf3, best_score, 0), (1, e4, current_score, 0)],
            }
            tutor.best_info = {
                chess.WHITE: [],
                chess.BLACK: [
                    {"pv": [nf3], "depth": 10},
                    {"pv": [e4], "depth": 10},
                ],
            }
            return tutor

        bad_move_tutor = build_tutor(best_score=200, current_score=0)
        self.assertEqual(bad_move_tutor.get_user_move_eval()[0], "?")
        stored = bad_move_tutor.evaluated_moves[(1, e4, chess.BLACK)]
        self.assertEqual(stored["CPL"], 200)
        self.assertNotIn("deep_low_diff", stored)

        surprising_move_tutor = build_tutor(best_score=400, current_score=400)
        self.assertEqual(surprising_move_tutor.get_user_move_eval()[0], "")

    def test_history_annotations_require_previous_depth_threshold(self):
        e4 = chess.Move.from_uci("e2e4")
        e5 = chess.Move.from_uci("e7e5")
        nf3 = chess.Move.from_uci("g1f3")
        d4 = chess.Move.from_uci("d2d4")

        def build_tutor(
            previous_depth,
            best_score=100,
            current_score=60,
            low_score=-20,
            before_score=0,
            previous_pv=0,
        ):
            tutor = PicoTutor.__new__(PicoTutor)
            tutor.board = chess.Board()
            for move in (e4, e5, nf3):
                tutor.board.push(move)
            tutor.coach_on = True
            tutor.watcher_on = False
            tutor.evaluated_moves = {}
            tutor.op = []
            tutor.hint_move = {chess.WHITE: chess.Move.null(), chess.BLACK: chess.Move.null()}
            tutor.best_history = {
                chess.WHITE: [],
                chess.BLACK: [
                    (previous_pv, e4, before_score, 0, previous_depth),
                    (1, nf3, current_score, 0, 10),
                ],
            }
            tutor.obvious_history = {chess.WHITE: [], chess.BLACK: [(0, nf3, low_score, 0)]}
            tutor.best_moves = {
                chess.WHITE: [],
                chess.BLACK: [(0, d4, best_score, 0), (1, nf3, current_score, 0)],
            }
            tutor.best_info = {
                chess.WHITE: [],
                chess.BLACK: [
                    {"pv": [d4], "depth": 10},
                    {"pv": [nf3], "depth": 10},
                ],
            }
            return tutor

        valid_history_tutor = build_tutor(10)
        self.assertEqual(valid_history_tutor.get_user_move_eval()[0], "?!")
        self.assertEqual(valid_history_tutor.evaluated_moves[(3, nf3, chess.BLACK)]["score_hist_diff"], 60)
        shallow_history_tutor = build_tutor(9)
        self.assertEqual(shallow_history_tutor.get_user_move_eval()[0], "")
        self.assertNotIn("score_hist_diff", shallow_history_tutor.evaluated_moves[(3, nf3, chess.BLACK)])
        self.assertEqual(build_tutor(10, previous_pv=None).get_user_move_eval()[0], "")
        self.assertEqual(
            build_tutor(10, best_score=10, current_score=0, low_score=80, before_score=60).get_user_move_eval()[0],
            "!?",
        )
        self.assertEqual(
            build_tutor(9, best_score=10, current_score=0, low_score=80, before_score=60).get_user_move_eval()[0],
            "",
        )

    def test_get_better_pv_variations_returns_only_higher_ranked_lines(self):
        tutor = PicoTutor.__new__(PicoTutor)
        nf3 = chess.Move.from_uci("g1f3")
        e4 = chess.Move.from_uci("e2e4")
        d4 = chess.Move.from_uci("d2d4")
        tutor.best_moves = {
            chess.WHITE: [(1, nf3, 40, 0), (0, e4, 20, 0), (2, d4, 10, 0)],
            chess.BLACK: [],
        }
        tutor.best_info = {
            chess.WHITE: [
                {"pv": [e4, chess.Move.from_uci("e7e5")]},
                {"pv": [nf3, chess.Move.from_uci("d7d5")]},
                {"pv": [d4, chess.Move.from_uci("g8f6")]},
            ],
            chess.BLACK: [],
        }

        self.assertEqual(
            tutor._get_better_pv_variations(chess.WHITE, e4),
            [{"moves": ["g1f3", "d7d5"], "score": 40, "mate": 0}],
        )

    def test_get_better_pv_variations_returns_none_when_user_move_is_best(self):
        tutor = PicoTutor.__new__(PicoTutor)
        nf3 = chess.Move.from_uci("g1f3")
        e4 = chess.Move.from_uci("e2e4")
        tutor.best_moves = {
            chess.WHITE: [(1, nf3, 40, 0), (0, e4, 20, 0)],
            chess.BLACK: [],
        }
        tutor.best_info = {
            chess.WHITE: [
                {"pv": [e4, chess.Move.from_uci("e7e5")]},
                {"pv": [nf3, chess.Move.from_uci("d7d5")]},
            ],
            chess.BLACK: [],
        }

        self.assertEqual(tutor._get_better_pv_variations(chess.WHITE, nf3), [])

    def test_get_better_pv_variations_caps_missing_user_move_at_three_lines(self):
        tutor = PicoTutor.__new__(PicoTutor)
        moves = [
            chess.Move.from_uci("g1f3"),
            chess.Move.from_uci("e2e4"),
            chess.Move.from_uci("d2d4"),
            chess.Move.from_uci("c2c4"),
        ]
        tutor.best_moves = {
            chess.WHITE: [
                (0, moves[0], 40, 0),
                (1, moves[1], 30, 0),
                (2, moves[2], 20, 0),
                (3, moves[3], 10, 0),
            ],
            chess.BLACK: [],
        }
        tutor.best_info = {
            chess.WHITE: [
                {"pv": [moves[0], chess.Move.from_uci("d7d5")]},
                {"pv": [moves[1], chess.Move.from_uci("e7e5")]},
                {"pv": [moves[2], chess.Move.from_uci("g8f6")]},
                {"pv": [moves[3], chess.Move.from_uci("e7e6")]},
            ],
            chess.BLACK: [],
        }

        variations = tutor._get_better_pv_variations(chess.WHITE, chess.Move.from_uci("b1c3"))

        self.assertEqual([variation["moves"][0] for variation in variations], ["g1f3", "e2e4", "d2d4"])
        self.assertEqual(len(variations), 3)

    def _tutor_with_lines(self, lines):
        tutor = PicoTutor(self.uci_shell)
        tutor.coach_on = True
        tutor.best_engine = AsyncMock()
        tutor.obvious_engine = AsyncMock()
        tutor.best_engine.get_analysis.return_value = {"info": lines}
        tutor.obvious_engine.get_analysis.return_value = {"info": lines}
        return tutor

    def test_scoreless_move_is_available_as_a_hint_only(self):
        move = chess.Move.from_uci("e2e4")
        tutor = self._tutor_with_lines([{"pv": [move], "depth": 0}])

        self.assertEqual(asyncio.run(tutor.get_pos_analysis()), (move, None, 0, []))
        self.assertEqual(tutor.best_moves[chess.BLACK], [])
        self.assertEqual(tutor.obvious_moves[chess.BLACK], [])

    def test_mixed_multipv_ranks_only_scored_lines_and_keeps_original_indices(self):
        hint, equal, best = map(chess.Move.from_uci, ("e2e4", "d2d4", "g1f3"))
        tutor = self._tutor_with_lines([
            {"pv": [hint], "depth": 0},
            {"pv": [equal], "depth": 12, "score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)},
            {"pv": [best], "depth": 14, "score": chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE)},
        ])
        tutor.board.push(equal)
        asyncio.run(tutor.eval_legal_moves(chess.BLACK))
        tutor.eval_user_move(equal)

        expected = [(2, best, 30, 0), (1, equal, 0, 0)]
        self.assertEqual(tutor.best_moves[chess.BLACK], expected)
        self.assertEqual(tutor.obvious_moves[chess.BLACK], expected)
        self.assertNotIn(hint, tutor.alt_best_moves[chess.BLACK])
        self.assertEqual(tutor.pv_best_move[chess.BLACK], [best])
        self.assertEqual(tutor.pv_user_move[chess.BLACK], [equal])

    def test_get_pos_analysis_reports_score_and_mate_for_side_to_move(self):
        tutor = PicoTutor.__new__(PicoTutor)
        tutor.board = chess.Board()
        tutor.board.push_uci("e2e4")  # Black, the user, is to move
        tutor.analysis_enabled = True
        tutor.coach_on = True
        tutor.watcher_on = False
        tutor.eval_legal_moves = AsyncMock()
        tutor.alt_best_moves = {chess.WHITE: [], chess.BLACK: []}
        best_move = chess.Move.from_uci("e7e5")
        # the snapshot before the user move is stored under the opposite colour
        tutor.best_info = {
            chess.WHITE: [{"pv": [best_move], "score": chess.engine.PovScore(chess.engine.Cp(-400), chess.WHITE)}],
            chess.BLACK: [],
        }

        _move, score, mate, _alt = asyncio.run(tutor.get_pos_analysis())
        self.assertEqual(4.0, score)
        self.assertEqual(0, mate)

        tutor.best_info[chess.WHITE] = [
            {"pv": [best_move], "score": chess.engine.PovScore(chess.engine.Mate(-2), chess.WHITE)}
        ]
        _move, score, mate, _alt = asyncio.run(tutor.get_pos_analysis())
        self.assertEqual(2, mate)
        self.assertGreater(score, 0)

    def test_get_next_pgn_move_matches_the_pgn_root(self):
        tutor = PicoTutor.__new__(PicoTutor)
        fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
        game = chess.pgn.Game.from_board(chess.Board(fen))
        game.add_main_variation(chess.Move.from_uci("e2e4")).add_main_variation(chess.Move.from_uci("e8d7"))
        tutor.pgn_game = game

        self.assertEqual(chess.Move.from_uci("e2e4"), tutor.get_next_pgn_move(chess.Board(fen)))
        # the standard start is not the root of this PGN, so it has no next move
        self.assertIsNone(tutor.get_next_pgn_move(chess.Board()))
        after_first = chess.Board(fen)
        after_first.push_uci("e2e4")
        self.assertEqual(chess.Move.from_uci("e8d7"), tutor.get_next_pgn_move(after_first))

        tutor.pgn_game = chess.pgn.Game()
        tutor.pgn_game.add_main_variation(chess.Move.from_uci("d2d4"))
        self.assertEqual(chess.Move.from_uci("d2d4"), tutor.get_next_pgn_move(chess.Board()))


class TestPicotutorAnalysisControl(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.uci_shell = UciShell(hostname="", username="", key_file="", password="")

    def test_deep_thread_choices_follow_local_architecture(self):
        with patch("picotutor.platform.machine", return_value="x86_64"):
            x86_tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        with patch("picotutor.platform.machine", return_value="aarch64"):
            arm_tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/aarch64/a-stockf")
        with patch("picotutor.platform.machine", return_value="arm64"):
            mac_arm_tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/aarch64/a-stockf")
        with patch("picotutor.platform.machine", return_value="x86_64"):
            remote_tutor = PicoTutor(
                i_ucishell=self.uci_shell,
                i_engine_path="engines/aarch64/a-stockf",
                remote_binary_override="/remote/a-stockf",
            )

        self.assertEqual((1, 2, 3, 4), x86_tutor.get_deep_thread_choices())
        self.assertTrue(x86_tutor.request_deep_threads(4))
        self.assertEqual((1, 2), arm_tutor.get_deep_thread_choices())
        self.assertFalse(arm_tutor.request_deep_threads(3))
        self.assertEqual(c.NUM_THREADS, arm_tutor.get_requested_deep_threads())
        self.assertEqual((1, 2, 3, 4), mac_arm_tutor.get_deep_thread_choices())
        self.assertEqual((1, 2, 3, 4), remote_tutor.get_deep_thread_choices())
        self.assertTrue(remote_tutor.request_deep_threads(4))
        self.assertEqual(4, remote_tutor.get_requested_deep_threads())
        self.assertEqual(c.NUM_THREADS, arm_tutor.get_requested_deep_threads())

    async def test_set_analysis_enabled_false_disables_running_tutor_analysis(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        tutor.watcher_on = True
        tutor.best_engine = Mock()
        tutor.best_engine.loaded_ok.return_value = True
        tutor.best_engine.stop = AsyncMock()
        tutor.obvious_engine = Mock()
        tutor.obvious_engine.stop = AsyncMock()

        self.assertTrue(tutor.can_use_coach_analyser())

        await tutor.set_analysis_enabled(False)

        self.assertFalse(tutor.can_use_coach_analyser())
        tutor.best_engine.stop.assert_awaited_once()
        tutor.obvious_engine.stop.assert_awaited_once()

    async def test_default_deep_settings_do_no_engine_work(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        tutor.best_engine = Mock()
        tutor.best_engine.loaded_ok.return_value = True
        tutor.best_engine.send = AsyncMock()

        self.assertEqual(c.NUM_THREADS, tutor.get_requested_deep_threads())
        self.assertEqual(c.VALID_ROOT_MOVES, tutor.get_requested_deep_multipv())
        self.assertEqual(c.DEEP_DEPTH, tutor.get_requested_deep_depth())
        self.assertEqual(c.DEEP_DEPTH, tutor.get_applied_deep_depth())

        await tutor._apply_requested_deep_settings()

        tutor.best_engine.loaded_ok.assert_not_called()
        tutor.best_engine.option.assert_not_called()
        tutor.best_engine.send.assert_not_awaited()

    async def test_deep_setting_requests_wait_for_idle_analyser(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        tutor.best_engine = Mock()
        tutor.best_engine.loaded_ok.return_value = True
        tutor.best_engine.is_analyser_running.return_value = True
        tutor.best_engine.is_analyser_running_for.return_value = True
        tutor.best_engine.stop_analysis = AsyncMock()
        tutor.best_engine.get_options.return_value = {"Threads": Mock()}
        tutor.best_engine.send = AsyncMock()

        self.assertTrue(tutor.request_deep_threads(2))
        self.assertTrue(tutor.request_deep_multipv(5))
        self.assertTrue(tutor.request_deep_depth(17))
        await tutor._apply_requested_deep_settings()

        tutor.best_engine.option.assert_not_called()
        tutor.best_engine.send.assert_not_awaited()
        tutor.best_engine.stop_analysis.assert_not_awaited()
        self.assertEqual(c.VALID_ROOT_MOVES, tutor.deep_multipv_applied)
        self.assertEqual(c.DEEP_DEPTH, tutor.deep_depth_applied)

        tutor.best_engine.is_analyser_running.return_value = False
        await tutor._apply_requested_deep_settings()

        tutor.best_engine.option.assert_called_once_with("Threads", 2)
        tutor.best_engine.send.assert_awaited_once()
        self.assertEqual(2, tutor.deep_threads_applied)
        self.assertEqual(5, tutor.deep_multipv_applied)
        self.assertEqual(17, tutor.deep_depth_applied)
        self.assertEqual(17, tutor.get_applied_deep_depth())

    async def test_next_position_restarts_running_analyser_with_requested_settings(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        tutor.watcher_on = True
        tutor.best_engine = Mock()
        tutor.best_engine.loaded_ok.return_value = True
        tutor.best_engine.is_analyser_running.return_value = True
        tutor.best_engine.is_analyser_running_for.return_value = False
        tutor.best_engine.stop_analysis = AsyncMock()
        tutor.best_engine.start_analysis = AsyncMock()
        tutor.best_engine.get_options.return_value = {"Threads": Mock()}
        tutor.best_engine.send = AsyncMock()

        self.assertTrue(tutor.request_deep_threads(2))
        self.assertTrue(tutor.request_deep_multipv(5))
        self.assertTrue(tutor.request_deep_depth(40))

        await tutor.start()

        tutor.best_engine.stop_analysis.assert_awaited_once()
        tutor.best_engine.option.assert_called_once_with("Threads", 2)
        tutor.best_engine.send.assert_awaited_once()
        call = tutor.best_engine.start_analysis.await_args
        self.assertEqual(5, call.kwargs["multipv"])
        self.assertEqual(40, call.kwargs["limit"].depth)

    async def test_next_start_uses_requested_multipv_and_depth_without_uci_reconfiguration(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")
        tutor.watcher_on = True
        tutor.best_engine = Mock()
        tutor.best_engine.loaded_ok.return_value = True
        tutor.best_engine.is_analyser_running.return_value = False
        tutor.best_engine.start_analysis = AsyncMock()
        tutor.best_engine.send = AsyncMock()

        self.assertTrue(tutor.request_deep_multipv(5))
        self.assertTrue(tutor.request_deep_depth(17))

        await tutor.start()

        tutor.best_engine.option.assert_not_called()
        tutor.best_engine.send.assert_not_awaited()
        call = tutor.best_engine.start_analysis.await_args
        self.assertEqual(5, call.kwargs["multipv"])
        self.assertEqual(17, call.kwargs["limit"].depth)

    async def test_invalid_deep_setting_requests_are_ignored(self):
        tutor = PicoTutor(i_ucishell=self.uci_shell, i_engine_path="engines/x86_64/a-stock8")

        self.assertFalse(tutor.request_deep_threads(5))
        self.assertFalse(tutor.request_deep_multipv(6))
        self.assertFalse(tutor.request_deep_depth(18))
        self.assertEqual(c.NUM_THREADS, tutor.get_requested_deep_threads())
        self.assertEqual(c.VALID_ROOT_MOVES, tutor.get_requested_deep_multipv())
        self.assertEqual(c.DEEP_DEPTH, tutor.get_requested_deep_depth())
