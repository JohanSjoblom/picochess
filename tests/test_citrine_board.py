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


if __name__ == "__main__":
    unittest.main()
