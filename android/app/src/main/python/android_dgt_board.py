"""Adapt Android's DGT SPP snapshots to the upstream PicoChess DGT board API."""
import asyncio
import logging
from pathlib import Path

from android_chessnut_board import read_snapshot, valid_placement

from android_board_status import BatteryNotice, ClockNotice

log = logging.getLogger(__name__)


def snapshot_path(base):
    return Path(base).parent / "dgt-bridge" / "board.json"


def enabled(base):
    return read_snapshot(snapshot_path(base)).get("enabled") is True


def install(picochess, base):
    from dgt.api import Message, Dgt
    from utilities import DisplayMsg, DispatchDgt

    prior = picochess.DgtBoard
    source = snapshot_path(base)

    class AndroidDgtBoard(prior):
        def __init__(self, device, disable_revelation_leds, is_pi, disable_end, loop, field_factor=0):
            super().__init__(device, True, False, disable_end, loop, field_factor)
            self.enable_ser_clock = False
            self._revision = None
            self._last_fen = None
            self._battery = BatteryNotice()
            self._notice = ClockNotice('DGT Bluetooth', 'DGT')

        def is_connected(self):
            return self.connected

        def run(self):
            if self.incoming_board_task is None or self.incoming_board_task.done():
                self.stop_requested.clear()
                self.incoming_board_task = self.loop.create_task(self._poll())

        async def stop(self):
            self.stop_requested.set()
            task = self.incoming_board_task
            self.incoming_board_task = None
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.connected = False
            self._revision = self._last_fen = None

        def write_command(self, message, clock_retry=False):
            # A regular DGT BT board has no LEDs or serial clock through this bridge.
            return False

        async def _poll(self):
            await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=False))
            while not self.stop_requested.is_set():
                status = read_snapshot(source)
                revision = status.get("revision")
                if type(revision) is int and revision != self._revision:
                    self._revision = revision
                    await self._receive(status)
                elif not status and self.connected:
                    self._revision = None
                    await self._receive({})
                else:
                    await self._notice.publish(status, self.connected, self._clock_notice)
                await asyncio.sleep(.075)

        async def _clock_notice(self, detail):
            text = Dgt.DISPLAY_TEXT(web_text=detail, large_text="DGT BT", medium_text="DGT BT",
                small_text="DGT", wait=True, maxtime=0.1, beep=False, devs={"web"})
            await DisplayMsg.show(Message.DGT_NO_EBOARD_ERROR(text=text))

        async def _receive(self, data):
            mode, fen = data.get("mode"), data.get("fen")
            active = data.get("enabled") is True
            live = active and mode == "connected" and valid_placement(fen)
            if live != self.connected:
                self.connected = live
                self._last_fen = None
                await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=live))
                if live:
                    log.info("Android DGT board connected")
                    # The stock WebDisplay interprets DGT_NO_EBOARD_ERROR as
                    # disconnected, even if it wraps a clock refresh.
                    await DispatchDgt.fire(Dgt.DISPLAY_TIME(
                        force=True, wait=True, devs={"web"}))
                else:
                    log.info("Android DGT board disconnected")
            if live and fen != self._last_fen:
                self._last_fen = fen
                await DisplayMsg.show(Message.DGT_FEN(fen=fen, raw=True))
            async def report_battery(percent):
                await DisplayMsg.show(Message.BATTERY(percent=percent))
            await self._battery.publish(data, self.connected, report_battery)
            await self._notice.publish(data, self.connected, self._clock_notice)

    picochess.DgtBoard = AndroidDgtBoard

