# Async adaptation of local native Chessmaster 3000 adapter; original program not bundled.
import chess
import hashlib

# Fritz original source SHA256 10cf2960f9b96abffac29cd55f55104d0bac1ab084cd66b9c5153393a04c7ecf
# Original source SHA256 161e758a1eda0f4b1c62795c3ee18ac18f6fcccaa6722698f9e4282e21c766b8
# Generated asynchronous adaptation; no original game assets included.
import asyncio, base64, time  # noqa: E401, F401
from functools import partial  # noqa: F401
from js import chessmasterRPC, chessmasterStopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await chessmasterRPC("frame")
        return bytes(r.ppm.to_py())

    async def key(self, key, *, alt=False, hold=None, ctrl=False):
        code = {
            "enter": 257,
            "escape": 256,
            "space": 32,
            "tab": 258,
            "right": 262,
            "left": 263,
            "down": 264,
            "up": 265,
            "previous": 91,
            "delete": 261,
        }.get(key)
        if code is None:
            code = ord(key.upper())
        await chessmasterRPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.05)), ctrl)

    async def send(self, cmd):
        k, x, y = cmd.split()
        assert k == "m"
        await chessmasterRPC("mouse", int(x), int(y))

    async def click(self, x, y, *, settle=0.10, hold=0.12, right=False):
        await chessmasterRPC("click", x, y, right, int(settle * 1000), int(hold * 1000))

    async def reset(self):
        await chessmasterRPC("reset")

    async def close(self):
        await chessmasterRPC("quit")


class AsyncStop:
    def is_set(self):
        return bool(chessmasterStopRequested())

    async def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            await asyncio.sleep(min(0.025, max(0, end - time.monotonic())))
        return self.is_set()


"""Position matching and stable recognition of emulated moves."""

import time  # noqa: E402, F811


def position_key(board):
    return tuple(board.fen().split()[:4])


def next_move(board, target):
    for move in board.legal_moves:
        board.push(move)
        match = position_key(board) == target
        board.pop()
        if match:
            return move
    return None


class StableMove:
    """Accept a legal move after its display has stayed unchanged for half a second."""

    def __init__(self):
        self.candidate = None
        self.since = 0.0

    def observe(self, candidate):
        now = time.monotonic()
        if candidate != self.candidate:
            self.candidate, self.since = candidate, now
        if candidate is not None and now - self.since >= 0.5:
            return candidate
        return None


def layout(board):
    return board.board_fen()


def legal_results(board):
    matches = {}
    for move in list(board.legal_moves):
        board.push(move)
        matches[layout(board)] = move
        board.pop()
    return matches


def parse_position(words):
    if not words:
        raise ValueError("Missing position.")
    if words[0] == "startpos":
        board, rest = chess.Board(), words[1:]
    elif words[0] == "fen" and len(words) >= 7:
        board, rest = chess.Board(" ".join(words[1:7])), words[7:]
        if not board.is_valid():
            raise ValueError("Invalid standard chess position.")
    else:
        raise ValueError("Expected startpos or a complete FEN.")
    if rest:
        if rest[0] != "moves":
            raise ValueError("Expected moves after the supplied position.")
        for token in rest[1:]:
            move = board.parse_uci(token)
            if not move:
                raise ValueError("Null moves are unsupported.")
            board.push(move)
    return board


PROGRAM = ("CHESS", "CMASTER", "V3000")
RELEASE = "baf539e2f37ec02dddd921eeea7ae30ef1ff8706363690938ae419916a066557"

