import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from dgt.api import Dgt
from dgt.util import ClockIcons, ClockSide


class TestDgtPiOffload(unittest.IsolatedAsyncioTestCase):
    """The ctypes I2C calls must not block the shared event loop."""

    async def asyncSetUp(self):
        from dgt.pi import DgtPi

        self.lib = MagicMock()
        self.lib.dgtpicom_init.return_value = 0
        self.lib.dgtpicom_configure.return_value = 0
        show = patch("dgt.pi.DisplayMsg.show", new_callable=AsyncMock)
        show.start()
        self.addCleanup(show.stop)
        with patch("dgt.pi.cdll") as cdll:
            cdll.LoadLibrary.return_value = self.lib
            self.pi = DgtPi(Mock(), asyncio.get_running_loop())
        await self.pi._startup_complete.wait()
        self.released = threading.Event()
        self.results = []

    def _blocking_call(self, *args):
        # Returns an error unless the event loop could run while the call waited.
        self.results.append(0 if self.released.wait(1) else -1)
        return self.results[-1]

    async def _assert_loop_runs_during(self, coro):
        task = asyncio.create_task(coro)
        await asyncio.sleep(0)
        self.released.set()
        return await task

    async def test_display_text_runs_off_the_loop(self):
        self.lib.dgtpicom_set_text.side_effect = self._blocking_call
        message = Dgt.DISPLAY_TEXT(
            web_text="hello",
            large_text="hello",
            medium_text="hello",
            small_text="hello",
            beep=False,
            maxtime=0,
            devs={"i2c"},
            wait=False,
            ld=ClockIcons.NONE,
            rd=ClockIcons.NONE,
        )
        self.assertTrue(await self._assert_loop_runs_during(self.pi._process_message(message)))

    async def test_start_clock_runs_off_the_loop(self):
        self.lib.dgtpicom_set_and_run.side_effect = self._blocking_call
        self.pi.l_time = self.pi.r_time = 60
        self.assertTrue(await self._assert_loop_runs_during(self.pi.start_clock(ClockSide.LEFT, {"i2c"})))

    async def test_stop_clock_runs_off_the_loop(self):
        self.lib.dgtpicom_run.side_effect = self._blocking_call
        self.pi.l_time = self.pi.r_time = 60
        self.assertTrue(await self._assert_loop_runs_during(self.pi.stop_clock({"i2c"})))

    async def test_clock_poll_runs_off_the_loop(self):
        polled = asyncio.Event()
        self.lib.dgtpicom_get_button_message.side_effect = self._blocking_call

        def get_time(_clktime):
            self.pi.loop.call_soon_threadsafe(polled.set)

        self.lib.dgtpicom_get_time.side_effect = get_time
        task = asyncio.create_task(self.pi.process_incoming_clock_forever())
        await asyncio.sleep(0)
        self.released.set()
        await asyncio.wait_for(polled.wait(), 2)
        task.cancel()
        await task
        self.assertEqual(0, self.results[0])
