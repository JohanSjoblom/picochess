#!/usr/bin/env python3
"""Emulated DGT USB e-board for PicoChess tests (proof of concept).

Creates a USB CDC-ACM gadget on the dummy_hcd virtual USB controller. The same
kernel then sees a real USB serial device (/dev/ttyACM*, through cdc_acm and
udev), and this script answers the DGT protocol on the gadget side (/dev/ttyGS*).
Run as root.

    dgt_usb_board.py           # create the gadget, plug it in, serve until stopped
    dgt_usb_board.py unplug    # simulate pulling the USB cable
    dgt_usb_board.py plug      # and plugging it back in
"""

import argparse
import logging
import os
import signal
import subprocess
import sys
import time
import tty
from pathlib import Path

from dgt_bt_board import DgtProtocol

GADGET = Path("/sys/kernel/config/usb_gadget/dgt_poc")
log = logging.getLogger("dgt-usb-emu")


def udc_name() -> str:
    return sorted(os.listdir("/sys/class/udc"))[0]  # dummy_udc.0


def plug(on: bool) -> None:
    (GADGET / "UDC").write_text(udc_name() if on else "\n")
    log.info("USB cable %s", "plugged in" if on else "pulled")


def create_gadget(serial: str) -> Path:
    subprocess.run(["modprobe", "dummy_hcd"], check=True)
    subprocess.run(["modprobe", "libcomposite"], check=True)
    if not GADGET.exists():
        GADGET.mkdir()
        (GADGET / "idVendor").write_text("0x1d6b")  # Linux Foundation
        (GADGET / "idProduct").write_text("0x0104")  # multifunction composite gadget
        strings = GADGET / "strings/0x409"
        strings.mkdir()
        (strings / "manufacturer").write_text("PicoChess test")
        (strings / "product").write_text("Emulated DGT e-board")
        (strings / "serialnumber").write_text(serial)
        (GADGET / "functions/acm.usb0").mkdir()
        (GADGET / "configs/c.1").mkdir()
        (GADGET / "configs/c.1/acm.usb0").symlink_to(GADGET / "functions/acm.usb0")
    port = (GADGET / "functions/acm.usb0/port_num").read_text().strip()
    return Path(f"/dev/ttyGS{port}")


def remove_gadget() -> None:
    if not GADGET.exists():
        return
    try:
        plug(False)
    except OSError:
        pass  # already unplugged
    (GADGET / "configs/c.1/acm.usb0").unlink(missing_ok=True)
    for sub in ("configs/c.1", "functions/acm.usb0", "strings/0x409", ""):
        (GADGET / sub).rmdir()


def serve(gadget_tty: Path) -> None:
    while True:
        try:
            fd = os.open(gadget_tty, os.O_RDWR | os.O_NOCTTY)
        except OSError:
            time.sleep(0.5)
            continue
        tty.setraw(fd)  # no echo or line editing on the gadget side
        protocol = DgtProtocol()
        try:
            while True:
                data = os.read(fd, 256)
                if not data:
                    break  # hangup: cable pulled
                log.debug("rx %s", data.hex())
                reply = protocol.feed(data)
                if reply:
                    log.debug("tx %s", reply.hex())
                    os.write(fd, reply)
        except OSError as exc:
            log.info("gadget tty closed: %s", exc)
        finally:
            os.close(fd)
        time.sleep(0.2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", choices=["serve", "plug", "unplug"], default="serve")
    parser.add_argument("--serial", default="12345")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if args.action != "serve":
        plug(args.action == "plug")
        return
    gadget_tty = create_gadget(args.serial)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # run the cleanup below on systemctl stop
    try:
        plug(True)
        log.info("emulated DGT USB board on %s", gadget_tty)
        serve(gadget_tty)
    finally:
        remove_gadget()


if __name__ == "__main__":
    main()
