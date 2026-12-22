"""Focused snapshot poll/connection test without a Bluetooth device."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_dgt_board import enabled, install, snapshot_path


class TestAdapter(unittest.IsolatedAsyncioTestCase):
    async def test_real_poll_entry_point(self):
        class UpstreamBoard:
            def __init__(self, _port, no_leds, pi, _end, loop, _factor):
                assert no_leds and not pi
                self.incoming_board_task = None
                self.stop_requested = asyncio.Event()
                self.connected = False
                self.loop = loop

        def kind(name):
            return lambda **kwargs: (name, kwargs)

        events = []
        async def take(msg):
            events.append(msg)

        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp) / "pico-core"
            path = snapshot_path(core)
            path.parent.mkdir()
            self.assertFalse(enabled(core))
            fen = "8/8/8/8/8/8/8/K6k"
            def save(revision, mode, enabled=True, detail="", fen=fen):
                path.write_text(json.dumps(dict(revision=revision, mode=mode, enabled=enabled,
                                                detail=detail, fen=fen)), encoding="utf-8")
            save(1, "search", detail="Searching")
            self.assertTrue(enabled(core))
            message = SimpleNamespace(EBOARD_CONNECTION=kind("link"), DGT_FEN=kind("fen"),
                                      DGT_NO_EBOARD_ERROR=kind("display"))
            dgt = SimpleNamespace(DISPLAY_TEXT=kind("text"), DISPLAY_TIME=kind("clock"))
            pico = SimpleNamespace(DgtBoard=UpstreamBoard)
            with patch.dict(sys.modules, {"dgt.api":SimpleNamespace(Message=message, Dgt=dgt),
                     "utilities":SimpleNamespace(DisplayMsg=SimpleNamespace(show=take), DispatchDgt=SimpleNamespace(fire=take))}):
                install(pico, core)
                board = pico.DgtBoard(None, False, False, False, asyncio.get_running_loop())
                self.assertIsInstance(board, UpstreamBoard)
                board.run()
                try:
                    await asyncio.sleep(.10)
                    self.assertFalse(board.is_connected())
                    save(2, "connected")
                    await asyncio.sleep(.10)
                    self.assertTrue(board.is_connected())
                    self.assertEqual(events[-3][0], "link")
                    self.assertEqual(events[-2][0], "clock")
                    save(3, "connected")
                    await asyncio.sleep(.10)
                    self.assertEqual([x for x in events if x[0]=="fen"], [("fen", {"fen":fen, "raw":True})])
                    save(4, "connected", fen="invalid")
                    await asyncio.sleep(.10)
                    self.assertFalse(board.is_connected())
                    save(5, "connected")
                    await asyncio.sleep(.10)
                    self.assertEqual(len([x for x in events if x[0]=="fen"]),2)
                    save(6, "connected", enabled=False)
                    await asyncio.sleep(.10)
                    self.assertFalse(board.is_connected())
                    self.assertFalse(board.write_command([1]))
                finally:
                    await board.stop()
                self.assertIsNone(board.incoming_board_task)
                self.assertFalse(board.is_connected())


if __name__ == "__main__":
    unittest.main()

