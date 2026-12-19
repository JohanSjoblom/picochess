"""Fake Bluetooth LE e-boards (Bumble) for testing PicoChess's bluepy rights on virtual controllers.

--board chesslink: Millennium ChessLink (eboard/chesslink/chess_link_bluepy.py)
--board chessnut:  regular Chessnut (eboard/chessnut, shared eboard/ble_transport.py)
--board ichessone: iChessOne (eboard/ichessone, shared eboard/ble_transport.py)

The board advertises its name on a btvirt controller, answers the driver's commands and, once it
has sent its first position, plays the moves given with --moves. It logs "led on" when PicoChess
lights squares, for example to show the engine's reply.
"""

import argparse
import asyncio
import fcntl
import logging
import socket
import time

log = logging.getLogger("ble-eboard")

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"


class Position:
    def __init__(self):
        self.squares = [" "] * 64  # a1 = 0, h8 = 63
        for i, row in enumerate(START.split("/")):
            file = 0
            for c in row:
                if c.isdigit():
                    file += int(c)
                else:
                    self.squares[(7 - i) * 8 + file] = c
                    file += 1

    def move(self, uci):
        src = (int(uci[1]) - 1) * 8 + ord(uci[0]) - 97
        dst = (int(uci[3]) - 1) * 8 + ord(uci[2]) - 97
        self.squares[dst], self.squares[src] = self.squares[src], " "


def nibble_board(squares, codes, col_order):
    """Inverse of the Chessnut/iChessOne parsers: board index i (a1=0) -> nibble of data[row*4+col]."""
    out = bytearray(32)
    i = 0
    for row in range(7, -1, -1):
        for col in col_order:
            out[row * 4 + col] = (codes[squares[i]] << 4) | codes[squares[i + 1]]
            i += 2
    return bytes(out)


# ---- ChessLink ----

def odd_parity(c):
    b = ord(c) & 127
    return b | 128 if bin(b).count("1") % 2 == 0 else b


def cl_frame(msg):
    crc = 0
    for c in msg:
        crc ^= ord(c)
    return bytes(odd_parity(c) for c in msg + f"{crc:02X}")


def cl_unframe(data):
    msg = "".join(chr(b & 127) for b in data)
    body, crc = msg[:-2], msg[-2:]
    calc = 0
    for c in body:
        calc ^= ord(c)
    return body, crc == f"{calc:02X}"


class ChessLink:
    name = b"MILLENNIUM CHESS"
    service = "49535343-fe7d-4ae5-8fa9-9fafd205e455"
    notify_uuid = "49535343-1e4d-4bd9-ba61-23c647249616"
    write_uuid = "49535343-8841-43f4-a8d4-ecbe34729bb3"

    def position(self, pos):
        # chess_link.py reads rank 1 first and each rank from file h to file a
        ranks = (reversed(pos.squares[rank * 8:rank * 8 + 8]) for rank in range(8))
        return cl_frame("s" + "".join(c if c != " " else "." for squares in ranks for c in squares))

    def handle(self, data, pos):
        """Return (log text, replies, whether a position was sent)."""
        cmd, ok = cl_unframe(data)
        if not ok or not cmd:
            return f"{cmd!r} (bad CRC)", [], False
        c = cmd[0]
        if c == "S":
            return cmd, [self.position(pos)], True
        if c == "L" and cmd[3:].strip("0"):  # L, slot time, then one brightness per LED
            return "led on " + cmd[:12], [cl_frame("l")], False
        answer = {"V": "v0110", "L": "l", "X": "x", "W": "w" + cmd[1:5], "R": "r" + cmd[1:3] + "00"}.get(c)
        return cmd[:12], [cl_frame(answer)] if answer else [], False


# ---- Chessnut (regular) ----

CHESSNUT_CODES = {" ": 0, "P": 7, "R": 6, "N": 10, "B": 9, "Q": 11, "K": 12,
                  "p": 4, "r": 8, "n": 5, "b": 3, "q": 1, "k": 2}


class Chessnut:
    name = b"Chessnut Air"
    service = "1b7e8261-2877-41c3-b46e-cf057c562023"
    notify_uuid = "1b7e8262-2877-41c3-b46e-cf057c562023"
    write_uuid = "1b7e8272-2877-41c3-b46e-cf057c562023"

    def position(self, pos):
        return b"\x01\x24" + nibble_board(pos.squares, CHESSNUT_CODES, range(3, -1, -1)) + bytes(4)

    def handle(self, data, pos):
        replies, sent_position = [], False
        if data.startswith(b"\x21\x01"):  # realtime mode: the board streams its position
            replies.append(self.position(pos))
            sent_position = True
        if b"\x31\x01\x00" in data:  # files count: a regular Chessnut answers once
            replies.append(b"\x32\x01\x00")
        if data.startswith(b"\x29\x01"):  # battery
            replies.append(b"\x2a\x02\x50\x00")
        if data.startswith(b"\x0a\x08") and any(data[2:10]):
            return "led on " + data.hex(), replies, sent_position
        return data.hex(), replies, sent_position


# ---- iChessOne ----

ICHESSONE_CODES = {" ": 0, "P": 1, "N": 2, "B": 3, "R": 4, "Q": 5, "K": 6,
                   "p": 7, "n": 8, "b": 9, "r": 10, "q": 11, "k": 12}


