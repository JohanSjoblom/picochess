#!/usr/bin/env python3
"""Emulated DGT Bluetooth e-board for PicoChess Bluetooth tests (proof of concept).

Runs a Bumble host on a Linux HCI controller taken over through the HCI user
channel (for example a btvirt controller). The device is discoverable as
DGT_BT_<serial>, accepts pairing, and answers the DGT board protocol on RFCOMM
channel 1, the channel `rfcomm connect` uses by default.

    dgt_bt_board.py --self-test
    dgt_bt_board.py --hci 1 [--serial 12345]
"""

import argparse
import asyncio
import logging

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
PIECE_CODES = {"P": 1, "R": 2, "N": 3, "B": 4, "K": 5, "Q": 6, "p": 7, "r": 8, "n": 9, "b": 10, "k": 11, "q": 12}
SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"

# Board -> PC message ids and PC -> board command codes, as in dgt/util.py
MSG_BOARD_DUMP, MSG_BWTIME, MSG_SERIALNR, MSG_VERSION, MSG_BATTERY, MSG_LONG_SERIALNR = (
    0x06,
    0x0D,
    0x11,
    0x13,
    0x20,
    0x22,
)
CMD_SEND_BRD, CMD_RETURN_SERIALNR, CMD_SEND_BATTERY, CMD_SEND_VERSION, CMD_LONG_SERIALNR = 0x42, 0x45, 0x4C, 0x4D, 0x55
CMD_CLOCK_MESSAGE = 0x2B
CLOCK_VERSION = 0x09

log = logging.getLogger("dgt-emu")


def frame(msg_id: int, data) -> bytes:
    size = 3 + len(data)
    return bytes([0x80 | msg_id, (size >> 7) & 0x7F, size & 0x7F, *data])


def fen_to_squares(fen: str) -> list:
    """64 DGT piece codes, square 0 = a8 ... 63 = h1."""
    squares = []
    for char in fen.split()[0].replace("/", ""):
        squares.extend([0] * int(char) if char.isdigit() else [PIECE_CODES[char]])
    assert len(squares) == 64, fen
    return squares


class DgtProtocol:
    """Board side of the DGT serial protocol: bytes from PicoChess in, replies out."""

    def __init__(self, serial: str = "12345", fen: str = START_FEN, battery: int = 80):
        self.serial = serial.encode()
        self.squares = fen_to_squares(fen)
        self.battery = battery
        self.buffer = b""

    def feed(self, data: bytes) -> bytes:
        self.buffer += data
        replies = b""
        while self.buffer:
            if self.buffer[0] == CMD_CLOCK_MESSAGE:
                # 0x2B, length, then `length` bytes: 0x03 start, clock command, payload..., 0x00 end
                if len(self.buffer) < 2 or len(self.buffer) < 2 + self.buffer[1]:
                    break
                end = 2 + self.buffer[1]
                body, self.buffer = self.buffer[2:end], self.buffer[end:]
                replies += self.clock_ack(body[1] if len(body) > 1 else 0)
                continue
            cmd, self.buffer = self.buffer[0], self.buffer[1:]
            replies += self.reply(cmd)
        return replies

    def reply(self, cmd: int) -> bytes:
        if cmd == CMD_SEND_VERSION:
            return frame(MSG_VERSION, [3, 1])
        if cmd == CMD_SEND_BRD:
            return frame(MSG_BOARD_DUMP, self.squares)
        if cmd == CMD_RETURN_SERIALNR:
            return frame(MSG_SERIALNR, self.serial)
        if cmd == CMD_LONG_SERIALNR:
            return frame(MSG_LONG_SERIALNR, b"0000000001")
        if cmd == CMD_SEND_BATTERY:
            return frame(MSG_BATTERY, [self.battery] + [0] * 8)
        # Mode commands (reset, update, update nice) have no reply.
        # shortcut: Revelation II DGT_SET_LEDS (0x60) carries extra bytes that are not consumed; DGT_BT never sends it.
        log.debug("no reply for command 0x%02x", cmd)
        return b""

    @staticmethod
    def clock_ack(clock_cmd: int) -> bytes:
        """DGT_MSG_BWTIME ack in the layout dgt/board.py decodes: ack0 0x10, ack1 the clock command."""
        ack2 = 0x21 if clock_cmd == CLOCK_VERSION else 0  # clock version 2.1
        return frame(MSG_BWTIME, [0x0A, 0x10, clock_cmd & 0x7F, 0, ack2, 0, 0])


