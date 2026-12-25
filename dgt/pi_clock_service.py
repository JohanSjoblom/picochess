# Copyright (C) 2013-2018 Jean-Francois Romang (jromang@posteo.de)
#                         Shivkumar Shivaji ()
#                         Jürgen Précour (LocutusOfPenguin@posteo.de)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

"""DGTPi clock access through dgtpicom.so, directly or through the clock service.

dgtpicom.so drives the clock over /dev/mem, which needs CAP_SYS_RAWIO and
CAP_DAC_OVERRIDE. The installer runs this file as picochess-dgtpi.service from
a root-owned copy, so only this small process holds those rights. PicoChess
and the engines it starts talk to it over a local socket and get neither.

This file uses only the standard library: the installer copies it out of the
repository and runs it with the system python3.
"""

import ctypes
import json
import logging
import os
import socket
import socketserver
import sys
import threading
import time

logger = logging.getLogger(__name__)

SOCKET_PATH = "/run/picochess-dgtpi.sock"
# Held around each clock call sequence, by the clock driver and by the
# shutdown path, so their sequences do not interleave.
CLOCK_LOCK = threading.Lock()
# Set by shutdown_dgtpi() at the end of its off/stop sequence, while it holds
# CLOCK_LOCK: from then on the clock driver makes no clock calls.
CLOCK_STOPPED = threading.Event()
SETUP_RETRY = 0.5  # seconds between set-up attempts of a clock that does not answer
MAX_REQUEST = 1024
MAX_TEXT = 32  # the clock shows 11 characters; longer text is a caller error
MAX_CONNECTIONS = 4  # PicoChess shares one connection, with room for reconnects during a stuck call
CLIENT_TIMEOUT = 2.0  # seconds PicoChess waits for a reply
BUSY_WAIT = 1.5  # seconds a request waits for a running clock call; keep below CLIENT_TIMEOUT


