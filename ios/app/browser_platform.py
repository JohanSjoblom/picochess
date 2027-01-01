"""Platform boundary for the upstream PicoChess WASM feasibility probe.

Upstream code remains byte-identical. Native port enumeration and SSH are
not simulated: they explicitly expose no physical ports / raise unsupported.
The UCI protocol, lease, analysis and game logic remain the original code.
"""

from __future__ import annotations
import asyncio  # noqa: F401
import itertools
import os  # noqa: F401
import sys
import types
from pathlib import Path  # noqa: F401
import browser_host


def install_import_adapters():
    asyncssh = types.ModuleType("asyncssh")

    class UnsupportedSSH(RuntimeError):
        pass

    asyncssh.Error = UnsupportedSSH

    async def connect(*args, **kwargs):
        raise UnsupportedSSH("Native SSH requires an external network bridge")

    asyncssh.connect = connect
    sys.modules["asyncssh"] = asyncssh
    # Retain actual pyserial enums and errors from the dependency. Only the
    # serial port I/O itself is replaced, and rejects calls in this prototype.
    serial = types.ModuleType("serial")
    serial.__path__ = ["/deps/serial"]
    serial.VERSION = "3.5"
    sys.modules["serial"] = serial
    from serial import serialutil

    for n in dir(serialutil):
        if not n.startswith("_"):
            setattr(serial, n, getattr(serialutil, n))

    class BrowserSerial:
        def __init__(self, *args, **kwargs):
            raise serial.SerialException("Serial requires a native or LAN board bridge")

    serial.Serial = BrowserSerial
    tools = types.ModuleType("serial.tools")
    tools.__path__ = ["/deps/serial/tools"]
    listed = types.ModuleType("serial.tools.list_ports")
    listed.comports = lambda *args, **kwargs: []
    tools.list_ports = listed
    serial.tools = tools
    sys.modules["serial.tools"] = tools
    sys.modules["serial.tools.list_ports"] = listed


_channels = {}
_next_id = itertools.count(1)


class BrowserUciTransport:
    def __init__(self, protocol, executable, retro_sound=False):
        self.channel = next(_next_id)
        self.protocol = protocol
        self.returncode = None
        self.closing = False
        # Exact MM V browser runtime: its forced ENT/display reply has
        # repeatedly arrived ~8 s after stop on Intel and physical M5.
        # This is not a search speed/strength option or a general MAME limit.
        # Browser launches the identical MM V driver with or without the
        # _art viewer suffix. Both paths use the same firmware stop input.
        self._force_move_grace = 12.0 if Path(str(executable)).parts[-2:] in (("mame", "mm5"), ("mame", "mm5_art")) else None
        _channels[self.channel] = self
        # The host must accept only a registered engine ID, not arbitrary
        # shell commands. Different opened channels are independent workers.
        browser_host.open_engine(self.channel, str(executable), retro_sound)
        protocol.connection_made(self)

    def get_pipe_transport(self, fd):
        return self if fd == 0 else None

    def write(self, data):
        for line in data.decode("utf-8").splitlines():
            browser_host.send(self.channel, line)

    def get_extra_info(self, name, default=None):
        if name == "pico_force_move_timeout" and self._force_move_grace is not None:
            return self._force_move_grace
        return default

    def get_pid(self):
        # No OS PID exists in a browser. None is safe for protocol repr;
        # never expose a dummy integer PID to the native killpg fallback.
        return None

    def get_returncode(self):
        return self.returncode

    def is_closing(self):
        return self.closing

    def close(self):
        if not self.closing and self.returncode is None:
            self.closing = True
            browser_host.close_engine(self.channel)

    terminate = close
    kill = close


def feed_line(channel, line):
    t = _channels.get(int(channel))
    if t and t.returncode is None:
        t.protocol.pipe_data_received(1, (str(line).rstrip("\r\n") + "\n").encode())


def feed_exit(channel, returncode):
    t = _channels.pop(int(channel), None)
    if t:
        t.returncode = int(returncode)
        t.closing = True
        t.protocol.connection_lost(None)


async def _popen(protocol_cls, command, *args, **kwargs):
    exe = command[0] if isinstance(command, (list, tuple)) else command
    protocol = protocol_cls()
    # MainLoop already supplies the original MAME launch option string.
    # Only the native Retro Sound switch crosses this process boundary.
    # Never execute an arbitrary command or pass arbitrary flags.
    import shlex

    retro_sound = False
    if isinstance(command, (list, tuple)) and "/mame/" in str(exe) and len(command) > 1:
        opts = shlex.split(str(command[1]))
        retro_sound = not ("-sound" in opts and opts[opts.index("-sound") + 1 : opts.index("-sound") + 2] == ["none"])
    return BrowserUciTransport(protocol, exe, retro_sound), protocol


def install_engine_transport():
    import chess.engine
    from uci.engine import CooperativeUciProtocol, UciEngine

    # Retain all original UciEngine, CooperativeUciProtocol and analysis code.
    # Only replace spawning OS processes with opening a registered worker.
    CooperativeUciProtocol.popen = classmethod(_popen)

    async def popen_uci(command, *a, **kw):
        transport, protocol = await _popen(chess.engine.UciProtocol, command, *a, **kw)
        try:
            await protocol.initialize()
        except BaseException:
            transport.close()
            raise
        return transport, protocol

    chess.engine.popen_uci = popen_uci

    def kill_worker(self):
        if self.transport:
            self.transport.kill()

    UciEngine._kill_process_group = kill_worker


# Black spaces complex slice bounds.
# pylama:ignore=E203