# 3×6 glyphs of the DOS clock font, with bit 0 at the left of each row.
FILES = {
    (0, 7, 4, 7, 5, 7): "a",
    (1, 7, 5, 5, 5, 7): "b",
    (0, 7, 1, 1, 1, 7): "c",
    (4, 7, 5, 5, 5, 7): "d",
    (0, 7, 5, 7, 1, 7): "e",
    (2, 7, 2, 2, 2, 2): "f",
    (0, 7, 5, 5, 7, 4): "g",
    (1, 7, 5, 5, 5, 5): "h",
}
RANKS = {
    (2, 3, 2, 2, 2, 7): "1",
    (7, 4, 7, 1, 1, 7): "2",
    (7, 4, 6, 4, 4, 7): "3",
    (5, 5, 5, 7, 4, 4): "4",
    (7, 1, 7, 4, 4, 7): "5",
    (7, 1, 7, 5, 5, 7): "6",
    (7, 4, 4, 4, 4, 4): "7",
    (7, 5, 7, 5, 5, 7): "8",
}
PROMOTIONS = {
    (7, 5, 5, 5, 5, 11): "q",
    (7, 5, 5, 3, 5, 5): "r",
    (7, 5, 3, 5, 5, 7): "b",
    (9, 11, 15, 13, 9, 9): "n",
}
CLOCKS_2D = ((240, 32), (240, 93))
CLOCKS_3D = ((48, 23), (199, 23))


def glyph(ink, x, y, width=3):
    return tuple(sum(ink[(y + row) * 320 + x + column] << column for column in range(width)) for row in range(6))


def clock_moves(frame):
    if not frame:
        return set()
    # Both layouts use the same move font. The clock windows change position
    # when the user switches the board design.
    ink = frame.translate(bytes([1]) + bytes(255))
    observed = set()
    clocks = CLOCKS_3D if frame[49:56] == b"\xff" * 7 else CLOCKS_2D
    for left, top in clocks:
        for y in (top, top + 10):
            for x in range(left + 18, left + 37):
                first_file = FILES.get(glyph(ink, x, y))
                if not first_file:
                    continue
                first_rank = RANKS.get(glyph(ink, x + 4, y))
                last_file = FILES.get(glyph(ink, x + 12, y))
                last_rank = RANKS.get(glyph(ink, x + 16, y))
                if first_rank and last_file and last_rank:
                    move = first_file + first_rank + last_file + last_rank
                    if glyph(ink, x + 20, y) == (0, 7, 0, 7, 0, 0):
                        promotion = PROMOTIONS.get(glyph(ink, x + 24, y, width=4))
                        if promotion is None:
                            continue
                        move += promotion
                    start = 320 * y + x
                    # Keep the move-number pixels to distinguish a repeated move.
                    prefix = b"".join(ink[start + 320 * row - 12 : start + 320 * row] for row in range(6))
                    observed.add((prefix, move))
    return observed