def _byte(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255


def _flag(value):
    return value in (0, 1) and not isinstance(value, bool)


def _text(value):
    return isinstance(value, str) and len(value.encode("utf-8")) <= MAX_TEXT and "\0" not in value


# Every call the clock service accepts, with a check for each argument.
OPERATIONS = {
    "init": (),
    "configure": (),
    "stop": (),
    "end_text": (),
    "get_button_message": (),
    "get_time": (),
    "off": (_byte,),
    "run": (_flag, _flag),
    "set_text": (_text, _byte, _byte, _byte),
    "set_and_run": (_flag, _byte, _byte, _byte, _flag, _byte, _byte, _byte),
}


class DirectDgtPiCom:
    """Call dgtpicom.so in this process; it needs the /dev/mem rights itself."""

    def __init__(self, library_path):
        self.lib = ctypes.cdll.LoadLibrary(library_path)
        self.lib.dgtpicom_stop.restype = None

    def init(self):
        return self.lib.dgtpicom_init()

    def configure(self):
        return self.lib.dgtpicom_configure()

    def stop(self):
        self.lib.dgtpicom_stop()
        return 0

    def off(self, mode):
        return self.lib.dgtpicom_off(mode)

    def end_text(self):
        return self.lib.dgtpicom_end_text()

    def run(self, left_run, right_run):
        return self.lib.dgtpicom_run(left_run, right_run)

    def set_text(self, text, beep, left_icons, right_icons):
        return self.lib.dgtpicom_set_text(text.encode("utf-8"), beep, left_icons, right_icons)

    def set_and_run(self, *args):
        return self.lib.dgtpicom_set_and_run(*args)

    def get_button_message(self):
        """Return (result, button, button_time)."""
        button, button_time = ctypes.c_byte(0), ctypes.c_byte(0)
        res = self.lib.dgtpicom_get_button_message(ctypes.pointer(button), ctypes.pointer(button_time))
        return res, button.value, button_time.value

    def get_time(self):
        """Return the six clock bytes: left h, m, s, right h, m, s."""
        clock_time = ctypes.create_string_buffer(6)
        self.lib.dgtpicom_get_time(clock_time)
        return list(clock_time.raw)


def handle_request(com, line, state=None):
    """Run one request line on com and return the reply as a dict.

    state (new_state()) belongs to one service process. A restarted service
    loads a fresh copy of dgtpicom.so while PicoChess keeps polling without
    calling init again, so a call first runs whichever of init and configure
    this process still lacks, at most every SETUP_RETRY seconds. A reconnect
    to a running process keeps its state. After stop only init is accepted,
    so nothing wakes a clock that was switched off.
    """
    try:
        request = json.loads(line)
        op, args = request["op"], request.get("args", [])
        checks = OPERATIONS[op]
    except (ValueError, KeyError, TypeError):
        return {"res": -1, "error": "bad request"}
    if not isinstance(args, list) or len(args) != len(checks) or not all(c(a) for c, a in zip(checks, args)):
        return {"res": -1, "error": "bad arguments for " + op}
    if state is not None:
        not_ready = _set_up(com, state, op)
        if not_ready:
            return not_ready
    result = getattr(com, op)(*args)
    if state is not None:
        _record(state, op, result)
    if op == "get_button_message":
        return {"res": result[0], "out": list(result[1:])}
    if op == "get_time":
        return {"res": 0, "out": result}
    return {"res": result}


def new_state():
    """Set-up state of a newly started service process."""
    return {"initialized": False, "configured": False, "stopped": False, "retry_at": 0.0}


def _set_up(com, state, op):
    """Run the init and configure op still needs; return an error reply if the clock is not ready."""
    if op in ("init", "stop"):
        return None
    if state["stopped"]:
        return {"res": -1, "error": "clock stopped"}
    if state["initialized"] and (state["configured"] or op == "configure"):
        return None
    if time.monotonic() < state["retry_at"]:
        return {"res": -1, "error": "clock not ready"}
    if not state["initialized"]:
        state["initialized"] = com.init() >= 0
    if state["initialized"] and op != "configure" and not state["configured"]:
        state["configured"] = com.configure() >= 0
    if state["initialized"] and (state["configured"] or op == "configure"):
        return None
    state["retry_at"] = time.monotonic() + SETUP_RETRY
    return {"res": -1, "error": "clock not ready"}


def _record(state, op, result):
    if op == "init" and result >= 0:
        state.update(initialized=True, configured=False, stopped=False)
    elif op == "configure":
        state["configured"] = result >= 0
    elif op == "stop":
        state.update(initialized=False, configured=False, stopped=True)


class DgtPiComClient:
    """Same calls as DirectDgtPiCom, sent to the clock service.

    Each call is one short round trip on a local socket, in place of the
    blocking dgtpicom.so call PicoChess made before. Any socket error returns
    -1, which the callers already treat as a clock error, and the next call
    reconnects.
    """

    def __init__(self, path=SOCKET_PATH, timeout=CLIENT_TIMEOUT):
        self.path = path
        self.timeout = timeout
        self.lock = threading.Lock()
        self.sock = None
        self.reader = None
        self.error = None  # the connection problem last logged, until the service answers again

    def _call(self, op, *args):
        with self.lock:
            try:
                if self.sock is None:
                    self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.sock.settimeout(self.timeout)
                    self.sock.connect(self.path)
                    self.reader = self.sock.makefile("rb")
                self.sock.sendall(json.dumps({"op": op, "args": list(args)}).encode() + b"\n")
                reply = json.loads(self.reader.readline(MAX_REQUEST) or b"null")
                if not isinstance(reply, dict):
                    raise OSError("clock service closed the connection")
                if self.error:
                    logger.info("clock service %s answers again", self.path)
                    self.error = None
                return reply
            except (OSError, ValueError) as exc:
                self.close_locked()
                # Name socket and permission problems once, so they are not taken for a jack fault.
                if str(exc) != self.error:
                    logger.warning("clock service %s: %s", self.path, exc)
                    self.error = str(exc)
                return {"res": -1}

    def close_locked(self):
        for stream in (self.reader, self.sock):
            if stream is not None:
                stream.close()
        self.sock = self.reader = None

    def init(self):
        return self._call("init")["res"]

    def configure(self):
        return self._call("configure")["res"]

    def stop(self):
        return self._call("stop")["res"]

    def off(self, mode):
        return self._call("off", mode)["res"]

    def end_text(self):
        return self._call("end_text")["res"]

    def run(self, left_run, right_run):
        return self._call("run", left_run, right_run)["res"]

    def set_text(self, text, beep, left_icons, right_icons):
        return self._call("set_text", text, beep, left_icons, right_icons)["res"]

    def set_and_run(self, *args):
        return self._call("set_and_run", *args)["res"]

    def get_button_message(self):
        reply = self._call("get_button_message")
        button, button_time = reply.get("out", [0, 0])
        return reply["res"], button, button_time

    def get_time(self):
        """Return the six clock bytes, or None if the service did not answer."""
        return self._call("get_time").get("out")


_shared_com = None
_shared_lock = threading.Lock()


def _has_clock_rights():
    """Check whether this process has the rights for direct /dev/mem access."""
    if getattr(os, "geteuid", lambda: 0)() == 0:
        return True
    # A failed clock service install keeps the older Python file capabilities.
    needed = (1 << 17) | (1 << 1)  # CAP_SYS_RAWIO and CAP_DAC_OVERRIDE
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as status:
            for line in status:
                if line.startswith("CapEff:"):
                    return int(line.partition(":")[2], 16) & needed == needed
    except (OSError, ValueError):
        pass
    return False


def open_dgtpicom(library_path="etc/dgtpicom.so", socket_path=SOCKET_PATH):
    """Share one clock transport between the driver and shutdown path.

    Prefer the service when its socket exists. If it is missing, use the
    library directly only with clock rights. Otherwise retry the socket on
    subsequent calls.
    """
    global _shared_com
    with _shared_lock:
        if _shared_com is None:
            socket_exists = os.path.exists(socket_path)
            if socket_exists or not _has_clock_rights():
                _shared_com = DgtPiComClient(socket_path)
                logger.info("DGTPi clock transport: service socket %s", socket_path)
                if not socket_exists:
                    logger.warning("DGTPi clock service socket %s is missing; will retry on clock calls", socket_path)
            else:
                _shared_com = DirectDgtPiCom(library_path)
                logger.info("DGTPi clock transport: direct library %s", library_path)
        return _shared_com


class _Handler(socketserver.StreamRequestHandler):
    timeout = 30  # seconds of inactivity before releasing the connection slot

    def handle(self):
        try:
            self._serve_requests()
        except (socket.timeout, BrokenPipeError, ConnectionResetError):
            return

    def _serve_requests(self):
        while True:
            line = self.rfile.readline(MAX_REQUEST + 1)
            if not line:
                return
            if len(line) > MAX_REQUEST:
                # Read the rest of the line too: one reply per request keeps the client in step.
                while line and not line.endswith(b"\n"):
                    line = self.rfile.readline(MAX_REQUEST + 1)
                reply = {"res": -1, "error": "request too long"}
            elif self.server.com_lock.acquire(timeout=BUSY_WAIT):
                try:
                    reply = handle_request(self.server.com, line, self.server.state)
                finally:
                    self.server.com_lock.release()
            else:
                # The library call may be stuck. Give up while the client still
                # waits, so requests do not pile up behind it. A command that gets
                # the lock late can still finish after the client's timeout.
                reply = {"res": -1, "error": "clock busy"}
            self.wfile.write(json.dumps(reply).encode() + b"\n")


# PicoChess imports this module on every platform; Python builds without
# AF_UNIX (Windows) have no UnixStreamServer, and only the service needs it.
if hasattr(socketserver, "UnixStreamServer"):

    class ClockServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

        def __init__(self, com, listen_socket):
            super().__init__(None, _Handler, bind_and_activate=False)
            self.socket.close()  # the base class made its own; serve the one systemd passed
            self.socket = listen_socket
            self.com = com
            self.com_lock = threading.Lock()
            self.connection_slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
            self.state = new_state()

        def process_request(self, request, client_address):
            if not self.connection_slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                super().process_request(request, client_address)
            except BaseException:
                self.connection_slots.release()
                raise

        def process_request_thread(self, request, client_address):
            try:
                super().process_request_thread(request, client_address)
            finally:
                self.connection_slots.release()


def main(argv):
    if len(argv) != 2:
        print("usage: pi_clock_service.py /path/to/dgtpicom.so", file=sys.stderr)
        return 2
    # systemd socket activation passes the listening socket as fd 3
    if os.environ.get("LISTEN_FDS") != "1" or os.environ.get("LISTEN_PID") != str(os.getpid()):
        print("start this through picochess-dgtpi.socket", file=sys.stderr)
        return 2
    listen_socket = socket.socket(fileno=3)
    ClockServer(DirectDgtPiCom(argv[1]), listen_socket).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
