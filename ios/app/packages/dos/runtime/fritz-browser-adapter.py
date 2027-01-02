# Fritz original source SHA256 10cf2960f9b96abffac29cd55f55104d0bac1ab084cd66b9c5153393a04c7ecf
# Original source SHA256 161e758a1eda0f4b1c62795c3ee18ac18f6fcccaa6722698f9e4282e21c766b8
# Generated asynchronous adaptation; no original game assets included.
import asyncio, base64, time  # noqa: E401, F401
from functools import partial  # noqa: F401
from js import fritzRPC, fritzStopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await fritzRPC("frame")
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
        await fritzRPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.05)), ctrl)

    async def send(self, cmd):
        k, x, y = cmd.split()
        assert k == "m"
        await fritzRPC("mouse", int(x), int(y))

    async def click(self, x, y, *, settle=0.10, hold=0.12, right=False):
        await fritzRPC("click", x, y, right, int(settle * 1000), int(hold * 1000))

    async def reset(self):
        await fritzRPC("reset")

    async def close(self):
        await fritzRPC("quit")


class AsyncStop:
    def is_set(self):
        return bool(fritzStopRequested())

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


"""Drive the monochrome VGA board of the English Fritz 1.00 release."""

import hashlib  # noqa: E402, F401
import time  # noqa: E402, F811

import chess  # noqa: E402

PROGRAM = ("CHESS", "FRITZ", "F100")
RELEASE = "a14daedfa2f641d5cb57c2090756e5d8192da4c12947ef6602eb0e01d6b473e4"
MOVE_TIMES = {"5 seconds": 91, "15 seconds": 119, "30 seconds": 133}
PALETTE = {chess.KING: 100, chess.QUEEN: 140, chess.KNIGHT: 180, chess.BISHOP: 220, chess.ROOK: 260, chess.PAWN: 300}


def square_center(square):
    return 36 + 40 * chess.square_file(square), 340 - 40 * chess.square_rank(square)


def square_pixels(pixels, square):
    x, y = square_center(square)
    return b"".join(pixels[row * 640 + x - 16 : row * 640 + x + 16] for row in range(y - 17, y + 15))


