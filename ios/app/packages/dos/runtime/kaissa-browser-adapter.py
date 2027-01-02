# Original source SHA256 161e758a1eda0f4b1c62795c3ee18ac18f6fcccaa6722698f9e4282e21c766b8
# Generated asynchronous adaptation; no original game assets included.
import asyncio, base64, time  # noqa: E401
from functools import partial
from js import kaissaRPC, kaissaStopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await kaissaRPC("frame")
        return bytes(r.ppm.to_py())

    async def key(self, key, *, alt=False, hold=None):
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
        await kaissaRPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.05)))

    async def write_position(self, data):
        await kaissaRPC("write", base64.b64encode(data).decode())

    async def close(self):
        await kaissaRPC("quit")


class AsyncStop:
    def is_set(self):
        return bool(kaissaStopRequested())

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


"""Drive the 1990 Kaissa 1.10 DOS edition from the LONDON directory."""

import hashlib  # noqa: E402
import time  # noqa: E402, F811

import chess  # noqa: E402

PROGRAM = ("CHESS", "KAISSA", "LONDON")
RELEASE = "61e00ab72562fc17427f5ad9ea0ed8e58502092c31bf2b517edf7344fbb1c8c3"
POSITION_FILE = "UCI"
TURQUOISE = b"\x00\xaa\xaa"
WHITE = b"\xff\xff\xff"
BLACK = b"\xaa\x55\x00"
MENUS = {"s": (96, (39, 55, 71, 87, 103)), "p": (184, (39, 55, 71, 87, 103))}


def position_file(board):
    """Serialize Kaissa's two piece lists, side, castle masks and ep square."""
    lines = []
    for color, prefix in ((chess.WHITE, "w:"), (chess.BLACK, "b:")):
        pieces = []
        for symbol in "KQRBN":
            for square in board.pieces(chess.PIECE_SYMBOLS.index(symbol.lower()), color):
                pieces.append(symbol + chess.square_name(square))
        pawn_squares = sorted(board.pieces(chess.PAWN, color), key=chess.square_file)
        pawns = [chess.square_name(square) for square in pawn_squares]
        if pawns:
            pieces.append("P" + ",".join(pawns))
        lines.append(prefix + ",".join(pieces) + ".")
    lines.append("0" if board.turn == chess.WHITE else "1")
    for color in (chess.WHITE, chess.BLACK):
        castle = 8 if board.has_queenside_castling_rights(color) else 0
        castle |= 4 if board.has_kingside_castling_rights(color) else 0
        lines.append(str(castle))
    lines.append(str(board.ep_square if board.ep_square is not None else -1))
    return "\r\n".join(lines).encode("ascii")


def prepare_game(folder, source):
    if hashlib.sha256((source / "KAISSA.EXE").read_bytes()).hexdigest() != RELEASE:
        raise RuntimeError("Kaissa needs the DOS 1.10 edition from the LONDON directory.")
    (folder / POSITION_FILE).write_bytes(position_file(chess.Board()))


def square_center(square):
    return 44 + 40 * chess.square_file(square), 64 + 32 * (7 - chess.square_rank(square))


def sprite(frame, square):
    x, y = square_center(square)
    return bytes(
        1 if (pixel := frame[i : i + 3]) == WHITE else 2 if pixel == BLACK else 0  # noqa: E203
        for row in range(y - 10, y + 10)
        for i in range((row * 640 + x - 4) * 3, (row * 640 + x + 5) * 3, 3)
    )


