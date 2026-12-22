import asyncio
from pathlib import Path
import sys
import unittest
from chess.engine import Limit, SimpleEngine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_depth_limit import PROFILE_KEY, bounded_game_limit, install_depth_limit


class PlayingFixture:
    async def play_move(self, game, limit, ponder, result_queue, root_moves=None):
        return limit, ponder


class Fixture:
    def __init__(self):
        self.filename = "berserk"
        self.playing = PlayingFixture()
    def get_file(self):
        return self.filename
    async def startup(self, options, rating=None):
        self.received = options
        return options.get("fail") != "true"
    async def go(self, game, limit, ponder, result_queue, root_moves=None):
        return await self.playing.play_move(game, limit, ponder, result_queue, root_moves)
    async def analysis(self, limit):
        return limit


class DepthTests(unittest.IsolatedAsyncioTestCase):
    async def test_cap_preserves_time_and_leaves_analysis(self):
        install_depth_limit(Fixture, PlayingFixture)
        install_depth_limit(Fixture, PlayingFixture)
        f = Fixture()
        limit = Limit(white_clock=35, black_clock=36, white_inc=2, black_inc=2, time=4, remaining_moves=17)
        await f.startup({PROFILE_KEY: "3", "Hash": "16"})
        self.assertEqual(f.received, {"Hash": "16"})
        actual, ponder = await f.go(None, limit, True, None)
        self.assertEqual(actual, Limit(white_clock=35, black_clock=36, white_inc=2, black_inc=2, time=4, remaining_moves=17, depth=3))
        self.assertFalse(ponder)
        self.assertIs(await f.analysis(limit), limit)
        self.assertIsNone(limit.depth)
        self.assertEqual(bounded_game_limit(Limit(depth=2), 3).depth, 2)
        await f.startup({"Hash": "16"})
        self.assertEqual((await f.go(None, limit, False, None))[0].depth, 3)
        await f.startup({PROFILE_KEY: "7"})
        self.assertEqual((await f.go(None, limit, False, None))[0].depth, 7)
        await f.startup({PROFILE_KEY: "0", "fail": "true"})
        self.assertEqual((await f.go(None, limit, False, None))[0].depth, 7)
        await f.startup({PROFILE_KEY: "0"})
        self.assertEqual(await f.go(None, limit, True, None), (limit, True))
        await f.startup({PROFILE_KEY: "7"})
        f.filename = "stockfish"
        self.assertEqual(await f.go(None, limit, True, None), (limit, True))
        with self.assertRaises(ValueError):
            await f.startup({PROFILE_KEY: "42"})
