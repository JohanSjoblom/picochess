import asyncio
import unittest

from eboard.certabo.board import CertaboBoard
from eboard.chessnut.board import ChessnutBoard
from eboard.ichessone.board import IChessOneBoard


class TestEBoardStartupSpinner(unittest.IsolatedAsyncioTestCase):
    async def _assert_spinner_starts_during_connect(self, board_class):
        board = board_class(asyncio.get_running_loop())
        connect_release = asyncio.Event()
        spinner_started = asyncio.Event()

        async def blocking_connect():
            # Stands in for the agent thread that retries until a board is found.
            await connect_release.wait()

        async def spinner():
            spinner_started.set()

        board._connect = blocking_connect
        board._process_incoming_board_forever = spinner

        startup = asyncio.create_task(board._startup())
        try:
            await asyncio.wait_for(spinner_started.wait(), timeout=1.0)
        finally:
            connect_release.set()
            await asyncio.wait_for(startup, timeout=1.0)

    async def test_certabo_shows_status_while_connecting(self):
        await self._assert_spinner_starts_during_connect(CertaboBoard)

    async def test_ichessone_shows_status_while_connecting(self):
        await self._assert_spinner_starts_during_connect(IChessOneBoard)

    async def test_chessnut_shows_status_while_connecting(self):
        await self._assert_spinner_starts_during_connect(ChessnutBoard)


if __name__ == "__main__":
    unittest.main()