class Kaissa:
    def __init__(self, disk, *, visible, cycles, fullscreen):
        self.vm = BrowserDosbox()
        self.board = chess.Board()
        self.color = None
        self.templates = None
        self.last_request = self.last_move = None

    async def close(self):
        await self.vm.close()

    async def _frame(self):
        header = (await self.vm.screenshot(timeout=4)).split(b"\n", 3)
        if header[:3] == [b"P6", b"640 400", b"255"] and len(header[3]) == 640 * 400 * 3:
            return header[3]
        return b""

    @staticmethod
    def _pixel(frame, x, y):
        index = (640 * y + x) * 3
        return frame[index : index + 3]  # noqa: E203

    async def _wait(self, check, stop, seconds, message):
        expires = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < expires:
            if answer := await check():
                return answer
            await stop.wait(0.15)
        if not stop.is_set():
            raise RuntimeError(message)
        return None

    async def _opening_templates(self):
        frame = await self._frame()
        if not frame:
            return None
        symbols = {sprite(frame, square): self.board.piece_at(square) for square in chess.SQUARES}
        expected = set(self.board.piece_map().values()) | {None}
        if len(symbols) == 13 and set(symbols.values()) == expected and symbols.get(bytes(180), -1) is None:
            return symbols
        return None

    async def _initialize(self, stop):
        for _ in range(12):
            if stop.is_set():
                return
            if templates := await self._opening_templates():
                self.templates = templates
                return
            await self.vm.key("escape")
            await stop.wait(0.7)
        if not stop.is_set():
            raise RuntimeError("Kaissa did not reach its original chessboard.")

    async def _seen_matches(self, expected):
        return (await self._seen()) == expected

    async def _seen(self):
        frame = await self._frame()
        if not frame:
            return None
        board = chess.Board.empty()
        for square in chess.SQUARES:
            pixels = sprite(frame, square)
            if pixels not in self.templates:
                return None
            board.set_piece_at(square, self.templates[pixels])
        return board.board_fen()

    async def _choose(self, menu, index, stop):
        x, lines = MENUS[menu]
        await self.vm.key(menu, alt=True)

        async def selected():
            frame = await self._frame()
            return next((row + 1 for row, y in enumerate(lines) if self._pixel(frame, x, y) == TURQUOISE), None)

        current = await self._wait(selected, stop, 4, "Kaissa did not open its menu.")
        if current is None:
            return
        steps = index + 1 - current
        for _ in range(abs(steps)):
            await self.vm.key("down" if steps > 0 else "up")

        async def expected_menu():
            return (await selected()) == index + 1

        if await self._wait(expected_menu, stop, 4, "Kaissa did not select its menu command."):
            await self.vm.key("enter")

    async def _load(self, board, stop):
        await self._choose("p", 3, stop)
        if stop.is_set():
            return
        # This release keeps the active UI turn when loading a position.
        # Establish it in Verify moves before applying the position file.
        await self._choose("s", 0, stop)
        if stop.is_set():
            return
        frame = await self._frame()
        if self._pixel(frame, 96, 39) == TURQUOISE:
            await self.vm.key("escape")
        opening = chess.Board()
        if not await self._wait(
            partial(self._seen_matches, opening.board_fen()),
            stop,
            5,
            "Kaissa did not reset its board for position setup.",
        ):
            return
        moves = ("a2a3", "a7a6") if board.turn == chess.WHITE else ("a2a3",)
        for uci in moves:
            move = opening.push_uci(uci)
            await self._send_move(move, stop)
            if not await self._wait(
                partial(self._seen_matches, opening.board_fen()),
                stop,
                5,
                "Kaissa could not set the active color for position setup.",
            ):
                return
        await self.vm.write_position(position_file(board))
        await self._choose("s", 3, stop)
        if await stop.wait(0.25):
            return
        for char in POSITION_FILE.lower():
            await self.vm.key(char)
        await self.vm.key("enter")
        if await stop.wait(0.35):
            return
        frame = await self._frame()
        if self._pixel(frame, 96, 87) == TURQUOISE:
            await self.vm.key("escape")
        if await self._wait(
            partial(self._seen_matches, board.board_fen()), stop, 5, "Kaissa did not load the requested position."
        ):
            self.board = board.copy()

    async def _cursor(self):
        frame = await self._frame()
        for square in chess.SQUARES:
            x, y = square_center(square)
            if self._pixel(frame, x - 17, y) == WHITE and self._pixel(frame, x - 15, y) == WHITE:
                # The wait helper uses truthiness, but a1 has square index 0.
                return square + 1
        return None

    async def _move_cursor(self, current, target, stop):
        dx = chess.square_file(target) - chess.square_file(current)
        dy = chess.square_rank(target) - chess.square_rank(current)
        for count, key in ((abs(dx), "right" if dx > 0 else "left"), (abs(dy), "up" if dy > 0 else "down")):
            for _ in range(count):
                if stop.is_set():
                    return
                await self.vm.key(key)

    async def _send_move(self, move, stop):
        cursor = await self._wait(self._cursor, stop, 5, "Kaissa's keyboard cursor did not appear.")
        if cursor is None:
            return
        await self._move_cursor(cursor - 1, move.from_square, stop)
        if stop.is_set():
            return
        await self.vm.key("enter")
        await self._move_cursor(move.from_square, move.to_square, stop)
        if stop.is_set():
            return
        await self.vm.key("enter")
        if move.promotion and not await stop.wait(0.32):
            # The original piece-choice window reads the indicated letter.
            await self.vm.key({chess.QUEEN: "q", chess.ROOK: "r", chess.BISHOP: "b", chess.KNIGHT: "n"}[move.promotion])

    async def play(self, position, stop):
        if position.is_game_over():
            return None
        request = position_key(position)
        if request == self.last_request:
            return self.last_move
        if self.templates is None:
            await self._initialize(stop)
        if stop.is_set():
            return None

        current = position_key(self.board)
        incoming = next_move(self.board, request) if current != request else None
        rebuild = (current != request and incoming is None) or (self.color is not None and self.color != position.turn)
        if rebuild:
            await self._load(position, stop)
            incoming = None
        if stop.is_set():
            return None
        if self.color is None or rebuild:
            await self._choose("p", 2 if position.turn == chess.WHITE else 1, stop)
            self.color = position.turn
        if incoming and not stop.is_set():
            await self._send_move(incoming, stop)

        candidates = legal_results(position)
        stable = StableMove()

        async def observe():
            return stable.observe(candidates.get(await self._seen()))

        answer = await self._wait(observe, stop, 115, "Kaissa did not make a legal move on its original board.")
        if answer:
            self.board = position.copy()
            self.board.push(answer)
            self.last_request, self.last_move = request, answer
        return answer


