import asyncio
import json
import threading
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from dgt.api import Dgt
from dgt.pi_clock_service import CLOCK_STOPPED, DgtPiComClient, handle_request
from dgt.util import ClockIcons, ClockSide


class TestDgtPiOffload(unittest.IsolatedAsyncioTestCase):
    """The ctypes I2C calls must not block the shared event loop."""

    async def asyncSetUp(self):
        from dgt.pi import DgtPi

        self.com = MagicMock()
        self.com.init.return_value = 0
        self.com.configure.return_value = 0
        show = patch("dgt.pi.DisplayMsg.show", new_callable=AsyncMock)
        show.start()
        self.addCleanup(show.stop)
        with patch("dgt.pi.open_dgtpicom", return_value=self.com):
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
        self.com.set_text.side_effect = self._blocking_call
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
        self.com.set_and_run.side_effect = self._blocking_call
        self.pi.l_time = self.pi.r_time = 60
        self.assertTrue(await self._assert_loop_runs_during(self.pi.start_clock(ClockSide.LEFT, {"i2c"})))

    async def test_stop_clock_runs_off_the_loop(self):
        self.com.run.side_effect = self._blocking_call
        self.pi.l_time = self.pi.r_time = 60
        self.assertTrue(await self._assert_loop_runs_during(self.pi.stop_clock({"i2c"})))

    async def test_clock_poll_runs_off_the_loop(self):
        polled = asyncio.Event()
        self.com.get_button_message.side_effect = lambda: (self._blocking_call(), 0, 0)

        def get_time():
            self.pi.loop.call_soon_threadsafe(polled.set)
            return [0] * 6

        self.com.get_time.side_effect = get_time
        task = asyncio.create_task(self.pi.process_incoming_clock_forever())
        await asyncio.sleep(0)
        self.released.set()
        await asyncio.wait_for(polled.wait(), 2)
        task.cancel()
        await task
        self.assertEqual(0, self.results[0])


class ServiceFakeCom:
    """Stands in for dgtpicom.so behind the clock service; records every call."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            return 0

        return call

    def get_button_message(self):
        self.calls.append("get_button_message")
        return 0, 0, 0

    def get_time(self):
        self.calls.append("get_time")
        return [0, 5, 0, 0, 4, 59]


class InProcessClient(DgtPiComClient):
    """DgtPiComClient whose requests go through the service's handle_request without a socket."""

    def __init__(self, com):
        super().__init__("unused")
        self.com = com

    def _call(self, op, *args):
        return json.loads(json.dumps(handle_request(self.com, json.dumps({"op": op, "args": list(args)}).encode())))


