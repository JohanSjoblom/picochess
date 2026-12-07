#!/usr/bin/env python3
"""Run PicoChess's real DgtBoard until it connects and reads the board (proof of concept).

    harness.py                  # no port: DgtBoard scans /dev, then Bluetooth (bluetoothctl + rfcomm)
    harness.py --port /dev/pts/N
    harness.py --pty-emulator   # local check: DgtBoard against dgt_bt_board.DgtProtocol over a pty

Prints "HARNESS OK" when the board version and the start-position dump have
arrived, then keeps the connection open (Ctrl+C or systemctl stop ends it),
unless --exit-after-connect is given.
"""

import argparse
import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

START_RAW_FEN = "raw fen [rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR]"


class Watch(logging.Handler):
    """Set events when DgtBoard logs the version and the start-position dump."""

    def __init__(self):
        super().__init__()
        self.version = threading.Event()
        self.dump = threading.Event()

    def emit(self, record):
        text = record.getMessage()
        if "board version" in text:
            self.version.set()
        if START_RAW_FEN in text:
            self.dump.set()


def start_pty_emulator() -> str:
    from dgt_bt_board import DgtProtocol

    master, slave = os.openpty()
    protocol = DgtProtocol()

    def serve():
        while True:
            try:
                data = os.read(master, 256)
            except OSError:  # EIO while no process has the slave open
                threading.Event().wait(0.1)
                continue
            reply = protocol.feed(data)
            if reply:
                os.write(master, reply)

    threading.Thread(target=serve, daemon=True).start()
    return os.ttyname(slave)


async def main(args) -> int:
    from dgt.board import DgtBoard

    watch = Watch()
    logging.getLogger().addHandler(watch)
    port = start_pty_emulator() if args.pty_emulator else args.port
    board = DgtBoard(port, False, False, False, asyncio.get_running_loop())
    board.run()
    loop = asyncio.get_running_loop()
    ok = await loop.run_in_executor(None, lambda: watch.version.wait(args.timeout) and watch.dump.wait(10))
    print(f"HARNESS {'OK' if ok else 'TIMEOUT'} device={board.device} channel={board.channel}", flush=True)
    if ok and not args.exit_after_connect:
        await asyncio.Event().wait()
    await board.stop()
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="", help="serial device; empty = PicoChess autoscan and Bluetooth")
    parser.add_argument("--pty-emulator", action="store_true", help="serve the emulator on a local pty")
    parser.add_argument("--timeout", type=float, default=120, help="seconds to wait for the board version")
    parser.add_argument("--exit-after-connect", action="store_true", help="stop the board and exit once connected")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    sys.exit(asyncio.run(main(args)))