class BrowserKaissaUci:
    def __init__(self):
        self.game = Kaissa(None, visible=True, cycles=12000, fullscreen=False)
        self.position = chess.Board()
        self.stop = AsyncStop()
        self.started = False

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        import json

        target = chess.Board(fen)
        history = json.loads(history_json)
        can_replay = root == chess.STARTING_FEN and len(history) <= 200
        if reset or can_replay:
            # Restart a real DOS VM and replay the explicitly canonical move history
            # in the original Verify Moves mode; no fabricated board or memory writes.
            await kaissaRPC("reset")
            self.game = Kaissa(None, visible=True, cycles=12000, fullscreen=False)
            self.started = False
            await self.game._initialize(self.stop)
            if not reset and history:
                board = chess.Board()
                await self.game._choose("p", 3, self.stop)
                for token in history:
                    move = board.parse_uci(token)
                    await self.game._send_move(move, self.stop)
                    board.push(move)
                    if not await self.game._wait(
                        partial(self.game._seen_matches, board.board_fen()),
                        self.stop,
                        6,
                        "Original DOS board did not replay the canonical legal move",
                    ):
                        raise RuntimeError("Canonical move replay interrupted")
                if board.fen() != target.fen():
                    raise RuntimeError("Canonical history and target FEN differ")
                self.game.board = board.copy()
        else:
            if self.game.templates is None:
                await self.game._initialize(self.stop)
            if self.game.board.fen() != target.fen():
                await self.game._load(target, self.stop)
        if self.game.board.fen() != target.fen() or await self.game._seen() != target.board_fen():
            raise RuntimeError("Original DOS board did not synchronize with requested FEN")
        self.position = target.copy()
        return self.game.board.fen()

    async def command(self, line):
        words = line.split()
        if not words:
            return ""
        if words[0] == "uci":
            return "id name Kaissa 1.10 (original DOS)\nid author JV ParaGraph\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if words[0] == "isready":
            return "readyok"
        if words[0] == "setoption":
            return ""
        if words[0] == "ucinewgame":
            if self.started:
                await kaissaRPC("reset")
                self.game = Kaissa(None, visible=True, cycles=12000, fullscreen=False)
            self.position = chess.Board()
            self.started = False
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
            self.started = True
            return "info pv " + m.uci() + "\nbestmove " + m.uci()
        if words[0] == "quit":
            await self.game.close()
            return ""
        return ""


engine = BrowserKaissaUci()
