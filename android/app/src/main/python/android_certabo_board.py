"""Android USB host for Johan's Certabo driver; no direct access to /dev."""
import asyncio
import logging
from pathlib import Path
import queue
import re
import threading
import time

from android_chessnut_board import read_snapshot

log = logging.getLogger(__name__)
_RECALIBRATE = b"\0PICO_CERTABO_NEW_USB_IDENTITY\0"


def snapshot_path(base):
    return Path(base).parent / "certabo-bridge" / "board.json"


def enabled(base):
    return read_snapshot(snapshot_path(base)).get("enabled") is True


class Frames:
    """Bounded framing, rejecting unrelated serial adapters before LED writes."""
    CAP = 2048

    def __init__(self):
        self.rest = bytearray()

    def feed(self, chunk):
        if len(chunk) > 4096:
            self.rest.clear()
            return []
        result = []
        for value in chunk:
            if value == ord(":"):
                self.rest[:] = b":"
                continue
            if not self.rest:
                continue
            self.rest.append(value)
            if len(self.rest) > self.CAP:
                self.rest.clear()
            elif value == 10:
                frame = bytes(self.rest)
                self.rest.clear()
                if self.valid(frame):
                    result.append(frame)
        return result

    @staticmethod
    def valid(frame):
        if not frame.startswith(b":") or not frame.endswith(b"\r\n"):
            return False
        payload = frame[1:-2].translate(None, b"LD*")
        words = payload.split()
        return len(words) in (8, 320) and all(
            re.fullmatch(rb"[0-9]{1,3}", word) and int(word) <= 255 for word in words
        )


class _AndroidUsb:
    def __init__(self):
        from java import cast, jclass
        platform = jclass("com.chaquo.python.Python").getPlatform()
        self.context = cast("com.chaquo.python.android.AndroidPlatform", platform).getApplication()
        self.bridge = jclass("de.molli.picochess.original.CertaboUsbBridge")

    def approved(self):
        value = self.bridge.approvedDevice(self.context)
        return str(value) if value is not None else None

    def open(self, name):
        return self.bridge.openSerial(self.context, name)


class Transport:
    """Drop-in queue contract of Certabo's upstream USB transport."""
    def __init__(self, events, backend, handshake_timeout=3):
        self.events = events
        self.backend = backend
        self.handshake_timeout = handshake_timeout
        self.port = None
        self.name = None
        self.identity = None
        self.frames = Frames()
        self.bootstrap = []
        self.last_state = None
        self.running = threading.Event()
        self.io_lock = threading.Lock()
        self.write_failed = threading.Event()
        self.thread = None

    def is_init(self):
        return True

    def search_board(self):
        return self.backend.approved()

    def _verified_open(self, name):
        port = self.backend.open(name)
        parser = Frames()
        until = time.monotonic() + self.handshake_timeout
        try:
            while time.monotonic() < until:
                frames = parser.feed(bytes(port.readBytes()))
                if frames:
                    return port, parser, frames
            raise OSError("No valid Certabo board frame received")
        except Exception:
            port.close()
            raise

    def open_mt(self, name):
        if name != self.backend.approved():
            return False
        try:
            self.port, self.frames, self.bootstrap = self._verified_open(name)
            self.name = name
            self.identity = self._identity(self.port)
            return True
        except Exception as exc:
            log.debug("Certabo USB handshake failed: %s", exc)
            return False

    @staticmethod
    def _identity(port):
        try:
            value = port.identity()
            return str(value) if value else None
        except Exception:
            return None

    def activate(self):
        # Wait until stock Protocol has installed the LED controller and Sentio parser.
        self.running.set()
        self.thread = threading.Thread(target=self._serve, name="certabo-usb", daemon=True)
        self.thread.start()

    def _state(self, online):
        if online == self.last_state:
            return
        self.last_state = online
        self.events.put("agent-state: " + ("online Certabo USB" if online else "offline Certabo USB disconnected"))

    def _send_frames(self, frames):
        for frame in frames:
            if not self.running.is_set():
                break
            self.events.put(frame)

    def _close(self):
        with self.io_lock:
            port, self.port = self.port, None
            if port is not None:
                try:
                    port.close()
                except Exception:
                    pass

    def _serve(self):
        try:
            self._state(True)
            self._send_frames(self.bootstrap)
            self.bootstrap = []
            last_approved = 0.0
            while self.running.is_set():
                if self.port is None:
                    # The Android side returns only the explicitly selected and still
                    # authorized endpoint. A newly approved address follows cable replug.
                    time.sleep(.8)
                    if not self.running.is_set():
                        continue
                    target = self.backend.approved()
                    if not target:
                        continue
                    try:
                        port, parser, first = self._verified_open(target)
                        identity = self._identity(port)
                        same_unit = identity is not None and identity == self.identity
                        with self.io_lock:
                            if not self.running.is_set():
                                port.close()
                                break
                            self.port, self.frames = port, parser
                            # Do not keep a stale calibration for a different USB adapter.
                            if not same_unit:
                                self.events.put(_RECALIBRATE)
                            self.name, self.identity = target, identity
                            self.write_failed.clear()
                        self._state(True)
                        self._send_frames(first)
                    except Exception:
                        continue
                try:
                    now = time.monotonic()
                    if now - last_approved >= 1:
                        last_approved = now
                        if self.backend.approved() != self.name:
                            raise OSError("Certabo USB selection changed")
                    if self.write_failed.is_set():
                        raise OSError("Certabo USB write failed")
                    self._send_frames(self.frames.feed(bytes(self.port.readBytes())))
                except Exception:
                    self._close()
                    self._state(False)
        finally:
            self._close()

    def quit(self):
        self.running.clear()
        self._close()

    def write_mt(self, data):
        with self.io_lock:
            if self.port is None or not self.running.is_set():
                return
            try:
                self.port.writeBytes(bytes(data))
            except Exception:
                self.write_failed.set()