class Chessmaster3000:
    def __init__(self, disk, *, visible, cycles, fullscreen, design, digitized):
        self.vm = BrowserDosbox()
        self.board = chess.Board()
        self.color = None
        self.invalid = False
        self.board_signatures = {}
        self.last_request = self.last_move = None

    async def close(self):
        await self.vm.close()

    async def _frame(self):
        header = (await self.vm.screenshot(timeout=4)).split(b"\n", 3)
        if header[:3] == [b"P6", b"320 200", b"255"] and len(header[3]) == 320 * 200 * 3:
            return header[3][::3]
        if header[:3] == [b"P6", b"640 400", b"255"] and len(header[3]) == 640 * 400 * 3:
            raw = header[3]
            return bytes(raw[(y * 2 * 640 + x * 2) * 3] for y in range(200) for x in range(320))
        return b""

    @staticmethod
    def _game_screen(frame):
        return bool(frame) and (frame[9 * 320 + 242 : 9 * 320 + 249] == b"\xff" * 7 or frame[49:56] == b"\xff" * 7)

    async def _wait(self, check, stop, seconds, message):
        expires = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < expires:
            if answer := await check():
                return answer
            await stop.wait(0.15)
        if not stop.is_set():
            raise RuntimeError(message)
        return None

    async def _start(self, color, stop):
        expires = time.monotonic() + 35
        while not stop.is_set() and time.monotonic() < expires:
            if self._game_screen(await self._frame()):
                await self.vm.send("m 8 42")
                await stop.wait(0.15)
                self.color = color
                await self._remember_board(stop)
                return
            await self.vm.key("enter")
            await stop.wait(0.9)
        if not stop.is_set():
            raise RuntimeError("Chessmaster did not reach its game screen.")

    async def _board_signature(self):
        frame = await self._frame()
        if not self._game_screen(frame):
            return None
        # All original 3D chess pieces and squares below the clocks; mouse
        # consistently parked in the empty grey corner above the board.
        # The original cursor changes hand/hourglass shape even when the
        # board is unchanged. Raw frame differential established its only
        # varying footprint at x=7..18, y=44..52; exclude the empty grey
        # margin x<20, y<55, never a chess square or piece.
        board = bytearray(frame[44 * 320 :])
        for y in range(44, 55):
            board[(y - 44) * 320 : (y - 44) * 320 + 20] = bytes(20)
        return hashlib.sha256(board).digest()

    async def _remember_board(self, stop):
        await self.vm.send("m 8 42")
        prior = None

        async def stable():
            nonlocal prior
            now = await self._board_signature()
            if now is not None and prior == now:
                return now
            prior = now

        signature = await self._wait(stable, stop, 5, "Original Chessmaster board did not settle")
        if signature is None:
            raise RuntimeError("Original Chessmaster board observation interrupted")
        self.board_signatures[self.board.fen()] = signature

    async def takeback(self, target, history, root, stop):
        previous = [m.uci() for m in self.board.move_stack]
        if (
            self.invalid
            or root != chess.STARTING_FEN
            or len(history) >= len(previous)
            or previous[: len(history)] != history
        ):
            raise RuntimeError("Chessmaster rewind requires an exact observed history prefix")
        check = chess.Board(root)
        for move in history:
            check.push_uci(move)
        signature = self.board_signatures.get(target.fen())
        if check.fen() != target.fen() or signature is None:
            raise RuntimeError("Original Chessmaster target board was not observed; rewind not attempted")
        self.invalid = True
        # Genuine Actions > Takeback > Last Move shortcut, observed in the
        # original DOS UI. Exactly one original ply per invocation.
        current = self.board.copy()
        for _ in range(len(previous) - len(history)):
            if stop.is_set():
                raise RuntimeError("Original Chessmaster rewind interrupted")
            before = clock_moves(await self._frame())
            removed = current.pop().uci()
            candidates = {item for item in before if item[1] == removed}
            if not candidates:
                raise RuntimeError("Original Chessmaster last move clock entry not observed before rewind")
            await self.vm.key("t", alt=True, hold=0.10)
            # Original GUI animates every undo; sending the next keystroke
            # before its clock text settles can silently drop it.
            stable = 0

            async def rewound_clock():
                nonlocal stable
                now = clock_moves(await self._frame())
                matched = bool(candidates - now)
                stable = stable + 1 if matched else 0
                return stable >= 2

            if not await self._wait(rewound_clock, stop, 5, "Original Chessmaster Takeback clock entry did not rewind"):
                raise RuntimeError("Original Chessmaster Takeback interrupted")
            await stop.wait(0.8)
        await self.vm.send("m 8 42")
        stable = 0

        async def observed():
            nonlocal stable
            stable = stable + 1 if await self._board_signature() == signature else 0
            return stable >= 2

        if not await self._wait(observed, stop, 8, "Original Chessmaster Takeback did not match observed target board"):
            raise RuntimeError("Original Chessmaster Takeback interrupted")
        self.board = check
        self.last_request = self.last_move = None
        self.invalid = False
        return self.board.fen()

    async def _send_move(self, move, stop):
        for char in move.uci()[:4]:
            if stop.is_set():
                return
            await self.vm.key(char)
        if move.promotion:

            async def promotion_dialog():
                frame = await self._frame()
                return frame[49 * 320 + 121 : 49 * 320 + 126] == b"\x30" * 5

            if not await self._wait(promotion_dialog, stop, 6, "Chessmaster did not open its promotion dialog."):
                return
            choices = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)
            for _ in range(choices.index(move.promotion) + 1):
                await self.vm.key("tab")
            await self.vm.key("space")
            await self.vm.key("enter")

    async def play(self, position, stop):
        if self.invalid:
            raise RuntimeError("Original Chessmaster guest requires New Game after interrupted rewind")
        if position.is_game_over():
            return None
        target = position_key(position)
        if target == self.last_request:
            return self.last_move
        incoming = next_move(self.board, target) if target != position_key(self.board) else None
        if incoming is None and target != position_key(self.board):
            raise RuntimeError("Chessmaster needs the initial position or one move from its current board.")
        starting = self.color is None
        if starting:
            await self._start(position.turn, stop)
        if stop.is_set():
            return None
        if position.turn != self.color:
            raise RuntimeError("Chessmaster was asked to move for the other side of the current game.")

        before = clock_moves(await self._frame())
        if starting and self.color == chess.WHITE:
            await self.vm.key("g", alt=True)
        if incoming:
            await self._send_move(incoming, stop)
        elif not starting:
            raise RuntimeError("Chessmaster is waiting for the opponent's next move.")

        candidates = {move.uci(): move for move in position.legal_moves}

        stable = StableMove()

        async def response():
            moves = clock_moves(await self._frame()) - before
            candidate = next((candidates[move] for _, move in moves if move in candidates), None)
            return stable.observe(candidate)

        answer = await self._wait(response, stop, 150, "Chessmaster did not report a legal move in its clock window.")
        if answer:
            self.board = position.copy()
            self.board.push(answer)
            await self._remember_board(stop)
            self.last_request, self.last_move = target, answer
        return answer


