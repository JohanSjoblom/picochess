"""Host-side fixture covering the production snapshot/event/LED boundary."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_millennium_board import enabled, install, workspace

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR"


class MillenniumBoardTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_poll_entry_point_and_led_epoch(self):
        class ChessLinkBoard:
            def __init__(self, loop):
                self.loop = loop
                self.connected = False
                self.process_task = None

            def _display_text(self, text, *_):
                return text

        namespace = SimpleNamespace(ChessLinkBoard=ChessLinkBoard)
        events = []
        record = SimpleNamespace()
        async def message(e):
            events.append(e)
            record.flag.set()

        def mock(name):
            return lambda **kwargs: (name, kwargs)

        api = SimpleNamespace(
            Message=SimpleNamespace(EBOARD_CONNECTION=mock("connected"),
                                    DGT_FEN=mock("position"),
                                    DGT_NO_EBOARD_ERROR=mock("error")),
            Dgt=SimpleNamespace(DISPLAY_TIME=mock("clock")))
        utils = SimpleNamespace(DisplayMsg=SimpleNamespace(show=message),
                                DispatchDgt=SimpleNamespace(fire=message))
        async def wait_length(length):
            for _ in range(10):
                if len(events) >= length:
                    return
                record.flag.clear()
                await asyncio.wait_for(record.flag.wait(), 2)
            self.fail(f"Only {len(events)} events received")

        record.flag = asyncio.Event()
        with tempfile.TemporaryDirectory() as testdir, patch.dict(sys.modules, {"dgt.api": api, "utilities": utils}):
            base = Path(testdir) / "pico-core"
            source = workspace(base)
            source.mkdir()
            file = source / "board.json"

            def snapshot(revision, mode, fen="", epoch=10):
                tmp = source / "pending.json"
                tmp.write_text(json.dumps(dict(enabled=True, revision=revision, mode=mode,
                                               fen=fen, epoch=epoch, detail="Connecting…")))
                tmp.replace(file)

            self.assertFalse(enabled(base))
            snapshot(1, "connect")
            self.assertTrue(enabled(base))
            install(namespace, base)
            board = namespace.ChessLinkBoard(asyncio.get_running_loop())
            board.run()
            self.addAsyncCleanup(board.stop)
            await wait_length(2)
            self.assertEqual(events[:2], [("connected", {"connected": False}),
                                          ("error", {"text": "Millennium ChessLink: Connecting… /"})])
            snapshot(2, "connected", START)
            await wait_length(5)
            self.assertEqual(events[2:5], [("connected", {"connected": True}),
                                            ("position", {"fen": START, "raw": True}),
                                            ("clock", {"force": True, "wait": True, "devs": {"web"}})])
            snapshot(3, "connected", E4)
            await wait_length(6)
            self.assertEqual(events[5], ("position", {"fen": E4, "raw": True}))
            led = source / "led.json"
            board.light_squares_on_revelation("b8c6")
            one = json.loads(led.read_text())
            self.assertEqual(one["squares"], ["b8", "c6"])
            self.assertEqual(one["epoch"], 10)
            file.unlink()
            await wait_length(7)
            self.assertEqual(events[6], ("connected", {"connected": False}))
            board.clear_light_on_revelation()
            self.assertEqual(json.loads(led.read_text()), one)
            snapshot(4, "connected", E4, epoch=20)
            await wait_length(10)
            self.assertEqual(events[7:10], events[2:3] + [("position", {"fen": E4, "raw": True})] + events[4:5])
            board.clear_light_on_revelation()
            two = json.loads(led.read_text())
            self.assertEqual((two["epoch"], two["squares"]), (20, []))
            self.assertGreater(two["revision"], one["revision"])
            await board.stop()
            self.assertFalse(board.connected)
