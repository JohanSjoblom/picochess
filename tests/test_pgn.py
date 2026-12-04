import asyncio
import base64

import chess  # type: ignore[import]
import datetime
import io
import os
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from dgt.api import Message
from dgt.util import GameResult, Mode, PlayMode
from pgn import (
    EMAIL_TIMEOUT_SECONDS,
    Emailer,
    ModeInfo,
    PgnDisplay,
    add_picotutor_variations_to_game,
    pgn_has_variations,
    pgn_variation_review_points,
    preserve_loaded_pgn_variations,
)

EMPTY_GAME = """[Event "PicoChess Game"]
[Site "?"]
[Date "{0}"]
[Round "?"]
[White "?"]
[Black "?"]
[Result "*"]
[Time "{1}"]
[WhiteElo "-"]
[BlackElo "-"]
[PicoTimeControl "0"]
[PicoRemTimeW "0"]
[PicoRemTimeB "0"]

*"""


class FakeMessage:
    def __init__(self, game, play_mode):
        self.game = game
        self.play_mode = play_mode
        self.tc_init = {"internal_time": {chess.WHITE: 0, chess.BLACK: 0}}


class FakePicoTutor:
    def __init__(self, eval_moves):
        self.eval_moves = eval_moves

    def get_eval_moves(self):
        return self.eval_moves


class FakeEmailer:
    def __init__(self):
        self.sent = []

    def send(self, subject, text, file_name):
        self.sent.append((subject, text, file_name))


class TestEmailer(unittest.TestCase):
    def test_starttls_smtp_does_not_enable_debug_output_that_logs_credentials(self):
        emailer = Emailer(email="to@example.org")
        emailer.set_smtp(
            sserver="smtp.example.org",
            suser="user",
            spass="secret",
            sfrom="from@example.org",
            sport=587,
            sstarttls=True,
        )
        with tempfile.NamedTemporaryFile("w", suffix=".pgn", delete=False) as pgn_file:
            pgn_file.write("*")
        self.addCleanup(os.remove, pgn_file.name)

        with patch("pgn.SMTP") as smtp:
            emailer._use_smtp(subject="game", body="body", path=pgn_file.name)

        conn = smtp.return_value
        conn.login.assert_called_once_with("user", "secret")
        for debug_call in conn.set_debuglevel.call_args_list:
            self.assertFalse(debug_call.args[0])