class Fritz:
    def __init__(self, disk, *, visible, cycles, fullscreen, move_time):
        self.vm = BrowserDosbox()
        self.move_time = move_time
        self.board = chess.Board()
        self.samples = None
        self.last_request = self.last_move = None

    async def close(self):
        await self.vm.close()

    async def _frame(self):
        header = (await self.vm.screenshot(timeout=4)).split(b"\n", 3)
        if header[:3] == [b"P6", b"640 480", b"255"] and len(header[3]) == 640 * 480 * 3:
            return header[3][::3]
        return b""

    @staticmethod
    def _pixel(pixels, x, y):
        return pixels[y * 640 + x]

    @classmethod
    def _main_screen(cls, pixels):
        return pixels and cls._pixel(pixels, 350, 23) == 0 and cls._pixel(pixels, 350, 24) == 255

    async def _park_mouse(self):
        await self.vm.send("m 605 370")

    async def _click(self, x, y, *, right=False):
        await self.vm.click(x, y, settle=0.10, hold=0.12, right=right)

    async def _wait(self, check, stop, seconds, message):
        expires = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < expires:
            if result := await check():
                return result
            await stop.wait(0.12)
        if not stop.is_set():
            raise RuntimeError(message)
        return None

    def _signature(self, pixels, square):
        values = square_pixels(pixels, square)
        return bytes(values[index] for index in self.sample_indices)

    async def _opening_samples(self):
        frame = await self._frame()
        if not self._main_screen(frame):
            return None
        # Use pixels that are white on both empty squares to ignore the dark-square hatching.
        self.sample_indices = tuple(
            index
            for index, (first, second) in enumerate(zip(square_pixels(frame, chess.A3), square_pixels(frame, chess.B3)))
            if first == second == 255
        )
        samples = {self._signature(frame, square): self.board.piece_at(square) for square in chess.SQUARES}
        if len(samples) == 13 and set(samples.values()) == set(self.board.piece_map().values()) | {None}:
            return samples
        await self._park_mouse()
        return None

    async def _initialize(self, stop):
        async def main_ready():
            return self._main_screen(await self._frame())

        if not await self._wait(main_ready, stop, 30, "Fritz did not reach its game screen."):
            return
        await self._park_mouse()
        self.samples = await self._wait(
            self._opening_samples, stop, 15, "Fritz's opening board did not match the original piece graphics."
        )
        if self.samples is None:
            return
        await self._click(296, 7)
        await self._click(308, MOVE_TIMES[self.move_time])
        await self._park_mouse()

    async def _seen(self):
        pixels = await self._frame()
        if not self._main_screen(pixels):
            return None
        # The yellow message box (for example after mate) covers part of the board.
        if pixels[137 * 640 + 94 : 137 * 640 + 545] == bytes(451):
            await self.vm.key("escape")
            return None
        board = chess.Board.empty()
        for square in chess.SQUARES:
            signature = self._signature(pixels, square)
            if signature not in self.samples:
                return None
            board.set_piece_at(square, self.samples[signature])
        return board.board_fen()

    @classmethod
    def _setup_dialog(cls, pixels):
        return pixels and cls._pixel(pixels, 188, 50) == 0 and cls._pixel(pixels, 452, 100) == 0

    async def _set_switch(self, x, y, enabled, stop):
        # Browser guest draws the modal in stages. Never click while an
        # old/intermediate frame is visible, and confirm the final click.
        last = None
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not stop.is_set():
            pixels = await self._frame()
            if not self._setup_dialog(pixels):
                await stop.wait(0.15)
                continue
            value = self._pixel(pixels, x + 5, y + 25)
            if value not in (85, 170):
                await stop.wait(0.15)
                continue
            if (value == 85) == enabled:
                return
            if value == last:
                await self._click(x + 52, y + 16)
                await self._park_mouse()
                await stop.wait(0.55)
                last = None
            else:
                last = value
                await stop.wait(0.18)
        if not stop.is_set():
            pixels = await self._frame()
            observed = self._pixel(pixels, x + 5, y + 25) if pixels else None
            raise RuntimeError(
                f"Fritz did not accept the requested position setting ({x},{y}), desired {enabled}, observed {observed}."
            )

    async def _set_position(self, board, stop):
        await self._click(211, 7)
        await self._click(225, 77)
        await self._park_mouse()

        async def editor_ready():
            pixels = await self._frame()
            return pixels and self._pixel(pixels, 340, 372) == 255 and not self._main_screen(pixels)

        if not await self._wait(editor_ready, stop, 5, "Fritz did not open its board editor."):
            return
        await self.vm.key("delete")
        for piece_type, y in PALETTE.items():
            whites = board.pieces(piece_type, chess.WHITE)
            blacks = board.pieces(piece_type, chess.BLACK)
            if not (whites or blacks):
                continue
            await self._click(436, y)
            for color, squares in ((chess.WHITE, whites), (chess.BLACK, blacks)):
                for square in squares:
                    if stop.is_set():
                        return
                    await self._click(*square_center(square), right=color == chess.BLACK)
        await self.vm.key("enter")

        async def setup_ready():
            return self._setup_dialog(await self._frame())

        if not await self._wait(setup_ready, stop, 5, "Fritz rejected the pieces in the board editor."):
            return
        if board.has_legal_en_passant():
            await self._click(406, 132)
            await self._park_mouse()
            if await stop.wait(0.25):
                return
            await self.vm.key(chess.FILE_NAMES[chess.square_file(board.ep_square)], hold=0.18)

            async def ep_file_entered():
                pixels = await self._frame()
                if not self._setup_dialog(pixels):
                    return False
                return any(0 < pixels[y * 640 + 404 : y * 640 + 412].count(0) < 8 for y in range(127, 136))

            if not await self._wait(ep_file_entered, stop, 4, "Fritz did not accept the en passant file."):
                return
        for color, y in ((chess.WHITE, 169), (chess.BLACK, 222)):
            await self._set_switch(198, y, board.has_queenside_castling_rights(color), stop)
            await self._set_switch(332, y, board.has_kingside_castling_rights(color), stop)
        await self._set_switch(258, 327, board.turn == chess.WHITE, stop)
        if stop.is_set():
            return
        await self._click(253, 397)
        await self._park_mouse()

        async def reconstructed():
            return await self._seen() == board.board_fen()

        await self._wait(reconstructed, stop, 6, "Fritz did not accept the reconstructed position.")
        self.board = board.copy()
        await stop.wait(0.25)

    async def _enter_move(self, move, stop):
        await self._click(*square_center(move.from_square))
        if await stop.wait(0.18):
            return
        await self._click(*square_center(move.to_square))
        await self._park_mouse()
        if move.promotion:

            async def promotion_dialog():
                pixels = await self._frame()
                return pixels and pixels[117 * 640 + 60 : 117 * 640 + 580] == bytes(520)

            if await self._wait(promotion_dialog, stop, 5, "Fritz did not open its promotion dialog."):
                choices = (chess.QUEEN, chess.KNIGHT, chess.BISHOP, chess.ROOK)
                for _ in range(choices.index(move.promotion)):
                    await self.vm.key("right")
                await self.vm.key("enter")

    async def play(self, position, stop):
        if position.is_game_over():
            return None
        request = position.fen()
        if request == self.last_request:
            return self.last_move
        if self.samples is None:
            await self._initialize(stop)
        if stop.is_set():
            return None

        target = position_key(position)
        incoming = next_move(self.board, target)
        if incoming is None and target != position_key(self.board):
            setup = position.copy()
            if setup.move_stack:
                incoming = setup.pop()
            await self._set_position(setup, stop)

        if stop.is_set():
            return None
        if incoming is None:
            await self.vm.key("space")
        else:
            await self._enter_move(incoming, stop)

        options = legal_results(position)
        stable = StableMove()

        # A double pawn move briefly draws a legal single-step position.
        async def observe():
            return stable.observe(options.get(await self._seen()))

        answer = await self._wait(observe, stop, 110, "Fritz did not return a legal move.")
        if answer:
            self.board = position.copy()
            self.board.push(answer)
            self.last_request, self.last_move = request, answer
        return answer


