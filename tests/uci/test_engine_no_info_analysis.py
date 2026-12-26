"""Regression: an immediate book answer must not cause repeated infinite searches."""

import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

import chess
import chess.engine
from uci.engine import ContinuousAnalysis, EngineLease, UciEngine, UciShell


# Real UCI process fixture: White's analysis returns a book move immediately
# with optional info, Black's waits for stop, exercising genuine lease preemption.
BOOK_ENGINE = """import sys
countfile = sys.argv[1]
black = active = False
searches = 0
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
            searches += 1
            if searches < len(sys.argv) - 1 and sys.argv[searches + 1]:
                emit(sys.argv[searches + 1])
            emit("bestmove e2e4" if searches == 1 else "bestmove d2d4")
    elif command == "stop" and active:
        emit("bestmove e7e5")
        active = False
"""


class TestAnalysisCompletion(unittest.IsolatedAsyncioTestCase):
    async def start_engine(self, *responses, depth=40):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.count = Path(directory.name) / "count"
        fake = Path(directory.name) / "book_engine.py"
        fake.write_text(BOOK_ENGINE)
        transport, protocol = await chess.engine.popen_uci([sys.executable, "-u", str(fake), str(self.count), *responses])
        self.addCleanup(transport.close)
        self.addAsyncCleanup(protocol.quit)
        loop = asyncio.get_running_loop()
        self.lease = EngineLease()
        self.worker = ContinuousAnalysis(protocol, 0.01, loop, "test", self.lease)
        self.addAsyncCleanup(self.worker.stop_async)
        self.engine = UciEngine("test", UciShell(), "", loop)
        self.engine.analyser = self.worker
        self.engine._analysis_allowed = True
        self.game = chess.Board()
        self.worker.start(self.game, chess.engine.Limit(depth=depth) if depth else None)

    def searches(self):
        return len(self.count.read_text().splitlines()) if self.count.exists() else 0

    async def wait_count(self, expected, settled=True):
        async with asyncio.timeout(3):
            while self.searches() < expected or (settled and self.lease.owner() is not None):
                await asyncio.sleep(0.01)
        if settled:
            await asyncio.sleep(0.12)
            self.assertIsNone(self.lease.owner())
        self.assertEqual(self.searches(), expected)

    async def test_silent_book_handover_and_restart(self):
        await self.start_engine(depth=None)
        await self.wait_count(2)
        for _ in range(3):
            result = await self.engine.get_analysis(self.game)
            self.assertEqual(result["info"], [{"pv": [chess.Move.from_uci("e2e4")], "depth": 0}])
        self.assertIsNone((await self.worker.get_analysis())["info"])
        self.assertFalse(self.worker.is_limit_reached())

        self.game.push_uci("f2f3")
        await self.worker.update_game(self.game)
        await self.wait_count(3, settled=False)
        self.assertFalse((await self.engine.get_analysis(self.game))["info"])
        for count in (4, 5):
            await asyncio.wait_for(self.lease.acquire("play", preempt=True), 2)
            self.lease.release("play")
            await self.wait_count(count, settled=False)

        self.assertTrue(await self.worker.stop_async())
        self.game = chess.Board()
        for count in (7, 9):
            self.worker.start(self.game)
            await self.wait_count(count)
            self.assertTrue(await self.worker.stop_async())

    async def test_text_only_and_new_game_at_same_fen(self):
        await self.start_engine("info string book", "info string book")
        await self.wait_count(2)
        info = (await self.engine.get_analysis(self.game))["info"][0]
        self.assertEqual(info["depth"], 0)
        self.assertNotIn("score", info)
        self.engine.game_id += 1
        self.worker.set_game_id(self.engine.game_id)
        self.assertFalse((await self.engine.get_analysis(self.game))["info"])
        await self.worker.update_game(self.game)
        await self.wait_count(4)

    async def test_silent_retry_keeps_first_pv(self):
        await self.start_engine("info depth 8 score cp 35 pv e2e4 e7e5")
        await self.wait_count(2)
        info = (await self.engine.get_analysis(self.game))["info"][0]
        self.assertEqual(info["depth"], 8)
        self.assertEqual(len(info["pv"]), 2)
        self.assertEqual(info["score"].white().score(), 35)

    async def test_silent_retry_keeps_score_with_its_own_bestmove(self):
        await self.start_engine("info depth 8 score cp 35")
        await self.wait_count(2)
        info = (await self.engine.get_analysis(self.game))["info"][0]
        self.assertEqual(info["pv"], [chess.Move.from_uci("e2e4")])
        self.assertEqual(info["score"].white().score(), 35)
        self.assertEqual(info["depth"], 8)

    async def test_retry_with_new_score_uses_its_own_bestmove(self):
        await self.start_engine("info depth 8 score cp 35", "info depth 9 score cp 45")
        await self.wait_count(2)
        info = (await self.engine.get_analysis(self.game))["info"][0]
        self.assertEqual(info["pv"], [chess.Move.from_uci("d2d4")])
        self.assertEqual(info["score"].white().score(), 45)

    async def test_retry_supplies_pv_without_depth(self):
        await self.start_engine("", "info pv e2e4 e7e5 g1f3")
        await self.wait_count(2)
        self.assertEqual((await self.engine.get_analysis(self.game))["info"][0]["depth"], 3)
        self.assertNotIn("depth", (await self.worker.get_analysis())["info"][0])

    async def test_depth_limit_needs_no_retry(self):
        await self.start_engine("info depth 12 pv e2e4", depth=12)
        await self.wait_count(1)
        self.assertTrue(self.worker.is_limit_reached())


class TestAnalysisSnapshot(unittest.TestCase):
    def test_multipv_uses_first_line_only_for_missing_depths(self):
        move = chess.Move.from_uci("d2d4")
        for reported in (None, 0, 15):
            first = {"pv": [move]}
            if reported is not None:
                first["depth"] = reported
            lines = [first, {"pv": [move, chess.Move.from_uci("d7d5")]}, {"depth": 7}]
            result = {"info": lines, "bestmove": chess.Move.from_uci("e2e4")}
            UciEngine._normalise_analysis(result, chess.Board())
            reference = 1 if reported is None else reported
            self.assertEqual([line["depth"] for line in lines], [reference, reference, 7])
            self.assertEqual(first["pv"], [move])

    def test_no_move_for_empty_null_or_illegal_results(self):
        for move in (None, chess.Move.null(), chess.Move.from_uci("e2e5")):
            result = {"info": None, "bestmove": move}
            UciEngine._normalise_analysis(result, chess.Board())
            self.assertEqual(result["info"], [])