class BrowserChessmasterUci:
    def __init__(self):
        self.game = Chessmaster3000(None, visible=True, cycles=12000, fullscreen=False, design="3D", digitized=True)
        self.position = chess.Board()
        self.stop = AsyncStop()

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        target = chess.Board(fen)
        if target.fen() == self.game.board.fen() and not reset:
            return target.fen()
        if target.fen() != chess.STARTING_FEN:
            import json

            result = await self.game.takeback(target, json.loads(history_json), root, self.stop)
            self.position = self.game.board.copy()
            return result
        await self.game.vm.reset()
        self.game = Chessmaster3000(None, visible=True, cycles=12000, fullscreen=False, design="3D", digitized=True)
        # Observe actual original game UI before reporting reset. Preserve undecided side.
        await self.game._start(chess.BLACK, self.stop)
        self.game.color = None
        self.position = target.copy()
        return target.fen()

    async def command(self, line):
        words = line.split()
        if not words:
            return ""
        if words[0] == "uci":
            return "id name Chessmaster 3000 (original DOS)\nid author The Software Toolworks\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if words[0] == "isready":
            return "readyok"
        if words[0] == "setoption":
            return ""
        if words[0] == "ucinewgame":
            if self.game.color is not None:
                await self.sync(chess.STARTING_FEN, True)
            self.position = chess.Board()
            return ""
        if words[0] == "position":
            self.position = parse_position(words[1:])
            return ""
        if words[0] == "go":
            if "infinite" in words or "ponder" in words:
                raise RuntimeError("Original DOS engine does not support non-mutating infinite analysis")
            m = await self.game.play(self.position, self.stop)
            if m is None:
                raise RuntimeError("No legal guest reply; no substitute move")
            assert m in self.position.legal_moves
            return "info pv " + m.uci() + "\nbestmove " + m.uci()
        if words[0] == "quit":
            await self.game.close()
            return ""
        return ""


engine = BrowserChessmasterUci()

# Black spaces complex slice bounds.
# pylama:ignore=E203