class BrowserFritzUci:
    def __init__(self):
        self.game = Fritz(None, visible=True, cycles=12000, fullscreen=False, move_time="5 seconds")
        self.position = chess.Board()
        self.stop = AsyncStop()
        self.started = False

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        import json

        target = chess.Board(fen)
        history = json.loads(history_json)
        # Original help documents the left arrow beside the chessboard as
        # Take Back. For normal history rewinds, drive it instead of rebuilding
        # pieces in the editor, and check each verified original board frame.
        previous = [m.uci() for m in self.game.board.move_stack]
        if self.game.samples is None:
            await self.game._initialize(self.stop)
        if reset and target.fen() == chess.STARTING_FEN:
            await self.game.vm.key("n", ctrl=True, hold=0.15)
            await self.game._park_mouse()

            async def initial_seen():
                return await self.game._seen() == chess.Board().board_fen()

            async def new_game_dialog():
                pixels = await self.game._frame()
                if not pixels:
                    return False
                # Exact modal geometry from the original visible Ctrl-N
                # "Really new game?" prompt. Confirm its Yes button only.
                return all(
                    self.game._pixel(pixels, x, y) == 85 for x, y in ((130, 130), (510, 130), (130, 225), (510, 225))
                ) and all(
                    self.game._pixel(pixels, x, y) == 0
                    for x, y in ((120, 124), (120, 230), (519, 130), (146, 190), (280, 190))
                )

            async def requested():
                if await new_game_dialog():
                    return "confirm"
                if await initial_seen():
                    return "start"

            request = await self.game._wait(
                requested, self.stop, 7, "Original Fritz did not open the New Game confirmation"
            )
            if request == "confirm":
                await self.game._click(186, 205)
                await self.game._park_mouse()
            if not await self.game._wait(
                initial_seen, self.stop, 7, "Original Fritz New Game did not restore the board"
            ):
                raise RuntimeError("Original Fritz New Game was interrupted")
            self.game.board = chess.Board()
        elif self.game.board.fen() != target.fen():
            if root == chess.STARTING_FEN and len(history) < len(previous) and previous[: len(history)] == history:
                while len(self.game.board.move_stack) > len(history):
                    next_board = self.game.board.copy()
                    next_board.pop()
                    await self.game._click(394, 205)
                    await self.game._park_mouse()

                    async def observed():
                        return await self.game._seen() == next_board.board_fen()

                    if not await self.game._wait(
                        observed, self.stop, 5, "Original Fritz Take Back arrow did not rewind the actual board"
                    ):
                        raise RuntimeError("Original Fritz Take Back was interrupted")
                    self.game.board = next_board
            else:
                await self.game._set_position(target, self.stop)
        self.game.last_request = self.game.last_move = None
        if reset:
            self.started = False
        if self.game.board.fen() != target.fen() or await self.game._seen() != target.board_fen():
            raise RuntimeError("Original DOS board did not synchronize with requested FEN")
        self.position = target.copy()
        return self.game.board.fen()

    async def command(self, line):
        words = line.split()
        if not words:
            return ""
        if words[0] == "uci":
            return "id name Fritz 1.00 (original DOS)\nid author Frans Morsch / ChessBase\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if words[0] == "isready":
            return "readyok"
        if words[0] == "setoption":
            return ""
        if words[0] == "ucinewgame":
            self.position = chess.Board()
            # Core monitor verifies actual original board setup. In direct UCI
            # play() the position comparison reconstructs if needed.
            self.game.last_request = self.game.last_move = None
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


engine = BrowserFritzUci()

# Black spaces complex slice bounds.
# pylama:ignore=E203