class TestDgtPiClockPaths(unittest.IsolatedAsyncioTestCase):
    async def make_pi(self, com):
        from dgt.pi import DgtPi

        show = patch("dgt.pi.DisplayMsg.show", new_callable=AsyncMock)
        show.start()
        self.addCleanup(show.stop)
        self.addCleanup(CLOCK_STOPPED.clear)
        with patch("dgt.pi.open_dgtpicom", return_value=com):
            pi = DgtPi(Mock(), asyncio.get_running_loop())
        await pi._startup_complete.wait()
        return pi

    async def test_a_poll_without_a_time_keeps_the_last_one(self):
        com = MagicMock(init=Mock(return_value=0), configure=Mock(return_value=0))
        pi = await self.make_pi(com)
        com.get_button_message.return_value = (-1, 0, 0)
        com.get_time.return_value = None  # the service did not answer
        self.assertEqual((-1, 0, [0, 5, 0, 0, 4, 59]), pi._read_clock_blocking([0, 5, 0, 0, 4, 59]))

    async def test_the_on_off_button_switches_the_clock_on_again(self):
        com = MagicMock(init=Mock(return_value=0), configure=Mock(return_value=0))
        pi = await self.make_pi(com)
        com.configure.reset_mock()
        com.get_button_message.return_value = (1, 0x20, 0)
        com.get_time.return_value = [0] * 6
        pi._read_clock_blocking([0] * 6)
        com.configure.assert_called_once_with()

    async def test_every_clock_call_passes_the_service_argument_checks(self):
        pi = await self.make_pi(InProcessClient(ServiceFakeCom()))
        pi.l_time = pi.r_time = 300
        text = Dgt.DISPLAY_TEXT(
            web_text="e4", large_text="  e4 long text", medium_text="e4", small_text="e4", beep=True,
            maxtime=0, devs={"i2c"}, wait=False, ld=ClockIcons.DOT, rd=ClockIcons.NONE,
        )
        self.assertTrue(pi.display_text_on_clock(text))
        self.assertTrue(await pi.start_clock(ClockSide.LEFT, {"i2c"}))
        self.assertTrue(await pi.stop_clock({"i2c"}))
        self.assertTrue(pi.display_time_on_clock(Dgt.DISPLAY_TIME(wait=False, force=True, devs={"i2c"})))

    async def test_no_clock_call_follows_the_shutdown_sequence(self):
        import utilities

        com = ServiceFakeCom()
        pi = await self.make_pi(com)
        polled = asyncio.Event()
        get_time = com.get_time

        def get_time_and_signal():
            pi.loop.call_soon_threadsafe(polled.set)
            return get_time()

        com.get_time = get_time_and_signal
        poll = asyncio.create_task(pi.process_incoming_clock_forever())
        await asyncio.wait_for(polled.wait(), 2)
        with patch.object(utilities, "open_dgtpicom", return_value=com), patch.object(utilities.time, "sleep"):
            await asyncio.to_thread(utilities.shutdown_dgtpi)
        await asyncio.wait_for(poll, 2)  # the poller ends by itself
        stopped_at = com.calls.index("stop")
        text = Dgt.DISPLAY_TEXT(
            web_text="x", large_text="x", medium_text="x", small_text="x", beep=False,
            maxtime=0, devs={"i2c"}, wait=False, ld=ClockIcons.NONE, rd=ClockIcons.NONE,
        )
        self.assertTrue(pi.display_text_on_clock(text))
        self.assertEqual(["stop"], com.calls[stopped_at:])

    async def test_a_startup_retry_does_not_wake_the_clock_after_shutdown(self):
        import utilities
        from dgt.pi import DgtPi

        com = ServiceFakeCom()
        loop = asyncio.get_running_loop()
        first_init = asyncio.Event()

        def init():
            com.calls.append("init")
            if not first_init.is_set():
                loop.call_soon_threadsafe(first_init.set)
                return -1  # jack not ready: startup retries after 0.5 s
            return 0

        com.init = init
        show = patch("dgt.pi.DisplayMsg.show", new_callable=AsyncMock)
        shown = show.start()
        self.addCleanup(show.stop)
        self.addCleanup(CLOCK_STOPPED.clear)
        with patch("dgt.pi.open_dgtpicom", return_value=com):
            pi = DgtPi(Mock(), loop)
        await asyncio.wait_for(first_init.wait(), 2)
        with patch.object(utilities, "open_dgtpicom", return_value=com), patch.object(utilities.time, "sleep"):
            await asyncio.to_thread(utilities.shutdown_dgtpi)
        await asyncio.wait_for(pi._startup_complete.wait(), 2)
        self.assertEqual(["stop"], com.calls[com.calls.index("stop"):])
        from dgt.api import Message

        self.assertFalse(any(isinstance(c.args[0], Message.DGT_CLOCK_VERSION) for c in shown.call_args_list))

    async def test_a_failing_clock_is_reported_once_and_polled_less_often(self):
        com = MagicMock(init=Mock(return_value=0), configure=Mock(return_value=0))
        pi = await self.make_pi(com)
        polls = []
        third = asyncio.Event()

        def failing_poll():
            polls.append(1)
            if len(polls) == 3:
                pi.loop.call_soon_threadsafe(third.set)
            return -1, 0, 0

        com.get_button_message.side_effect = failing_poll
        com.get_time.return_value = None
        with self.assertLogs("dgt.pi", "WARNING") as logs:
            poll = asyncio.create_task(pi.process_incoming_clock_forever())
            started = asyncio.get_running_loop().time()
            await asyncio.wait_for(third.wait(), 3)
            poll.cancel()
            await poll
        self.assertGreaterEqual(asyncio.get_running_loop().time() - started, 0.9)
        self.assertEqual(1, sum("GetButtonMessage returned error" in line for line in logs.output))
