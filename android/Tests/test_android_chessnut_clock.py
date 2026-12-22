"""A Chessnut Bluetooth status must expire after a valid snapshot, even at reconnect."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_chessnut_board import install


class TestChessnutClock(unittest.IsolatedAsyncioTestCase):
    async def test_clock_refresh_is_not_sent_as_board_error(self):
        class UpstreamBoard:
            def __init__(self, _loop):
                self.connected = False

            def _display_text(self, text, *_):
                return text

        def kind(name):
            return lambda **kwargs: (name, kwargs)

        events = []

        async def message(item):
            events.append(("message", *item))

        async def clock(item):
            events.append(("direct", *item))

        pico = SimpleNamespace(ChessnutBoard=UpstreamBoard)
        api = SimpleNamespace(Message=SimpleNamespace(
            EBOARD_CONNECTION=kind("connection"), DGT_FEN=kind("position"),
            DGT_NO_EBOARD_ERROR=kind("no-board")),
            Dgt=SimpleNamespace(DISPLAY_TIME=kind("time")))
        utilities = SimpleNamespace(DisplayMsg=SimpleNamespace(show=message),
                                    DispatchDgt=SimpleNamespace(fire=clock))
        with patch.dict(sys.modules, {"dgt.api": api, "utilities": utilities}):
            install(pico, Path("/unused/pico-core"))
            board = pico.ChessnutBoard(asyncio.get_running_loop())
            pending = dict(enabled=True, mode="connect", detail="Chessnut Go: Reading board position")
            valid = dict(enabled=True, mode="connected", fen="8/8/8/8/8/8/8/K6k")
            expected = [
                ("message", "connection", {"connected": True}),
                ("message", "position", {"fen": valid["fen"], "raw": True}),
                ("direct", "time", {"force": True, "wait": True, "devs": {"web"}}),
            ]
            for cycle in range(2):
                await board._receive(pending)
                # The default English clock label is normalized instead of passing through debug detail.
                self.assertEqual(events[-1], ("message", "no-board", {"text": "Connecting to Chessnut /"}))
                events.clear()
                await board._receive({**valid, "fen": "incomplete"})
                self.assertEqual(events, [])
                await board._receive(valid)
                self.assertEqual(events, expected)
                await board._receive(valid)
                self.assertEqual(events, expected)
                events.clear()

    async def test_named_remembered_board_uses_localized_retry_notice(self):
        from unittest.mock import AsyncMock
        from android_board_status import ClockNotice
        from android_chessnut_notices import localize_chessnut_notice

        row = dict(enabled=True, mode="connect", notice="retrying",
                   device="Chessnut GO", detail="Zeitlimit bei Bluetooth-Verbindung")
        display = AsyncMock()
        notice = ClockNotice("Chessnut Go", "Chessnut",
                             lambda data: localize_chessnut_notice(data, "en"))
        with patch("android_board_status.monotonic", side_effect=[10.0, 10.51]):
            await notice.publish(row, False, display)
            await notice.publish(row, False, display)
        self.assertEqual([x.args[0] for x in display.await_args_list],
                         ["Chessnut GO: retrying connection /", "Chessnut GO: retrying connection -"])
        translated = localize_chessnut_notice(row, "de")
        self.assertEqual(translated["detail"], "Chessnut GO: neue Verbindung")
        self.assertTrue(translated["clock_animated"])
        await notice.publish(dict(enabled=False, mode="touch"), False, display)
        self.assertEqual(display.await_count, 2)

    async def test_clock_notice_repeats_until_connected(self):
        from unittest.mock import AsyncMock
        from android_board_status import ClockNotice

        notice = ClockNotice("Chessnut Go", "Chessnut")
        display = AsyncMock()
        waiting = dict(enabled=True, mode="search", detail="Searching for Chessnut Go …")
        with patch("android_board_status.monotonic", side_effect=[10.0, 10.2, 10.6, 11.2]):
            await notice.publish(waiting, False, display)
            await notice.publish(waiting, False, display)
            self.assertEqual(display.await_count, 1)
            await notice.publish(waiting, False, display)
            self.assertEqual(display.await_count, 2)
            self.assertEqual([c.args[0][-1] for c in display.await_args_list], ["/", "-"])
            await notice.publish(dict(enabled=True, detail="Not connected"), False, display)
            display.assert_awaited_with("Chessnut Go: Not connected")
            await notice.publish(waiting, True, display)
            await notice.publish(dict(enabled=False, detail="old"), False, display)
            self.assertEqual(display.await_count, 3)
