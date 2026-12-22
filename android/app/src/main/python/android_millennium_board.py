"""Bridge Android's private ChessLink BLE mailbox onto Johan's board API."""
import asyncio
import json
from pathlib import Path
import tempfile
import time

from android_board_status import ClockNotice
from android_chessnut_board import read_snapshot, valid_placement, SQUARE


def workspace(base):
    return Path(base).parent / "millennium-bridge"


def enabled(base):
    return read_snapshot(workspace(base) / "board.json").get("enabled") is True


def install(picochess, base):
    from dgt.api import Message, Dgt
    from utilities import DispatchDgt, DisplayMsg

    root = workspace(base)
    prior = picochess.ChessLinkBoard

    class AndroidChessLinkBoard(prior):
        def __init__(self, loop):
            super().__init__(loop)
            self._revision = self._last_fen = None
            self._notice = ClockNotice('Millennium ChessLink', 'Millennium')
            self._epoch = None

        def run(self):
            if self.process_task is None or self.process_task.done():
                self.process_task = self.loop.create_task(self._poll())

        async def _poll(self):
            await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=False))
            while True:
                data = read_snapshot(root / "board.json")
                rev = data.get("revision")
                if type(rev) is int and rev != self._revision:
                    self._revision = rev
                    await self._receive(data)
                elif not data and self.connected:
                    self._revision = None
                    await self._receive({})
                else:
                    await self._notice.publish(data, self.connected, self._clock_notice)
                await asyncio.sleep(.075)

        async def _receive(self, data):
            fen = data.get("fen")
            active = data.get("enabled") is True
            live = active and data.get("mode") == "connected" and valid_placement(fen)
            just_connected = live and not self.connected
            self._epoch = data.get("epoch") if live else None
            if live != self.connected:
                self.connected = live
                self._last_fen = None
                await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=live))
            if live and fen != self._last_fen:
                self._last_fen = fen
                await DisplayMsg.show(Message.DGT_FEN(fen=fen, raw=True))
            if just_connected:
                await DispatchDgt.fire(Dgt.DISPLAY_TIME(force=True, wait=True, devs={"web"}))
            await self._notice.publish(data, self.connected, self._clock_notice)

        async def _clock_notice(self, detail):
            text = self._display_text(detail, "Millennium", "ChessLink", "MILL")
            await DisplayMsg.show(Message.DGT_NO_EBOARD_ERROR(text=text))

        def _lamp(self, squares):
            if not self.connected or type(self._epoch) is not int:
                return
            if not all(SQUARE.fullmatch(s) for s in squares):
                return
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".led-", delete=False) as out:
                    tmp = Path(out.name)
                    json.dump({"epoch": self._epoch, "revision": time.monotonic_ns(), "squares": squares}, out)
                tmp.replace(root / "led.json")
            except OSError:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

        def light_squares_on_revelation(self, uci_move):
            if isinstance(uci_move, str) and len(uci_move) in (4, 5):
                self._lamp([uci_move[:2], uci_move[2:4]])

        def light_square_on_revelation(self, square):
            if isinstance(square, str):
                self._lamp([square])

        def clear_light_on_revelation(self):
            self._lamp([])

        async def stop(self):
            task, self.process_task = self.process_task, None
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.connected = False
            self._revision = self._last_fen = self._epoch = None

    picochess.ChessLinkBoard = AndroidChessLinkBoard
