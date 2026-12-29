"""Platform transport test seam for unchanged upstream ChessnutBoard.
No physical connection is claimed. Only an explicit virtual test session
may inject validated positions and connection events; future bridge must
authenticate and translate native protocol data before using this interface.
"""

import json
import chess
import browser_host

board = None
events = []
online = False
parser = None
reversed_board = False
last_fen = None
board_protocol = "chessnut"
chesslink_orientation = True


def emit(message):
    events.append(message)
    if len(events) > 100:
        del events[:-100]
    browser_host.web_event(json.dumps({"event": "BrowserBoardOutput", "message": message}))


class VirtualAgent:
    def __init__(self, queue):
        self.queue = queue

    def set_led(self, pos):
        squares = [chr(97 + x) + str(y + 1) for y, row in enumerate(pos) for x, v in enumerate(row) if v]
        if board_protocol == "chesslink":
            from types import SimpleNamespace
            from eboard.chesslink.chess_link import ChessLink

            packets = []
            fake = SimpleNamespace(
                connected=True, orientation=chesslink_orientation, trans=SimpleNamespace(write_mt=packets.append)
            )
            ChessLink.set_led(fake, pos, 0x20, 0x0F, 0xF0)
            emit({"type": "led", "squares": squares, "chesslink_packet": chesslink_frame(packets[0]).hex()})
        else:
            from eboard.chessnut.command import set_led_regular_chessnut

            emit(
                {
                    "type": "led",
                    "squares": squares,
                    "chessnut_packet": set_led_regular_chessnut(pos, reversed_board).hex(),
                }
            )

    def set_led_off(self):
        if board_protocol == "chesslink":
            emit({"type": "led", "squares": [], "chesslink_packet": chesslink_frame("X").hex()})
        else:
            from eboard.chessnut.command import set_led_off_regular_chessnut

            emit({"type": "led", "squares": [], "chessnut_packet": set_led_off_regular_chessnut().hex()})

    def auto_move(self, uci):
        emit({"type": "move-indication", "uci": uci})

    def request_battery_status(self):
        emit({"type": "battery-request"})

    def realtime_mode(self):
        emit({"type": "realtime-mode"})

    def quit(self):
        emit({"type": "disconnect-request"})


async def connect(self):
    global board
    board = self
    self.agent = VirtualAgent(self.appque)
    emit({"type": "virtual-transport-ready"})
    # Device stays disconnected until the virtual fixture announces online.


async def bridge_reconnect(self):
    # A browser transport owns reconnection. Do not start a second native scanner
    # or empty the incoming queue while the transport reconnects.
    while not self.connected:
        import asyncio

        await asyncio.sleep(0.2)


def install(protocol="chessnut"):
    global board_protocol
    board_protocol = protocol
    if protocol == "chesslink":
        from eboard.chesslink.board import ChessLinkBoard

        ChessLinkBoard._connect = connect
        ChessLinkBoard._reconnect = bridge_reconnect
    else:
        from eboard.chessnut.board import ChessnutBoard

        ChessnutBoard._connect = connect
        if protocol == "evo-wifi":
            ChessnutBoard._reconnect = bridge_reconnect


def chesslink_frame(text):
    from eboard.chesslink import chess_link_protocol as clp

    return bytes(clp.add_odd_par(c) for c in clp.add_block_crc(text))


def chesslink_read(data):
    global chesslink_orientation
    from types import SimpleNamespace
    from eboard.chesslink import chess_link_protocol as clp
    from eboard.chesslink.chess_link import ChessLink

    if not data or any(b.bit_count() % 2 != 1 for b in data):
        raise ValueError("Invalid ChessLink parity")
    text = "".join(chr(b & 127) for b in data)
    if not clp.check_block_crc(text):
        raise ValueError("Invalid ChessLink CRC")
    if text[0] in ("l", "x") and len(text) == 3:
        return
    if text[0] != "s" or len(text) != 67:
        raise ValueError("Unsupported ChessLink response")
    figrep = {"int": [1, 2, 3, 4, 5, 6, 0, -1, -2, -3, -4, -5, -6], "ascii": "PNBRQK.pnbrqk"}
    rp = text[1:65]
    if any(c not in figrep["ascii"] for c in rp):
        raise ValueError("Invalid ChessLink piece")
    pos = [[figrep["int"][figrep["ascii"].index(rp[7 - x + y * 8])] for x in range(8)] for y in range(8)]
    fake = SimpleNamespace(figrep=figrep)
    fen = ChessLink.position_to_fen(fake, pos).split()[0]
    if fen == "RNBKQBNR/PPPPPPPP/8/8/8/8/pppppppp/rnbkqbnr":
        chesslink_orientation = False
    elif fen == chess.STARTING_BOARD_FEN:
        chesslink_orientation = True
    if not chesslink_orientation:
        pos = [list(reversed(row)) for row in reversed(pos)]
    update_fen(ChessLink.position_to_fen(fake, pos).split()[0])