class IChessOne:
    name = b"iChessOne"
    service = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
    notify_uuid = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
    write_uuid = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"

    def position(self, pos):
        return b"\x3d\x70" + nibble_board(pos.squares, ICHESSONE_CODES, range(4))

    def handle(self, data, pos):
        if data == b"RP":
            return data.hex(), [self.position(pos)], True
        if data == b"RB":
            return data.hex(), [b"\x3d\x62\x00\x50"], False
        if data.startswith(b"\x45\x4c") and any(data[5:13]):
            return "led on " + data.hex(), [], False
        return data.hex(), [], False


BOARDS = {"chesslink": ChessLink, "chessnut": Chessnut, "ichessone": IChessOne}


def hci_device_down(hci_index):
    """Bring the controller down (HCIDEVDOWN); the HCI user channel refuses a running one."""
    for attempt in range(60):  # a board that just stopped, or a connection attempt, may still hold it
        try:
            with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as sock:
                fcntl.ioctl(sock.fileno(), 0x400448CA, hci_index)
            return
        except OSError as e:
            if e.errno != 16 or attempt == 59:
                raise
            time.sleep(0.5)


async def run(kind, hci_index, moves, move_delay):
    from bumble.core import AdvertisingData
    from bumble.device import Device, DeviceConfiguration
    from bumble.gatt import Characteristic, CharacteristicValue, Service
    from bumble.hci import OwnAddressType
    from bumble.transport import open_transport

    board = BOARDS[kind]()
    pos = Position()
    state = {"moves_started": False, "connection": None}

    hci_device_down(hci_index)
    async with await open_transport(f"hci-socket:{hci_index}") as hci:
        config = DeviceConfiguration(name=board.name.decode(), classic_enabled=False, le_enabled=True)
        device = Device.from_config_with_hci(config, hci.source, hci.sink)

        async def send(data):
            conn = state["connection"]
            size = (conn.att_mtu - 3) if conn else 20  # split like a real board at the negotiated MTU
            for i in range(0, len(data), size):
                await device.notify_subscribers(notify, data[i:i + size])
            log.info("tx %s", data[:16].hex() + ("..." if len(data) > 16 else ""))

        async def play():
            for uci in moves:
                await asyncio.sleep(move_delay)
                pos.move(uci)
                log.info("board move %s", uci)
                await send(board.position(pos))

        def on_write(connection, value):
            text, replies, sent_position = board.handle(bytes(value), pos)
            log.info("rx %s", text)
            loop = asyncio.get_running_loop()

            async def answer():
                for reply in replies:
                    await send(reply)

            loop.create_task(answer())
            if sent_position and moves and not state["moves_started"]:
                state["moves_started"] = True
                loop.create_task(play())

        notify = Characteristic(
            board.notify_uuid,
            Characteristic.Properties.READ | Characteristic.Properties.NOTIFY,
            Characteristic.READABLE,
            CharacteristicValue(read=lambda connection: b""),
        )
        write = Characteristic(
            board.write_uuid,
            Characteristic.Properties.WRITE | Characteristic.Properties.WRITE_WITHOUT_RESPONSE,
            Characteristic.WRITEABLE,
            CharacteristicValue(write=on_write),
        )
        device.add_service(Service(board.service, [notify, write]))

        def on_connection(conn):
            state["connection"] = conn
            log.info("connected: %s", conn.peer_address)
            conn.on("connection_att_mtu_update", lambda: log.info("ATT MTU %d", conn.att_mtu))

        device.on("connection", on_connection)
        device.on("disconnection", lambda reason: log.info("disconnected: %s", reason))

        adv = AdvertisingData([
            (AdvertisingData.FLAGS, bytes([0x06])),
            (AdvertisingData.COMPLETE_LOCAL_NAME, board.name),
        ])
        await device.power_on()
        await device.start_advertising(
            own_address_type=OwnAddressType.PUBLIC, auto_restart=True, advertising_data=bytes(adv)
        )
        log.info("%s advertising on hci%d (%s)", board.name.decode(), hci_index, device.public_address)
        await hci.source.terminated


def self_test():
    pos = Position()
    raw = ChessLink().position(pos)
    body, ok = cl_unframe(raw)
    assert ok and len(raw) == 67 and body[1:9] == "RNBKQBNR"
    pos.move("e2e4")
    assert pos.squares[28] == "P" and pos.squares[12] == " "
    assert len(Chessnut().position(pos)) == 38 and len(IChessOne().position(pos)) == 34
    assert ChessLink().handle(cl_frame("L20" + "00" * 40 + "FF" + "00" * 40), pos)[0].startswith("led on")
    assert not ChessLink().handle(cl_frame("L20" + "00" * 81), pos)[0].startswith("led on")
    assert Chessnut().handle(b"\x0a\x08\x00\x00\x00\x10\x00\x00\x00\x00", pos)[0].startswith("led on")
    assert not IChessOne().handle(b"\x45\x4c\x00\x0f" + bytes(10) + b"\x01\xff", pos)[0].startswith("led on")
    print("self-test ok")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--board", choices=sorted(BOARDS), default="chesslink")
    parser.add_argument("--hci", type=int, default=1)
    parser.add_argument("--moves", default="", help="comma-separated UCI moves made on the board")
    parser.add_argument("--move-delay", type=float, default=8.0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    moves = [m for m in args.moves.split(",") if m]
    asyncio.run(run(args.board, args.hci, moves, args.move_delay))


if __name__ == "__main__":
    main()