class TestPgnDisplay(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.testee = PgnDisplay("test", None, {}, self.loop)
        ModeInfo.set_game_ending(result="*")
        self.addCleanup(lambda: ModeInfo.set_game_ending(result="*"))

    def test_generate_pgn(self):
        game = chess.Board()
        msg = FakeMessage(game, PlayMode.USER_WHITE)

        # Freeze the date so a run across midnight cannot change it between the two reads.
        with patch("pgn.datetime") as fake_datetime:
            fake_datetime.date.today.return_value = datetime.date(2024, 5, 17)
            pgn = self.testee._generate_pgn_from_message(msg)
        empty_game = EMPTY_GAME.format("2024.05.17", self.testee.startime)

        self.assertEqual(str(pgn), empty_game)

    def test_engine_match_uses_clean_local_and_remote_engine_names(self):
        game = chess.Board()
        msg = FakeMessage(game, PlayMode.USER_BLACK)
        msg.mode = Mode.ENGINE_MATCH
        self.testee.engine_name = "Boris"
        self.testee.engine_elo = "985"
        self.testee.level_text = Mock(large_text="2-Bad Gyal")
        self.loop.run_until_complete(
            self.testee._process_message(
                Message.SYSTEM_INFO(
                    info={
                        "engine_match_remote_engine_name": "Lc0 v0.32.0",
                        "engine_match_remote_engine_elo": "2500",
                    }
                )
            )
        )

        pgn = self.testee._generate_pgn_from_message(msg)

        self.assertEqual("Boris", pgn.headers["White"])
        self.assertEqual("Lc0 v0.32.0", pgn.headers["Black"])
        self.assertEqual("985", pgn.headers["WhiteElo"])
        self.assertEqual("2500", pgn.headers["BlackElo"])

    def test_add_picotutor_evaluation_adds_better_pv_as_sibling_variation(self):
        board = chess.Board()
        user_move = chess.Move.from_uci("e2e4")
        board.push(user_move)
        game = chess.pgn.Game.from_board(board)
        self.testee.set_picotutor(
            FakePicoTutor(
                {
                    (1, user_move, chess.BLACK): {
                        "nag": chess.pgn.NAG_MISTAKE,
                        "best_move": "Nf3",
                        "user_move": "e4",
                        "CPL": 1000,
                        "score": 0,
                        "variations": [{"moves": ["g1f3", "d7d5"], "score": 1000, "mate": 0}],
                    }
                }
            )
        )

        self.testee.add_picotutor_evaluation(game)

        self.assertEqual([variation.move.uci() for variation in game.variations], ["e2e4", "g1f3"])
        side_line = game.variations[1]
        self.assertEqual(side_line.parent, game)
        self.assertEqual(side_line.variations[0].move.uci(), "d7d5")

        evaluated_node = game.next()
        self.assertEqual(evaluated_node.nags, {chess.pgn.NAG_MISTAKE})
        self.assertEqual(evaluated_node.comment, "? [%eval 0.00] [%bestmove Nf3] [%cpl 1000]")
        self.assertEqual(evaluated_node.eval().white().score(), 0)
        exported = game.accept(chess.pgn.StringExporter(headers=False, comments=True, variations=True))
        self.assertIn("$2 { ? [%eval 0.00] [%bestmove Nf3] [%cpl 1000] }", exported)

    def test_picotutor_evaluation_uses_white_perspective_and_pawn_decimals(self):
        board = chess.Board()
        white_move = chess.Move.from_uci("e2e4")
        black_move = chess.Move.from_uci("e7e5")
        board.push(white_move)
        board.push(black_move)
        game = chess.pgn.Game.from_board(board)
        self.testee.set_picotutor(
            FakePicoTutor(
                {
                    (1, white_move, chess.BLACK): {
                        "nag": chess.pgn.NAG_GOOD_MOVE,
                        "best_move": "e4",
                        "CPL": 0,
                        "score": 50,
                        "deep_low_diff": 12,
                    },
                    (2, black_move, chess.WHITE): {
                        "nag": chess.pgn.NAG_MISTAKE,
                        "best_move": "c5",
                        "CPL": 40,
                        "score": 50,
                    },
                }
            )
        )

        self.testee.add_picotutor_evaluation(game)

        white_node, black_node = list(game.mainline())
        self.assertEqual(
            white_node.comment,
            "! [%eval 0.50] [%bestmove e4] [%cpl 0] [%pico_ds 12]",
        )
        self.assertEqual(black_node.comment, "? [%eval -0.50] [%bestmove c5] [%cpl 40]")
        self.assertEqual(white_node.eval().white().score(), 50)
        self.assertEqual(black_node.eval().white().score(), -50)

    def test_picotutor_mate_evaluation_uses_white_perspective(self):
        board = chess.Board()
        white_move = chess.Move.from_uci("e2e4")
        black_move = chess.Move.from_uci("e7e5")
        board.push(white_move)
        board.push(black_move)
        game = chess.pgn.Game.from_board(board)
        self.testee.set_picotutor(
            FakePicoTutor(
                {
                    (1, white_move, chess.BLACK): {
                        "nag": chess.pgn.NAG_GOOD_MOVE,
                        "mate": 3,
                        "CPL": 0,
                    },
                    (2, black_move, chess.WHITE): {
                        "nag": chess.pgn.NAG_GOOD_MOVE,
                        "mate": 3,
                        "CPL": 0,
                    },
                }
            )
        )

        self.testee.add_picotutor_evaluation(game)

        white_node, black_node = list(game.mainline())
        self.assertEqual(white_node.comment, "! [%eval #3] [%cpl 0]")
        self.assertEqual(black_node.comment, "! [%eval #-3] [%cpl 0]")
        self.assertEqual(white_node.eval().white().mate(), 3)
        self.assertEqual(black_node.eval().white().mate(), -3)

        exported = game.accept(chess.pgn.StringExporter(headers=False, comments=True, variations=True))
        reparsed = chess.pgn.read_game(io.StringIO(exported))
        reparsed_white, reparsed_black = list(reparsed.mainline())
        self.assertEqual(reparsed_white.eval().white().mate(), 3)
        self.assertEqual(reparsed_black.eval().white().mate(), -3)

    def test_add_picotutor_evaluation_does_not_duplicate_existing_first_move(self):
        board = chess.Board()
        user_move = chess.Move.from_uci("e2e4")
        board.push(user_move)
        game = chess.pgn.Game.from_board(board)
        self.testee.set_picotutor(
            FakePicoTutor(
                {
                    (1, user_move, chess.BLACK): {
                        "nag": chess.pgn.NAG_MISTAKE,
                        "best_move": "Nf3",
                        "user_move": "e4",
                        "CPL": 1000,
                        "score": 0,
                        "variations": [{"moves": ["g1f3", "d7d5"], "score": 1000, "mate": 0}],
                    }
                }
            )
        )

        self.testee.add_picotutor_evaluation(game)
        self.testee.add_picotutor_evaluation(game)

        self.assertEqual([variation.move.uci() for variation in game.variations], ["e2e4", "g1f3"])

    def test_add_picotutor_evaluation_ignores_invalid_variation_data(self):
        board = chess.Board()
        user_move = chess.Move.from_uci("e2e4")
        board.push(user_move)
        game = chess.pgn.Game.from_board(board)
        self.testee.set_picotutor(
            FakePicoTutor(
                {
                    (1, user_move, chess.BLACK): {
                        "nag": chess.pgn.NAG_MISTAKE,
                        "best_move": "Nf3",
                        "user_move": "e4",
                        "CPL": 1000,
                        "score": 0,
                        "variations": [
                            {"moves": ["not-a-move"], "score": 1000, "mate": 0},
                            {"moves": ["e7e5"], "score": 900, "mate": 0},
                        ],
                    }
                }
            )
        )

        self.testee.add_picotutor_evaluation(game)

        self.assertEqual([variation.move.uci() for variation in game.variations], ["e2e4"])

    def test_add_picotutor_variations_to_game_exports_without_comments(self):
        board = chess.Board()
        user_move = chess.Move.from_uci("e2e4")
        board.push(user_move)
        game = chess.pgn.Game.from_board(board)
        add_picotutor_variations_to_game(
            game,
            FakePicoTutor(
                {
                    (1, user_move, chess.BLACK): {
                        "variations": [{"moves": ["g1f3", "d7d5"], "score": 1000, "mate": 0}],
                    }
                }
            ),
        )

        pgn_text = game.accept(chess.pgn.StringExporter(headers=False, comments=False, variations=True))

        self.assertEqual(pgn_text, "1. e4 ( 1. Nf3 d5 ) *")

    def test_picotutor_evaluation_matches_absolute_ply_of_custom_fen_root(self):
        board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 b - - 0 20")
        black_move = chess.Move.from_uci("e8d8")
        white_move = chess.Move.from_uci("e2e4")
        board.push(black_move)
        board.push(white_move)
        game = chess.pgn.Game.from_board(board)
        # Tutor keys use board.ply() after the move: 39 at the root, 40 and 41 after the moves
        eval_moves = {
            (41, white_move, chess.BLACK): {
                "nag": chess.pgn.NAG_MISTAKE,
                "score": 0,
                "variations": [{"moves": ["e2e3", "d8e8"], "score": 0, "mate": 0}],
            }
        }
        self.testee.set_picotutor(FakePicoTutor(eval_moves))

        self.testee.add_picotutor_evaluation(game)

        evaluated_node = game.next().next()
        self.assertEqual(evaluated_node.nags, {chess.pgn.NAG_MISTAKE})
        self.assertEqual([v.move.uci() for v in game.next().variations], ["e2e4", "e2e3"])

        other_game = chess.pgn.Game.from_board(board)
        add_picotutor_variations_to_game(other_game, FakePicoTutor(eval_moves))
        self.assertEqual([v.move.uci() for v in other_game.next().variations], ["e2e4", "e2e3"])

    def test_picotutor_export_walks_the_mainline_once_per_game(self):
        board = chess.Board()
        eval_moves = {}
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6"):
            move = chess.Move.from_uci(uci)
            board.push(move)
            eval_moves[(board.ply(), move, board.turn)] = {"nag": chess.pgn.NAG_NULL, "score": 0, "variations": []}
        self.testee.set_picotutor(FakePicoTutor(eval_moves))

        for export in (self.testee.add_picotutor_evaluation, lambda g: add_picotutor_variations_to_game(g, FakePicoTutor(eval_moves))):
            game = chess.pgn.Game.from_board(board)
            with patch.object(chess.pgn.Game, "mainline", autospec=True, side_effect=chess.pgn.Game.mainline) as mainline:
                export(game)
            self.assertEqual(mainline.call_count, 1)

    def test_pgn_has_variations_detects_root_and_nested_side_lines(self):
        root_variation_game = chess.pgn.Game()
        root_variation_game.add_variation(chess.Move.from_uci("e2e4"))
        root_variation_game.add_variation(chess.Move.from_uci("g1f3"))
        self.assertTrue(pgn_has_variations(root_variation_game))

        nested_variation_game = chess.pgn.Game()
        mainline = nested_variation_game.add_variation(chess.Move.from_uci("e2e4"))
        mainline.add_variation(chess.Move.from_uci("e7e5"))
        mainline.add_variation(chess.Move.from_uci("c7c5"))
        self.assertTrue(pgn_has_variations(nested_variation_game))

    def test_pgn_has_variations_ignores_plain_mainline(self):
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        board.push(chess.Move.from_uci("e7e5"))
        self.assertFalse(pgn_has_variations(chess.pgn.Game.from_board(board)))

    def test_pgn_variation_review_points_list_mainline_side_variations(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 e5 2. Nf3 ( 2. Bc4 Nf6 ) Nc6 *"))

        self.assertEqual(
            pgn_variation_review_points(game),
            [
                {
                    "halfmove": 3,
                    "target_halfmove": 2,
                    "move_no": "2.",
                    "user_move": "Nf3",
                    "reason": "variation",
                }
            ],
        )

    def test_pgn_variation_review_points_ignore_plain_comments(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 {Comment only} e5 *"))

        self.assertEqual(pgn_variation_review_points(game), [])

    def test_preserve_loaded_pgn_variations_copies_matching_loaded_side_lines(self):
        loaded_game = chess.pgn.read_game(io.StringIO("1. e4 ( 1. Nf3 d5 ) e5 *"))
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        board.push(chess.Move.from_uci("e7e5"))
        target_game = chess.pgn.Game.from_board(board)

        preserve_loaded_pgn_variations(target_game, loaded_game)

        pgn_text = target_game.accept(chess.pgn.StringExporter(headers=False, comments=False, variations=True))
        self.assertEqual(pgn_text, "1. e4 ( 1. Nf3 d5 ) 1... e5 *")

    def test_save_pgn_preserves_loaded_side_lines(self):
        loaded_game = chess.pgn.read_game(
            io.StringIO('[Result "0-1"]\n\n1. e4 ( 1. Nf3 d5 ) e5 0-1')
        )
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        board.push(chess.Move.from_uci("e7e5"))
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        msg.mode = None

        with tempfile.TemporaryDirectory() as tmpdir:
            saved_path = os.path.join(tmpdir, "saved.pgn")
            msg.pgn_filename = os.path.relpath(saved_path, "games")
            testee = PgnDisplay(
                tmpdir + "/games.pgn",
                FakeEmailer(),
                {"headers": {"Result": "*"}, "variant": "chess", "loaded_pgn_game": loaded_game},
                self.loop,
            )
            testee._save_pgn(msg)

            with open(saved_path, "r") as saved_file:
                saved_text = saved_file.read()

        self.assertIn("( 1. Nf3 d5 )", saved_text)
        self.assertIn('[Result "0-1"]', saved_text)
        self.assertTrue(saved_text.rstrip().endswith("0-1"))

    def test_explicit_save_writes_custom_position_without_moves(self):
        board = chess.Board("4k3/8/8/8/8/8/P7/4K3 w - - 0 7")

        with tempfile.TemporaryDirectory() as tmpdir:
            saved_path = os.path.join(tmpdir, "saved.pgn")
            message = Message.SAVE_GAME(
                tc_init={"internal_time": {chess.WHITE: 0, chess.BLACK: 0}},
                play_mode=PlayMode.USER_WHITE,
                game=board,
                pgn_filename=os.path.relpath(saved_path, "games"),
                mode=Mode.NORMAL,
            )
            testee = PgnDisplay(
                tmpdir + "/games.pgn",
                FakeEmailer(),
                {"headers": {}, "variant": "chess", "loaded_pgn_game": None},
                self.loop,
            )

            self.loop.run_until_complete(testee._process_message(message))

            with open(saved_path, "r") as saved_file:
                saved_text = saved_file.read()

        self.assertIn('[SetUp "1"]', saved_text)
        self.assertIn('[FEN "4k3/8/8/8/8/8/P7/4K3 w - - 0 7"]', saved_text)
        self.assertTrue(saved_text.rstrip().endswith("*"))

    def test_explicit_save_writes_unicode_headers_as_utf8(self):
        board = chess.Board()
        message = FakeMessage(board, PlayMode.USER_WHITE)
        message.mode = Mode.NORMAL

        with tempfile.TemporaryDirectory() as tmpdir:
            saved_path = os.path.join(tmpdir, "saved.pgn")
            message.pgn_filename = os.path.relpath(saved_path, "games")
            testee = PgnDisplay(
                tmpdir + "/games.pgn",
                FakeEmailer(),
                {"headers": {"Event": "Café Schaak"}, "variant": "chess", "loaded_pgn_game": None},
                self.loop,
            )

            testee._save_pgn(message)

            with open(saved_path, "r", encoding="utf-8") as saved_file:
                saved_text = saved_file.read()

        self.assertIn('[Event "Café Schaak"]', saved_text)

    def test_shutdown_abort_does_not_resave_game_with_definitive_result(self):
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        message = Message.GAME_ENDS(
            tc_init={"internal_time": {chess.WHITE: 0, chess.BLACK: 0}},
            result=GameResult.ABORT,
            play_mode=PlayMode.USER_WHITE,
            game=board,
            mode=Mode.NORMAL,
        )
        self.testee._save_and_email_pgn = AsyncMock()
        ModeInfo.set_game_ending(result="1/2-1/2")

        self.loop.run_until_complete(self.testee._process_message(message))

        self.testee._save_and_email_pgn.assert_not_called()

    def test_consumer_skips_ignored_messages_without_throttling_sleep(self):
        for _ in range(20):
            self.testee.msg_queue.put_nowait(Message.CLOCK_TIME(time_white=1, time_black=1, low_time=False))
        self.testee.msg_queue.put_nowait(Message.START_NEW_GAME(game=chess.Board(), newgame=True))
        sleep = AsyncMock()

        async def run():
            with patch("pgn.asyncio.sleep", sleep):
                task = asyncio.create_task(self.testee.message_consumer())
                await self.testee.msg_queue.join()
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        self.testee.startime = None
        self.loop.run_until_complete(run())

        self.assertIsNotNone(self.testee.startime)  # START_NEW_GAME still processed
        self.assertEqual(2, sleep.await_count)  # only the handled message is throttled

    def test_abort_still_autosaves_unfinished_game(self):
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        message = Message.GAME_ENDS(
            tc_init={"internal_time": {chess.WHITE: 0, chess.BLACK: 0}},
            result=GameResult.ABORT,
            play_mode=PlayMode.USER_WHITE,
            game=board,
            mode=Mode.NORMAL,
        )
        self.testee._save_and_email_pgn = AsyncMock()

        self.loop.run_until_complete(self.testee._process_message(message))

        self.testee._save_and_email_pgn.assert_called_once_with(message)

    def test_game_end_duplicate_check_uses_final_pgn_with_variations(self):
        user_move = chess.Move.from_uci("e2e4")
        board = chess.Board()
        board.push(user_move)
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        eval_key = (1, user_move, chess.BLACK)
        emailer = FakeEmailer()

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", emailer, {"headers": {}, "variant": "chess"}, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"

            testee.set_picotutor(
                FakePicoTutor(
                    {
                        eval_key: {
                            "nag": chess.pgn.NAG_MISTAKE,
                            "best_move": "Nf3",
                            "user_move": "e4",
                            "CPL": 1000,
                            "score": 0,
                            "variations": [{"moves": ["g1f3", "d7d5"], "score": 1000, "mate": 0}],
                        }
                    }
                )
            )
            self.loop.run_until_complete(testee._save_and_email_pgn(msg))
            self.assertEqual(len(emailer.sent), 1)

            self.loop.run_until_complete(testee._save_and_email_pgn(msg))
            self.assertEqual(len(emailer.sent), 1)

            testee.set_picotutor(
                FakePicoTutor(
                    {
                        eval_key: {
                            "nag": chess.pgn.NAG_MISTAKE,
                            "best_move": "Nf3",
                            "user_move": "e4",
                            "CPL": 1000,
                            "score": 0,
                            "variations": [{"moves": ["g1f3", "e7e5"], "score": 1000, "mate": 0}],
                        }
                    }
                )
            )
            self.loop.run_until_complete(testee._save_and_email_pgn(msg))
            self.assertEqual(len(emailer.sent), 2)

    def test_game_end_email_is_sent_off_the_event_loop_thread(self):
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        send_threads = []
        emailer = Mock(send=lambda *args: send_threads.append(threading.get_ident()))

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", emailer, {"headers": {}, "variant": "chess"}, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"
            self.loop.run_until_complete(testee._save_and_email_pgn(msg))

        self.assertEqual(len(send_threads), 1)
        self.assertNotEqual(send_threads[0], threading.get_ident())

    def test_email_delivery_uses_network_timeouts(self):
        emailer = Emailer(email="user@example.com", mailgun_key=base64.b64encode(b"key").decode())
        emailer.set_smtp(sserver="smtp.example.com")

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "games.pgn")
            with open(path, "w", encoding="utf-8") as pgn_file:
                pgn_file.write("*")
            with patch("pgn.SMTP") as smtp, patch("pgn.requests.post") as post:
                emailer.send("Game PGN", "*", path)

        smtp.assert_called_once_with("smtp.example.com", timeout=EMAIL_TIMEOUT_SECONDS)
        self.assertEqual(post.call_args.kwargs["timeout"], EMAIL_TIMEOUT_SECONDS)

    def test_smtp_encryption_uses_ssl_connection(self):
        emailer = Emailer(email="user@example.com", mailgun_key=None)
        emailer.set_smtp(sserver="smtp.example.com", sencryption=True, suser="u", spass="p", sport=587)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "games.pgn")
            with open(path, "w", encoding="utf-8") as pgn_file:
                pgn_file.write("*")
            with patch("pgn.SMTP_SSL") as smtp_ssl, patch("pgn.SMTP") as smtp:
                emailer.send("Game PGN", "*", path)

        smtp.assert_not_called()
        smtp_ssl.assert_called_once()
        self.assertEqual(smtp_ssl.call_args.args, ("smtp.example.com",))
        self.assertEqual(smtp_ssl.call_args.kwargs["timeout"], EMAIL_TIMEOUT_SECONDS)
        smtp_ssl.return_value.login.assert_called_once_with("u", "p")

    def test_smtp_starttls_without_user_still_sends(self):
        emailer = Emailer(email="user@example.com", mailgun_key=None)
        emailer.set_smtp(sserver="smtp.example.com", sstarttls=True, sport=587)

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "games.pgn")
            with open(path, "w", encoding="utf-8") as pgn_file:
                pgn_file.write("*")
            with patch("pgn.SMTP") as smtp:
                emailer.send("Game PGN", "*", path)

        smtp.return_value.starttls.assert_called_once()
        smtp.return_value.login.assert_not_called()
        smtp.return_value.sendmail.assert_called_once()

    def test_saves_work_without_web_server_headers(self):
        # Without --web-server nothing creates shared["headers"]
        board = chess.Board()
        board.push(chess.Move.from_uci("e2e4"))
        msg = FakeMessage(board, PlayMode.USER_WHITE)

        with tempfile.TemporaryDirectory() as tmpdir:
            saved_path = os.path.join(tmpdir, "saved.pgn")
            msg.pgn_filename = os.path.relpath(saved_path, "games")
            testee = PgnDisplay(tmpdir + "/games.pgn", FakeEmailer(), {"variant": "chess"}, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"

            self.loop.run_until_complete(testee._save_and_email_pgn(msg))
            testee._save_pgn(msg)

            with open(testee.last_file_name, encoding="utf-8") as saved_file:
                self.assertIn("1. e4", saved_file.read())
            with open(saved_path, encoding="utf-8") as saved_file:
                self.assertIn("1. e4", saved_file.read())

    def test_game_end_save_ignores_stale_pending_move_after_mate(self):
        board = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4", "d8h4"):
            board.push(chess.Move.from_uci(move))
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        emailer = FakeEmailer()
        shared = {
            "headers": {},
            "variant": "chess",
            "pending_computer_move": {"move": "e8e7"},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", emailer, shared, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"
            ModeInfo.set_game_ending(result="0-1")

            self.loop.run_until_complete(testee._save_and_email_pgn(msg))

            with open(testee.last_file_name, encoding="utf-8") as saved_file:
                saved_text = saved_file.read()

        self.assertEqual("d8h4", msg.game.peek().uci())
        self.assertIn("Qh4#", saved_text)
        self.assertNotIn("Ke7", saved_text)

    def test_game_end_save_includes_legal_pending_move(self):
        board = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4"):
            board.push(chess.Move.from_uci(move))
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        emailer = FakeEmailer()
        shared = {
            "headers": {},
            "variant": "chess",
            "pending_computer_move": {"move": "d8h4"},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", emailer, shared, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"
            ModeInfo.set_game_ending(result="0-1")

            self.loop.run_until_complete(testee._save_and_email_pgn(msg))

            with open(testee.last_file_name, encoding="utf-8") as saved_file:
                saved_text = saved_file.read()

        self.assertEqual("d8h4", msg.game.peek().uci())
        self.assertIn("Qh4#", saved_text)

    def test_game_end_save_includes_pending_atomic_move_from_custom_root(self):
        root_fen = "4k3/8/8/8/8/8/8/R3K3 b Q - 0 1"
        board = chess.Board(root_fen)
        board.push_uci("e8e7")
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        shared = {
            "headers": {},
            "variant": "atomic",
            "pending_computer_move": {"move": "a1a2"},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", FakeEmailer(), shared, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"
            self.loop.run_until_complete(testee._save_and_email_pgn(msg))
            with open(testee.last_file_name, encoding="utf-8") as saved_file:
                saved_text = saved_file.read()

        self.assertEqual("a1a2", msg.game.peek().uci())
        self.assertIn('[FEN "' + root_fen + '"]', saved_text)
        self.assertIn("Ra2", saved_text)

    def test_game_end_save_rejects_pending_move_illegal_in_atomic(self):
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
        msg = FakeMessage(board, PlayMode.USER_WHITE)
        emailer = FakeEmailer()
        shared = {
            "headers": {},
            "variant": "atomic",
            # Qxb2 explodes the rook on a1 in Atomic, so a1-a2 must not be
            # appended even though it remains legal on the standard board.
            "pending_computer_move": {"move": "a1a2"},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            testee = PgnDisplay(tmpdir + "/games.pgn", emailer, shared, self.loop)
            testee.last_file_name = tmpdir + "/last_game.pgn"
            ModeInfo.set_game_ending(result="*")

            self.loop.run_until_complete(testee._save_and_email_pgn(msg))

            with open(testee.last_file_name, encoding="utf-8") as saved_file:
                saved_text = saved_file.read()

        self.assertEqual("f6b2", msg.game.peek().uci())
        self.assertIn("Qxb2", saved_text)
        self.assertNotIn("Ra2", saved_text)
