"""The real upstream dispatcher must distinguish group expiry from real clock commands."""
import asyncio
from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
import android_clock_groups as groups


class ClockGroupsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from dgt.api import Dgt
        from dgt.display import DgtDisplay
        from dgt.util import ClockSide
        from dispatcher import Dispatcher
        from mainloop import MainLoop
        from utilities import DispatchDgt, DisplayDgt, DisplayMsg

        self.Dgt, self.ClockSide = Dgt, ClockSide
        self.visible = []
        self.async_stack = ExitStack()
        self.addCleanup(self.async_stack.close)
        for cls, attr in (
            (DgtDisplay, "_process_message"), (MainLoop, "call_pico_coach"),
            (Dispatcher, "_process_message"), (Dispatcher, "_stopped_maxtimer"),
            (DispatchDgt, "fire"), (DisplayMsg, "show"),
        ):
            self.async_stack.enter_context(patch.object(cls, attr, vars(cls)[attr]))
        self.async_stack.enter_context(patch.object(groups, "_installed", False))

        async def show(message):
            self.visible.append(getattr(message, "web_text", None) or repr(message))

        self.async_stack.enter_context(patch.object(DisplayDgt, "show", staticmethod(show)))
        groups.install()
        menu=Mock()
        menu.inside_updt_menu.return_value=False
        self.queue=Dispatcher(menu, asyncio.get_running_loop())
        self.queue.register("web")
        self.queue.clock_connected["web"]=True

    async def asyncTearDown(self):
        self.queue.stop_maxtimer("web")
        expiry=getattr(self.queue, "_android_clock_owner_expiry", None)
        if expiry:
            expiry.cancel()

    def text(self, value, group=None):
        msg=self.Dgt.DISPLAY_TEXT(web_text=value,large_text=value,medium_text=value,
                                  small_text=value,wait=False,maxtime=1,beep=False,devs={"web"})
        if group is not None:
            msg._android_clock_group=group
        return msg

    def boundary(self, group):
        msg=self.Dgt.DISPLAY_TIME(force=False,wait=True,devs={"web"})
        msg._android_clock_group_end=group
        return msg

    async def send(self, message):
        await self.queue.process_dispatch_message(message)

    async def expire_now(self):
        self.queue.stop_maxtimer("web")
        await self.queue._stopped_maxtimer("web")

    async def test_group_only_restores_after_end_and_single_still_expires(self):
        group=groups._Group()
        await self.send(self.text("first", group))
        await self.expire_now()
        self.assertEqual(self.visible,["first"])
        await self.send(self.text("last", group))
        await self.send(self.boundary(group))  # waits for final message interval
        self.assertEqual(self.visible,["first","last"])
        await self.expire_now()
        self.assertEqual(self.visible,["first","last","DGT_DISPLAY_TIME"])
        await self.send(self.text("single"))
        await self.expire_now()
        self.assertEqual(self.visible[-2:],["single","DGT_DISPLAY_TIME"])

    async def test_foreground_warning_or_real_clock_start_supersedes_group(self):
        group=groups._Group()
        await self.send(self.text("coach",group))
        await self.send(self.text("warning"))
        await self.expire_now()
        await self.send(self.text("late coach",group))
        await self.send(self.boundary(group))
        self.assertEqual(self.visible,["coach","warning","DGT_DISPLAY_TIME"])
        group=groups._Group()
        await self.send(self.text("fresh coach",group))
        await self.expire_now()
        await self.send(self.Dgt.CLOCK_START(side=self.ClockSide.LEFT,devs={"web"}))
        await self.send(self.boundary(group))
        self.assertEqual(self.visible[-2:],["fresh coach","DGT_CLOCK_START"])

    async def test_abandoned_group_expires_even_without_its_boundary(self):
        with patch.object(groups, "_MAX_GROUP_SECONDS", .035):
            group=groups._Group()
        await self.send(self.text("incomplete",group))
        await self.expire_now()
        self.assertEqual(self.visible,["incomplete"])
        for _ in range(25):
            if len(self.visible)>1: break
            await asyncio.sleep(.01)
        self.assertEqual(self.visible,["incomplete","DGT_DISPLAY_TIME"])
        await self.send(self.text("stale",group))
        self.assertEqual(len(self.visible),2)
