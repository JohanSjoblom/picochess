import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import chess

from dgt.api import Message
from eboard.citrine.board import NovagBoard, NovagDisplay
from utilities import msgdisplay_devices


class _FakeWriter:
    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(data.decode("ascii").strip())

    async def drain(self):
        pass


class TestCitrineDisplaySync(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        loop = asyncio.get_running_loop()
        self.board = NovagBoard(loop)
        self.board._connected = True
        self.writer = _FakeWriter()
        self.board._writer = self.writer
        self.display = NovagDisplay(self.board, loop)
        self.consumer = asyncio.create_task(self.display.message_consumer())

    async def asyncTearDown(self):
        self.consumer.cancel()
        msgdisplay_devices.remove(self.display)

    async def _show(self, message):
        await self.display.add_to_queue(message)
        await asyncio.wait_for(self.display.msg_queue.join(), timeout=2.0)

    async def test_take_back_resyncs_side_to_move(self):
        game = chess.Board()
        game.push_uci("e2e4")
        self.board._turn = chess.WHITE  # stale: one ply was taken back on the board

        await self._show(Message.TAKE_BACK(game=game))

        self.assertEqual(self.board._turn, chess.BLACK)

    async def test_picochess_new_game_resets_board_and_orientation_lock(self):
        with patch("eboard.citrine.board.Observable.fire", new=AsyncMock()):
            await self.board._handle_move_line("e2-e4")  # first human move locks orientation
        self.writer.lines.clear()

        await self._show(Message.START_NEW_GAME(game=chess.Board(), newgame=True))

        self.assertIn("N", self.writer.lines)
        self.assertEqual(self.board._turn, chess.WHITE)
        await self.board.set_computer_color(True)
        self.assertEqual(self.writer.lines[-1], "F")

    async def test_board_button_new_game_is_not_sent_back(self):
        with patch("eboard.citrine.board.Observable.fire", new=AsyncMock()):
            await self.board._handle_move_line("e2-e4")
            await self.board._handle_line("New Game")
        self.writer.lines.clear()

        await self._show(Message.START_NEW_GAME(game=chess.Board(), newgame=True))

        self.assertNotIn("N", self.writer.lines)


class TestCitrineEchoSuppression(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.board = NovagBoard(asyncio.get_running_loop())
        self.board._connected = True
        self.board._writer = _FakeWriter()

    async def _send_white_castling(self):
        game = chess.Board("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        with patch("eboard.citrine.board.asyncio.sleep", new=AsyncMock()):
            await self.board.send_move(chess.Move.from_uci("e1g1"), game)

    async def test_numbered_echo_of_both_sends_is_suppressed(self):
        await self._send_white_castling()
        with patch("eboard.citrine.board.Observable.fire", new=AsyncMock()) as fire:
            await self.board._handle_move_line("10,  O-O")
            await self.board._handle_move_line("10,  O-O")

        fire.assert_not_awaited()
        self.assertEqual(self.board._turn, chess.BLACK)

    async def test_same_castling_reply_after_echo_window_is_a_human_move(self):
        await self._send_white_castling()
        with patch("eboard.citrine.board.Observable.fire", new=AsyncMock()) as fire:
            await self.board._handle_move_line("O-O")
            self.board._echo_deadline = self.board._loop.time()  # window has passed
            await self.board._handle_move_line("O-O")

        fire.assert_awaited_once()
        self.assertEqual(fire.await_args.args[0].move, chess.Move.from_uci("e8g8"))


if __name__ == "__main__":
    unittest.main()