def update_fen(fen):
    global last_fen
    if not online:
        raise RuntimeError("Board is offline")
    if not isinstance(fen, str) or len(fen) > 95 or " " in fen:
        raise ValueError("Invalid board FEN")
    b = chess.Board(None)
    b.set_board_fen(fen)
    canonical = b.board_fen()
    if canonical != last_fen:
        last_fen = canonical
        board.appque.put({"cmd": "raw_board_position", "fen": canonical})


def battery_update(percent, status="DISCHARGING"):
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("Invalid battery")
    if status not in ("DISCHARGING", "CHARGING", "LOW", "EXHAUSTED"):
        raise ValueError("Invalid battery status")
    board.appque.put({"cmd": "battery", "message": status + " " + str(percent)})


def new_parser():
    from eboard.chessnut.parser import Parser, ParserCallback

    class CB(ParserCallback):
        def board_update(self, fen):
            update_fen(fen)

        def battery(self, percent, status):
            battery_update(percent, status.name)

        def reversed(self, value):
            global reversed_board
            reversed_board = bool(value)

        def board_type(self, btype):
            pass

    return Parser(CB())


async def receive(message_json):
    global online, parser, last_fen, reversed_board
    if board is None:
        raise RuntimeError("Browser board transport is not active")
    if not isinstance(message_json, str) or len(message_json) > 4096:
        raise ValueError("Invalid transport message")
    payload = json.loads(message_json)
    if not isinstance(payload, dict):
        raise ValueError("Invalid transport message")
    kind = payload.get("type")
    if kind == "state":
        state = payload.get("state")
        if state not in ("online", "offline"):
            raise ValueError("Invalid state")
        new_online = state == "online"
        if new_online != online:
            online = new_online
            last_fen = None
            parser = new_parser() if online else None
            reversed_board = False
            board.appque.put(
                {
                    "cmd": "agent_state",
                    "state": state,
                    "message": (
                        (
                            "Millennium ChessLink bridge (test)"
                            if board_protocol == "chesslink"
                            else ("Chessnut Evo WLAN" if board_protocol == "evo-wifi" else "Chessnut bridge (test)")
                        )
                        if online
                        else "Board bridge disconnected"
                    ),
                }
            )
    elif kind == "fen":
        update_fen(payload.get("fen", ""))
    elif kind == "battery":
        if not online:
            raise RuntimeError("Board is offline")
        battery_update(payload.get("percent"), payload.get("status", "DISCHARGING"))
    elif kind == "chesslink-packet":
        if not online or board_protocol != "chesslink":
            raise RuntimeError("ChessLink bridge not connected")
        raw = payload.get("hex", "")
        if not isinstance(raw, str) or len(raw) > 134:
            raise ValueError("Invalid ChessLink packet")
        chesslink_read(bytes.fromhex(raw))
    elif kind == "chessnut-packet":
        if not online or board_protocol != "chessnut":
            raise RuntimeError("Chessnut bridge not connected")
        raw = payload.get("hex", "")
        if not isinstance(raw, str) or len(raw) > 76:
            raise ValueError("Invalid packet")
        data = bytes.fromhex(raw)
        allowed = {(0x01, 0x24): 38, (0x2A, 0x02): 4, (0x32, 0x01): 3}
        if allowed.get(tuple(data[:2])) != len(data):
            raise ValueError("Unsupported or truncated Chessnut packet")
        if data[:2] == b"\x01\x24" and any((v >> 4) > 12 or (v & 15) > 12 for v in data[2:34]):
            raise ValueError("Invalid Chessnut piece code")
        if data[:2] == b"\x2a\x02" and (data[2] > 100 or data[3] not in (0, 1)):
            raise ValueError("Invalid Chessnut battery")
        parser.parse(bytearray(data))
    else:
        raise ValueError("Unsupported browser transport message")
    return True


def snapshot():
    return {"configured": board is not None, "connected": bool(board and board.connected), "outgoing": events[-50:]}