def install(picochess, base, backend=None):
    """Keep Johan's role, parser, calibration, Sentio and LED controller unchanged."""
    from eboard.certabo import certabo_agent, protocol
    from dgt.api import Dgt, Message
    from utilities import DispatchDgt, DisplayMsg

    backend = _AndroidUsb() if backend is None else backend
    previous_protocol = protocol.Protocol
    previous_board = picochess.CertaboBoard
    protocol.Transport = lambda events: Transport(events, backend)

    class _InputFilter:
        """Receive a reconnect marker on the same thread that invokes the stock parser."""
        def __init__(self, owner, raw):
            self.owner, self.raw = owner, raw

        def __getattr__(self, name):
            return getattr(self.raw, name)

        def parse(self, msg):
            if msg == _RECALIBRATE:
                self.owner._read_new_board()
            else:
                self.raw.parse(msg)

        def calibrate(self, msg):
            if msg == _RECALIBRATE:
                self.owner._read_new_board()
            else:
                self.raw.calibrate(msg)

    class AndroidProtocol(previous_protocol):
        def _connect(self):
            super()._connect()
            if self.connected:
                self.parser = _InputFilter(self, self.parser)
                self.calibrator = _InputFilter(self, self.calibrator)
                self.trans.activate()

        def _read_new_board(self):
            self.debouncer.stop()
            self.debouncer.previous_fens.clear()
            self.calibrated = self.piece_recognition = self.initial_position_received = False
            self.brd_reversed = False
            with self.board_mutex:
                self.last_fen = None
            self.parser = _InputFilter(self, protocol.CertaboBoardMessageParser(self, self.low_gain))
            self.calibrator = _InputFilter(self, protocol.CertaboCalibrator(self))
            # Paths are still selected and serial-validated; discard old occupancy tracking.
            self.led_control.leds_initially_detected = False
            self.led_control.has_rgb_leds = False
            self.sentio = protocol.Sentio(self, self.led_control)

        def quit(self):
            self.debouncer.stop()
            if self.led_control is not None:
                self.led_control.stop()
            super().quit()

    certabo_agent.Protocol = AndroidProtocol

    class AndroidCertaboBoard(previous_board):
        def __init__(self, loop):
            super().__init__(loop)
            self._android_task = None
            self._connect_task = None

        def run(self):
            if self._android_task is None or self._android_task.done():
                self._connect_task = self.loop.create_task(self._connect())
                self._android_task = self.loop.create_task(self._poll())

        async def stop(self):
            for task in (self._connect_task, self._android_task):
                if task is not None:
                    task.cancel()
            await asyncio.gather(*(t for t in (self._connect_task,self._android_task)
                                   if t is not None), return_exceptions=True)
            self._connect_task = self._android_task = None
            if self.agent is not None:
                self.agent.quit()
            self.connected = False

        async def _poll(self):
            await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=False))
            next_spinner = 0.0
            waitchars = "/-\\|"
            i = 0
            while True:
                try:
                    result = self.appque.get_nowait()
                except queue.Empty:
                    result = {}
                cmd = result.get("cmd")
                if cmd == "agent_state":
                    new_state = result.get("state") == "online"
                    if new_state != self.connected:
                        self.connected = new_state
                        await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=new_state))
                        if new_state:
                            # DGT_NO_EBOARD_ERROR changes the web footer to disconnected.
                            await DispatchDgt.fire(Dgt.DISPLAY_TIME(force=True, wait=True, devs={"web"}))
                elif cmd == "raw_board_position" and self.connected:
                    fen = result["fen"].split(" ")[0]
                    await DisplayMsg.show(Message.DGT_FEN(fen=fen, raw=True))
                elif cmd == "request_promotion_dialog" and self.connected:
                    await DisplayMsg.show(Message.PROMOTION_DIALOG(move=result["move"]))
                now = time.monotonic()
                if not self.connected and now >= next_spinner:
                    next_spinner = now + 1
                    await DisplayMsg.show(Message.DGT_NO_EBOARD_ERROR(text=self._display_text(
                        "Connect Certabo by USB", "Certabo USB", "Certabo", waitchars[i % 4])))
                    i += 1
                await asyncio.sleep(.035)

    picochess.CertaboBoard = AndroidCertaboBoard