def self_test() -> None:
    protocol = DgtProtocol()
    assert protocol.feed(bytes([0x4B, CMD_SEND_VERSION])) == bytes([0x93, 0, 5, 3, 1])
    dump = protocol.feed(bytes([CMD_SEND_BRD]))
    assert dump[:3] == bytes([0x86, 0, 67]) and len(dump) == 67
    assert dump[3:11] == bytes([8, 9, 10, 12, 11, 10, 9, 8])  # rank 8: r n b q k b n r
    # A clock message split across two reads is answered once it is complete.
    assert protocol.feed(bytes([CMD_CLOCK_MESSAGE, 0x03, 0x03])) == b""
    ack = protocol.feed(bytes([CLOCK_VERSION, 0x00]))[3:]
    # Decode exactly like dgt/board.py does for DGT_MSG_BWTIME.
    assert (ack[0] & 0x0F) == 0x0A
    assert ((ack[1] & 0x7F) | ((ack[3] << 3) & 0x80)) == 0x10
    assert ((ack[2] & 0x7F) | ((ack[3] << 2) & 0x80)) == CLOCK_VERSION
    assert ((ack[4] & 0x7F) | ((ack[0] << 3) & 0x80)) == 0x21
    assert protocol.feed(bytes([CMD_RETURN_SERIALNR])) == frame(MSG_SERIALNR, b"12345")
    print("self-test ok")


def hci_device_down(hci_index: int) -> None:
    """Bring the controller down (HCIDEVDOWN); the HCI user channel refuses a running one."""
    import fcntl
    import socket

    with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
        fcntl.ioctl(sock.fileno(), 0x400448CA, hci_index)


async def run(hci_index: int, serial: str) -> None:
    from bumble.core import UUID
    from bumble.device import Device, DeviceConfiguration
    from bumble.rfcomm import Server, make_service_sdp_records
    from bumble.transport import open_transport

    hci_device_down(hci_index)  # bluetoothd powers new controllers on
    async with await open_transport(f"hci-socket:{hci_index}") as hci:
        config = DeviceConfiguration(
            name=f"DGT_BT_{serial}",
            class_of_device=0x001F00,
            classic_enabled=True,
            classic_sc_enabled=False,  # like an old BT 2.x board module
            le_enabled=False,
            keystore="JsonKeyStore",
        )
        device = Device.from_config_with_hci(config, hci.source, hci.sink)

        def on_dlc(dlc) -> None:
            protocol = DgtProtocol(serial)
            log.info("RFCOMM connected: %s", dlc)

            def on_data(data: bytes) -> None:
                log.debug("rx %s", data.hex())
                reply = protocol.feed(data)
                if reply:
                    log.debug("tx %s", reply.hex())
                    dlc.write(reply)

            dlc.sink = on_data
            dlc.on(dlc.EVENT_CLOSE, lambda: log.info("RFCOMM closed"))

        channel = Server(device).listen(on_dlc, channel=1)
        device.sdp_service_records = {0x00010001: make_service_sdp_records(0x00010001, channel, UUID(SPP_UUID))}
        await device.power_on()
        await device.set_discoverable(True)
        await device.set_connectable(True)
        log.info("DGT_BT_%s on hci%d (%s), RFCOMM channel %d", serial, hci_index, device.public_address, channel)
        await hci.source.terminated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--hci", type=int, default=1, help="controller index to take over (default 1)")
    parser.add_argument("--serial", default="12345", help="5-character serial, also the end of the BT name")
    parser.add_argument("--self-test", action="store_true", help="check the protocol encoding and exit")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(run(args.hci, args.serial))


if __name__ == "__main__":
    main()
