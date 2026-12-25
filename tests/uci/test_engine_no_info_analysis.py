"""Regression: an immediate book answer must not cause repeated infinite searches."""

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

import chess
import chess.engine
from uci.engine import ContinuousAnalysis, EngineLease


# Real UCI process fixture: White's analysis returns a book move immediately
# without info, Black's waits for stop, exercising genuine lease preemption.
BOOK_ENGINE = """import sys
countfile = sys.argv[1]
black = active = False
def emit(line):
    print(line, flush=True)
for command in sys.stdin:
    command = command.strip()
    if command == "uci":
        emit("id name instant book fixture")
        emit("uciok")
    elif command == "isready":
        emit("readyok")
    elif command == "quit":
        break
    elif command.startswith("position"):
        black = command.startswith("position startpos moves") and len(command.split()[3:]) % 2 == 1
    elif command.startswith("go"):
        with open(countfile, "a") as out:
            out.write(command + "\\n")
        if black:
            active = True
        else:
            emit("bestmove e2e4")
    elif command == "stop" and active:
        emit("bestmove e7e5")
        active = False
"""


class TestNaturalEmptyAnalysis(unittest.IsolatedAsyncioTestCase):
    async def test_no_info_completion_waits_for_change_or_restart(self):
        with tempfile.TemporaryDirectory() as td:
            count = Path(td) / "count"
            fake = Path(td) / "book_engine.py"
            fake.write_text(BOOK_ENGINE)
            _, engine = await chess.engine.popen_uci([sys.executable, "-u", str(fake), str(count)])
            lease = EngineLease()
            analyser = ContinuousAnalysis(engine, 0.01, asyncio.get_running_loop(), "test", lease)

            def searches():
                return len(count.read_text().splitlines()) if count.exists() else 0

            async def wait_count(expected):
                async def wait():
                    while searches() < expected:
                        await asyncio.sleep(0.01)
                await asyncio.wait_for(wait(), 3)
                self.assertEqual(searches(), expected)

            try:
                game = chess.Board()
                analyser.start(game)
                await wait_count(1)
                await asyncio.sleep(0.35)
                self.assertEqual(searches(), 1)
                self.assertIsNone(lease.owner())

                game.push_uci("f2f3")
                await analyser.update_game(game)
                await wait_count(2)
                await asyncio.wait_for(lease.acquire("play", preempt=True), 2)
                self.assertEqual(searches(), 2)
                lease.release("play")
                await wait_count(3)

                self.assertTrue(await analyser.stop_async())
                self.assertIsNone(lease.owner())
                game = chess.Board()
                analyser.start(game)
                await wait_count(4)
                await asyncio.sleep(0.2)
                self.assertEqual(searches(), 4)
                self.assertTrue(await analyser.stop_async())
                analyser.start(game)
                await wait_count(5)
                await asyncio.sleep(0.2)
                self.assertEqual(searches(), 5)
            finally:
                await analyser.stop_async()
                await engine.quit()
