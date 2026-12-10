import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import chess

from dgt.api import Message
from eboard.osa.board import OsaBoard, OsaDisplay, _osa_to_move
from utilities import msgdisplay_devices


class TestOsaDisplaySync(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        loop = asyncio.get_running_loop()
        self.board = OsaBoard(loop)
        self.board._connected = True
        self.sent = []

        async def record(text, wait_ack=True, ack_timeout=0.0):
            self.sent.append(text)

        self.board._send = record
        self.display = OsaDisplay(self.board, loop)
        self.consumer = asyncio.create_task(self.display.message_consumer())

    async def asyncTearDown(self):
        self.consumer.cancel()
        msgdisplay_devices.remove(self.display)

    async def _show(self, message):
        await self.display.add_to_queue(message)
        await asyncio.wait_for(self.display.msg_queue.join(), timeout=2.0)

    async def _engine_moves_first(self):
        game = chess.Board()
        game.push_uci("e2e4")
        with patch("eboard.osa.board.Observable.fire", new=AsyncMock()):
            await self.board._handle_move_line("e2-e4")  # human move
            await self.board.send_move(chess.Move.from_uci("e7e5"), game)
        self.sent.clear()

    async def test_completion_echo_of_engine_move_is_not_a_human_move(self):
        await self._engine_moves_first()
        with patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire:
            await self.board._handle_move_line("e7-e5   00:00")  # protocol echo
            await self.board._handle_move_line("e7-e5   00:04")  # physical completion
            fire.assert_not_awaited()
            self.assertEqual(self.board._turn, chess.WHITE)
            self.assertTrue(self.board._awaiting_human_reply)

            await self.board._handle_move_line("  2. g1-f3   00:09")  # human reply
            self.assertEqual(fire.await_args.args[0].move, chess.Move.from_uci("g1f3"))
            self.assertIsNone(self.board._last_sent_sig)

    async def test_castling_reply_to_engine_castling_is_forwarded(self):
        game = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        with patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire:
            await self.board.send_move(chess.Move.from_uci("e1g1"), game)
            await self.board._handle_move_line("  1. O-O   00:00")  # echo
            fire.reset_mock()
            await self.board._handle_move_line("O-O   00:05")  # human castles too
            self.assertEqual(fire.await_args.args[0].move, chess.Move.from_uci("e8g8"))

    async def test_take_back_resyncs_side_to_move(self):
        game = chess.Board()
        game.push_uci("e2e4")
        self.board._turn = chess.WHITE  # stale: one ply was taken back on the board

        await self._show(Message.TAKE_BACK(game=game))

        self.assertEqual(self.board._turn, chess.BLACK)

    async def test_picochess_new_game_resets_board_state(self):
        await self._engine_moves_first()

        await self._show(Message.START_NEW_GAME(game=chess.Board(), newgame=True))

        self.assertEqual(self.sent, ["NEW", "ANALYSIS", "BOARD ON"])
        self.assertFalse(self.board._awaiting_human_reply)
        self.assertEqual(self.board._turn, chess.WHITE)
        await self.board.set_computer_color(True)  # user picks Black before a move
        self.assertEqual(self.sent[-3:], ["NEW", "BOARD OFF", "PLAY"])

    async def test_board_button_new_game_is_not_sent_back(self):
        await self._engine_moves_first()
        with patch("eboard.osa.board.Observable.fire", new=AsyncMock()):
            await self.board._handle_line("New Game")
        self.board._newgame_arm_task.cancel()
        self.sent.clear()

        await self._show(Message.START_NEW_GAME(game=chess.Board(), newgame=True))

        self.assertNotIn("NEW", self.sent)

    async def test_user_black_resets_armed_board_before_flip(self):
        # connect, new_game() and a board reset all leave the board armed
        # (ANALYSIS + BOARD ON), and PLAY only flips from the clean post-NEW state.
        await self.board._arm_after_reset()
        self.sent.clear()

        await self.board.set_computer_color(True)

        self.assertEqual(self.sent, ["NEW", "BOARD OFF", "PLAY"])
        self.assertEqual(self.board._pending_new_acks, 1)  # its "New Game" reply is swallowed

    async def test_user_black_cancels_pending_board_reset_rearm(self):
        with patch("eboard.osa.board.Observable.fire", new=AsyncMock()):
            await self.board._handle_line("New Game")  # physical reset
        arm_task = self.board._newgame_arm_task

        await self.board.set_computer_color(True)
        await asyncio.sleep(0)

        self.assertTrue(arm_task.cancelled())
        self.assertNotIn("ANALYSIS", self.sent)


class FakeWriter:
    """Serial link whose board answers each command with the ready prompt, or
    never (ack=False); the ack for hold is left to the test. The link drops when
    fail_on is written (every later write fails too), or right after the board
    answers eof_after."""

    def __init__(self, board, ack=True, fail_on=None, eof_after=None, hold=None):
        self.board, self.ack, self.fail_on, self.eof_after = board, ack, fail_on, eof_after
        self.hold = hold
        self.sent = []
        self.dead = False

    def write(self, data):
        text = data.decode().strip()
        if self.fail_on and (self.dead or text.startswith(self.fail_on)):
            self.dead = True
            raise OSError("link down")
        self.sent.append(text)
        if self.ack and text != self.hold:
            self.board._reader.feed_data(b">\x17")
        if text == self.eof_after:
            self.board._reader.feed_eof()

    async def drain(self):
        pass

    def close(self):
        pass


class TestOsaReconnect(unittest.IsolatedAsyncioTestCase):
    def _board(self, writers):
        """A connected board whose port reopens with the given writers, one per attempt."""
        board = OsaBoard(asyncio.get_running_loop())
        board._port = "/dev/rfcomm0"
        board._connected = True
        board._reader = asyncio.StreamReader()
        board._read_task = asyncio.create_task(board._read_loop())
        writers = iter(writers)

        async def open_port():
            board._reader = asyncio.StreamReader()
            board._writer = next(writers)
            return True

        board._open_port = open_port
        return board

    async def _play_engine_move(self, board):
        move = chess.Move.from_uci("e7e5")
        game = chess.Board()
        game.push_uci("e2e4")
        with (
            patch("eboard.osa.board._RECONNECT_DELAY", 0.01),
            patch("eboard.osa.board._ACK_TIMEOUT", 0.05),
            patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire,
            patch("eboard.osa.board.DisplayMsg.show", new=AsyncMock()) as show,
        ):
            await board.send_move(move, game)
            fire.assert_not_awaited()  # not delivered yet, so picochess must keep waiting
            self.assertEqual(board._pending_move[0], move)
            await asyncio.wait_for(board._reconnect_task, timeout=1.0)
        board._read_task.cancel()
        self.assertTrue(board._connected)
        self.assertEqual(fire.await_count, 1)
        self.assertEqual(fire.await_args.args[0].move, move)
        states = [m.connected for (m,), _ in show.await_args_list if isinstance(m, Message.EBOARD_CONNECTION)]
        self.assertEqual(states, [False, True])

    async def test_move_write_failure_keeps_engine_move_pending_until_reconnect(self):
        reopened = FakeWriter(None)
        board = self._board([reopened])
        reopened.board = board
        board._writer = FakeWriter(board, fail_on="MOVE")
        await self._play_engine_move(board)
        self.assertEqual(reopened.sent, ["OPEN", "MOVE E7-E5", "BOARD ON", "ANALYSIS"])

    async def test_reconnect_retries_when_link_drops_right_after_open_ack(self):
        dropping, answering = FakeWriter(None, eof_after="OPEN"), FakeWriter(None)
        board = self._board([dropping, answering])
        dropping.board = answering.board = board
        board._writer = FakeWriter(board, fail_on="MOVE")
        await self._play_engine_move(board)
        self.assertEqual(dropping.sent, ["OPEN"])
        self.assertEqual(answering.sent, ["OPEN", "MOVE E7-E5", "BOARD ON", "ANALYSIS"])

    async def test_board_on_failure_after_acked_move_rearms_board_after_reconnect(self):
        reopened = FakeWriter(None)
        board = self._board([reopened])
        reopened.board = board
        board._writer = first = FakeWriter(board, fail_on="BOARD ON")
        move = chess.Move.from_uci("e7e5")
        game = chess.Board()
        game.push_uci("e2e4")
        with (
            patch("eboard.osa.board._RECONNECT_DELAY", 0.01),
            patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire,
            patch("eboard.osa.board.DisplayMsg.show", new=AsyncMock()),
        ):
            await board.send_move(move, game)
            await asyncio.wait_for(board._reconnect_task, timeout=1.0)
        board._read_task.cancel()
        sent = first.sent + reopened.sent
        self.assertEqual(sent.count("MOVE E7-E5"), 1)
        self.assertEqual(reopened.sent, ["OPEN", "BOARD ON", "ANALYSIS"])
        self.assertTrue(board._board_on)
        self.assertTrue(board._awaiting_human_reply)
        self.assertFalse(board._finish_move_pending)
        self.assertEqual(fire.await_count, 1)
        self.assertEqual(fire.await_args.args[0].move, move)

    async def test_new_game_during_outage_resets_board_before_next_move(self):
        reopened = FakeWriter(None)
        board = self._board([reopened])
        reopened.board = board
        board._writer = FakeWriter(board, fail_on="BOARD OFF")
        board._at_new_game = False
        board._game_started = True
        board._computer_is_white = False
        board._last_sent_sig = "E7-E5"
        move = chess.Move.from_uci("e2e4")  # the engine opens the new game
        with (
            patch("eboard.osa.board._RECONNECT_DELAY", 0.01),
            patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire,
            patch("eboard.osa.board.DisplayMsg.show", new=AsyncMock()),
        ):
            board._reader.feed_eof()  # the Bluetooth link drops
            while board._reconnect_task is None:
                await asyncio.sleep(0)
            await board.new_game()
            self.assertFalse(board._game_started)
            self.assertIsNone(board._computer_is_white)
            self.assertIsNone(board._last_sent_sig)
            await board.send_move(move, chess.Board())
            fire.assert_not_awaited()
            await asyncio.wait_for(board._reconnect_task, timeout=1.0)
        board._read_task.cancel()
        self.assertEqual(
            reopened.sent,
            ["OPEN", "NEW", "ANALYSIS", "BOARD ON", "BOARD OFF", "MOVE E2-E4", "BOARD ON", "ANALYSIS"],
        )
        self.assertFalse(board._new_game_pending)
        self.assertEqual(fire.await_args.args[0].move, move)

    async def test_engine_move_during_reconnect_reset_waits_until_board_is_rearmed(self):
        reopened = FakeWriter(None, hold="NEW")
        board = self._board([reopened])
        reopened.board = board
        board._writer = FakeWriter(board)
        board._at_new_game = False
        move = chess.Move.from_uci("e2e4")
        with (
            patch("eboard.osa.board._RECONNECT_DELAY", 0.01),
            patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire,
            patch("eboard.osa.board.DisplayMsg.show", new=AsyncMock()),
        ):
            board._reader.feed_eof()  # the Bluetooth link drops
            while board._reconnect_task is None:
                await asyncio.sleep(0)
            reconnect = board._reconnect_task
            await board.new_game()
            while "NEW" not in reopened.sent:  # the reconnect waits for the NEW ack
                await asyncio.sleep(0.005)
            engine = asyncio.create_task(board.send_move(move, chess.Board()))
            for _ in range(5):
                await asyncio.sleep(0)
            board._reader.feed_data(b">\x17")  # the board acknowledges NEW
            await asyncio.wait_for(engine, timeout=1.0)
            await asyncio.wait_for(reconnect, timeout=1.0)
        board._read_task.cancel()
        self.assertEqual(
            reopened.sent,
            ["OPEN", "NEW", "ANALYSIS", "BOARD ON", "BOARD OFF", "MOVE E2-E4", "BOARD ON", "ANALYSIS"],
        )
        self.assertEqual(fire.await_count, 1)
        self.assertEqual(fire.await_args.args[0].move, move)

    async def test_reconnect_waits_for_open_ack_before_sending_engine_move(self):
        silent, answering = FakeWriter(None, ack=False), FakeWriter(None)
        board = self._board([silent, answering])
        silent.board = answering.board = board
        board._writer = FakeWriter(board, fail_on="MOVE")
        await self._play_engine_move(board)
        self.assertEqual(silent.sent, ["OPEN"])
        self.assertEqual(answering.sent, ["OPEN", "MOVE E7-E5", "BOARD ON", "ANALYSIS"])

    async def test_link_drop_reconnects_and_delivers_engine_move(self):
        board = OsaBoard(asyncio.get_running_loop())
        board._port = "/dev/rfcomm0"
        board._connected = True
        board._reader = asyncio.StreamReader()
        board._reader.feed_eof()  # the Bluetooth link drops
        sent = []

        async def record(text, wait_ack=True, ack_timeout=0.0):
            sent.append(text)
            return True

        opens = [False, True]  # rfcomm not back on the first retry

        async def open_port():
            board._reader = asyncio.StreamReader()
            return opens.pop(0)

        board._send = record
        board._open_port = open_port
        move = chess.Move.from_uci("e7e5")
        game = chess.Board()
        game.push_uci("e2e4")
        with (
            patch("eboard.osa.board._RECONNECT_DELAY", 0.01),
            patch("eboard.osa.board.Observable.fire", new=AsyncMock()) as fire,
            patch("eboard.osa.board.DisplayMsg.show", new=AsyncMock()) as show,
        ):
            board._read_task = asyncio.create_task(board._read_loop())
            await board._read_task
            await board.send_move(move, game)  # engine move during the outage
            fire.assert_not_awaited()
            await asyncio.wait_for(board._reconnect_task, timeout=1.0)

        board._read_task.cancel()
        self.assertTrue(board._connected)
        self.assertEqual(sent[0], "OPEN")
        self.assertIn("MOVE E7-E5", sent)
        self.assertEqual(fire.await_args.args[0].move, move)
        states = [m.connected for (m,), _ in show.await_args_list if isinstance(m, Message.EBOARD_CONNECTION)]
        self.assertEqual(states, [False, True])


class TestOsaMoveParsing(unittest.TestCase):
    def test_promotion_piece_with_or_without_separator(self):
        for line in ("e7-e8/Q", "e7-e8=Q", "e7-e8Q", "d7xe8N  00:31"):
            with self.subTest(line=line):
                move = _osa_to_move(line, chess.WHITE)
                self.assertEqual(move.promotion, chess.KNIGHT if "N" in line else chess.QUEEN)


if __name__ == "__main__":
    unittest.main()
