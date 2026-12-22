"""Android web clock: keep explicit multi-part PicoChess notices together.

Only Dispatcher-generated idle-time restores between a group's parts are
suppressed. Real clock commands, moves, warnings and isolated text retain
the original dispatcher behavior. A group never owns a physical clock.
"""

import asyncio
from contextvars import ContextVar
from functools import wraps
from time import monotonic

_MAX_GROUP_SECONDS = 60.0
_group_context = ContextVar("pico_clock_group", default=None)
_installed = False


class _Group:
    def __init__(self):
        self.deadline = monotonic() + _MAX_GROUP_SECONDS
        self.cancelled = False
        self.finished = False

    def __deepcopy__(self, _memo):
        # The dispatch queues deep-copy each DGT/Display message; ownership
        # and cancellation must refer to the same transaction across queues.
        return self

    def valid(self):
        return not self.cancelled and not self.finished and monotonic() < self.deadline


def install():
    global _installed
    if _installed:
        return
    from dgt.api import Dgt, DgtApi, Message
    from dgt.display import DgtDisplay
    from dispatcher import Dispatcher
    from mainloop import MainLoop
    from utilities import DispatchDgt, DisplayDgt, DisplayMsg

    _installed = True
    dispatch = DispatchDgt.fire
    display = DisplayMsg.show
    process_dispatch = Dispatcher._process_message
    expire = Dispatcher._stopped_maxtimer
    process_display = DgtDisplay._process_message
    coach = MainLoop.call_pico_coach

    def relinquish(dispatcher, group, cancelled):
        if getattr(dispatcher, "_android_clock_owner", None) is not group:
            return False
        dispatcher._android_clock_owner = None
        timer = dispatcher._android_clock_owner_expiry
        dispatcher._android_clock_owner_expiry = None
        if timer is not None:
            timer.cancel()
        if cancelled:
            group.cancelled = True
        return True

    async def restore(dispatcher):
        # Process like original idle restoration without restarting the actual
        # time control. The synthetic DGT queue event belongs only to web.
        if "web" in dispatcher.devices and dispatcher.clock_connected.get("web"):
            await DisplayDgt.show(Dgt.DISPLAY_TIME(force=False, wait=True, devs={"web"}))

    def arm(dispatcher, group):
        if getattr(dispatcher, "_android_clock_owner", None) is group:
            return
        dispatcher._android_clock_owner = group

        async def watchdog():
            if relinquish(dispatcher, group, cancelled=True):
                if not dispatcher.maxtimer_running.get("web") and not dispatcher.tasks.get("web"):
                    await restore(dispatcher)

        loop = dispatcher.main_loop
        dispatcher._android_clock_owner_expiry = loop.call_later(
            max(0.0, group.deadline - monotonic()), lambda: loop.create_task(watchdog())
        )

    async def end(group):
        marker = Dgt.DISPLAY_TIME(force=False, wait=True, devs={"web"})
        marker._android_clock_group_end = group
        await dispatch(marker)

    @wraps(dispatch)
    async def mark_dispatch(message):
        group = _group_context.get()
        if group is not None and isinstance(message, Dgt.DISPLAY_TEXT) and "web" in message.devs:
            message._android_clock_group = group
        await dispatch(message)

    @wraps(display)
    async def mark_display(message):
        group = _group_context.get()
        if group is not None and isinstance(message, Message.PICOTUTOR_MSG):
            message._android_clock_group = group
        await display(message)

    @wraps(coach)
    async def grouped_coach(self):
        # Coach is an already-defined transaction in the original core. It
        # ends through the same DisplayMsg queue as its messages, even after
        # cancellation; do not identify translated text or infer time gaps.
        group = _Group()
        token = _group_context.set(group)
        try:
            return await coach(self)
        finally:
            _group_context.reset(token)
            marker = Message.PICOTUTOR_MSG(eval_str="")
            marker._android_clock_group_end = group
            await display(marker)

    @wraps(process_display)
    async def grouped_display(self, message):
        boundary = getattr(message, "_android_clock_group_end", None)
        if boundary is not None:
            await end(boundary)
            return
        group = getattr(message, "_android_clock_group", None)
        if isinstance(message, Message.PICOTUTOR_MSG) and group is not None:
            token = _group_context.set(group)
            try:
                return await process_display(self, message)
            finally:
                _group_context.reset(token)
        multi = isinstance(message, (Message.TIMECONTROL_CHECK, Message.PGN_GAME_END))
        if isinstance(message, Message.SHOW_TEXT):
            text = message.text_string
            multi = (isinstance(text, str) and "K20_" not in text and text not in {
                "NO_ARTWORK", "NEW_POSITION", "POSITION_WAIT", "NEW_POSITION_SCAN"
            } and len(self._convert_pico_string(text)) > 1)
        if not multi:
            return await process_display(self, message)
        group = _Group()
        token = _group_context.set(group)
        try:
            return await process_display(self, message)
        finally:
            _group_context.reset(token)
            await end(group)

    @wraps(process_dispatch)
    async def grouped_dispatch(self, message, dev):
        if dev != "web":
            return await process_dispatch(self, message, dev)
        boundary = getattr(message, "_android_clock_group_end", None)
        if boundary is not None:
            boundary.finished = True
            if relinquish(self, boundary, cancelled=False):
                await restore(self)
            return
        kind = repr(message)
        candidate = getattr(message, "_android_clock_group", None)
        # Match the original dispatcher: a command only belongs to the
        # visible display if the web clock is registered and it is not a
        # duplicate text/move that the original would ignore.
        visible = self.clock_connected.get(dev)
        if kind in (DgtApi.DISPLAY_MOVE, DgtApi.DISPLAY_TEXT):
            visible = visible and (self.display_hash[dev] != hash(message) or message.beep)
        if kind == DgtApi.CLOCK_START and self.dgtmenu.inside_updt_menu():
            visible = False
        if candidate is not None and not candidate.valid():
            return  # do not paint late parts of a superseded/finished group
        if visible and kind in (DgtApi.DISPLAY_MOVE, DgtApi.DISPLAY_TEXT, DgtApi.DISPLAY_TIME, DgtApi.CLOCK_START):
            owner = getattr(self, "_android_clock_owner", None)
            if owner is not None and owner is not candidate:
                relinquish(self, owner, cancelled=True)
            if candidate is not None:
                arm(self, candidate)
        return await process_dispatch(self, message, dev)

    @wraps(expire)
    async def grouped_expire(self, dev):
        owner = getattr(self, "_android_clock_owner", None)
        if dev == "web" and owner is not None:
            if owner.valid() and dev in self.devices and not self.tasks[dev]:
                # Original _stopped_maxtimer without its idle DISPLAY_TIME.
                # If anything was queued, its complete original drain path
                # (real clock commands and group markers included) still runs.
                self.maxtimer_running[dev] = False
                self.dgtmenu.disable_picochess_displayed(dev)
                return
            if not owner.valid():
                relinquish(self, owner, cancelled=True)
        return await expire(self, dev)

    DispatchDgt.fire = staticmethod(mark_dispatch)
    DisplayMsg.show = staticmethod(mark_display)
    MainLoop.call_pico_coach = grouped_coach
    DgtDisplay._process_message = grouped_display
    Dispatcher._process_message = grouped_dispatch
    Dispatcher._stopped_maxtimer = grouped_expire
