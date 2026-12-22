"""Throttle Android board messages sent to the original PicoChess clock path."""
from html import escape
from time import monotonic


class ClockNotice:
    def __init__(self, label, name, localize=None):
        self._localize = localize
        self._label = label
        self._name = name.casefold()
        self._last = ""
        self._next = 0.0

    async def publish(self, row, connected, display):
        if self._localize is not None and not connected:
            row = self._localize(row)
        detail = row.get("detail")
        if connected or row.get("enabled") is not True or not isinstance(detail, str):
            self._last = ""
            self._next = 0.0
            self._frame = 0
            return
        text = " ".join(detail.split())[:100]
        if not text:
            return
        mode = row.get("mode")
        scanning = mode == "search" and text.casefold().startswith((
            "suche nach ", "searching", "millennium chesslink wird gesucht"))
        animated = row.get("clock_animated", scanning or mode == "connect") is True
        if self._name not in text.casefold():
            text = self._label + ": " + text
        key = (text, animated)
        now = monotonic()
        if key != self._last or now >= self._next:
            if key != self._last:
                self._frame = 0
            self._last = key
            self._next = now + (0.5 if animated else 1.0)
            if animated:
                text += " " + ("/", "-", chr(92), "|")[self._frame]
                self._frame = (self._frame + 1) % 4
            await display(escape(text))


class BatteryNotice:
    """Forward only real readings; invalidate the previous reading on link loss."""
    def __init__(self):
        self._previous = None

    async def publish(self, row, connected, display):
        value = row.get("battery")
        if not connected or type(value) is not int or not 0 <= value <= 100:
            value = None
        if value == self._previous:
            return
        self._previous = value
        await display(0x7f if value is None else value)
