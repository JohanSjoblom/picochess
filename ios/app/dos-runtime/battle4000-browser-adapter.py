# Async port of the user's existing exact native DOS Battle Chess 4000 adapter.
# Original guest computes all replies. Board and pointer are fixed read-only guest data.
import asyncio, time, json  # noqa: E401
from functools import partial
import chess
from js import battle4000RPC, battle4000StopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await battle4000RPC("frame")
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
        }.get(key)
        if code is None:
            code = ord(key.upper())
        await battle4000RPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.10)))

    async def read_battle_board(self):
        r = await battle4000RPC("board")
        b = bytes(r.raw.to_py())
        return b[4:68] if len(b) == 74 and b[0] else b""

    async def read_battle_pointer(self):
        r = await battle4000RPC("board")
        b = bytes(r.raw.to_py())
        return (
            tuple(int.from_bytes(b[i : i + 2], "little") for i in (68, 70, 72))  # noqa: E203
            if len(b) == 74 and b[0]
            else (65535, 0, 0)
        )

    async def click(self, x, y, *, settle=0.15, hold=0.35):
        await battle4000RPC("click", x, y, 1000 * settle, 1000 * hold)

    async def send(self, s):
        p = s.split()
        if p[0] != "m":
            raise RuntimeError("Unsupported browser pointer operation")
        await battle4000RPC("move", int(p[1]), int(p[2]))

    async def close(self):
        await battle4000RPC("quit")


class AsyncStop:
    def is_set(self):
        return bool(battle4000StopRequested())

    async def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            await asyncio.sleep(min(0.025, max(0, end - time.monotonic())))
        return self.is_set()


PIECES = {1: chess.BISHOP, 2: chess.KING, 3: chess.KNIGHT, 4: chess.PAWN, 5: chess.QUEEN, 6: chess.ROOK}
COLORS = {0x20: chess.BLACK, 0x40: chess.WHITE}


def layout(b):
    return b.board_fen()


def decode(raw):
    if len(raw) != 64:
        return None
    board = chess.Board.empty()
    try:
        for i, v in enumerate(raw):
            if v:
                board.set_piece_at(i ^ 56, chess.Piece(PIECES[v & 15], COLORS[v & 0x60]))
    except KeyError:
        return None
    return layout(board) if board.king(chess.WHITE) is not None and board.king(chess.BLACK) is not None else None


def legal_results(board):
    matches = {}
    for m in list(board.legal_moves):
        board.push(m)
        matches[layout(board)] = m
        board.pop()
    return matches


def position_key(board):
    return tuple(board.fen().split()[:4])


def next_move(board, target):
    for m in board.legal_moves:
        board.push(m)
        same = position_key(board) == target
        board.pop()
        if same:
            return m
    return None


def parse_position(words):
    if words and words[0] == "startpos":
        board, rest = chess.Board(), words[1:]
    elif words and words[0] == "fen" and len(words) >= 7:
        board, rest = chess.Board(" ".join(words[1:7])), words[7:]
        if not board.is_valid():
            raise ValueError("Invalid chess FEN")
    else:
        raise ValueError("Missing standard chess position")
    if rest:
        if rest[0] != "moves":
            raise ValueError("Expected moves")
        for u in rest[1:]:
            board.push(board.parse_uci(u))
    return board


class Battle4000:
    name = "Battle Chess 4000"
    frame_size = (640, 480)
    board_rows = (110, 460)

    def __init__(self):
        self.vm = BrowserDosbox()
        self.board = chess.Board()
        self.color = None
        self.prepared = False
        self.last_request = self.last_move = None

    async def _seen(self):
        return decode(await self.vm.read_battle_board())

    async def _seen_matches(self, expected):
        return await self._seen() == expected

    async def _wait(self, check, stop, seconds, message):
        expires = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < expires:
            if answer := await check():
                return answer
            await stop.wait(0.15)
        if not stop.is_set():
            raise RuntimeError(message)
        return None

    async def _view(self):
        parts = (await self.vm.screenshot(timeout=3)).split(b"\n", 3)
        if parts[:3] != [b"P6", b"640 480", b"255"]:
            return None
        pixels = parts[3]

        def at(x, y):
            i = (640 * y + x) * 3
            return pixels[i : i + 3]  # noqa: E203

        if at(50, 100) == bytes.fromhex("7d3882"):
            return "compact" if at(300, 230) == bytes.fromhex("7d3882") else "flat"
        if at(380, 25) == bytes.fromhex("202020") and at(620, 420) == bytes.fromhex("202020"):
            return "animated"
        return None

    async def _set_view(self, target, stop):
        expires = time.monotonic() + 60
        while not stop.is_set() and time.monotonic() < expires:
            current = await self._view()
            if current == target:
                if await stop.wait(3.0) or await self._view() == target:
                    return
                continue
            if current:
                await self.vm.key("d", alt=True)
                await stop.wait(6.0)
            else:
                await stop.wait(0.18)
        if not stop.is_set():
            raise RuntimeError(f"Battle Chess 4000 did not reach {target} screen")

    async def _prepare_board(self, stop):
        deadline = time.monotonic() + 45
        while not stop.is_set() and await self._view() is None:
            if time.monotonic() >= deadline:
                raise RuntimeError("Battle Chess 4000 startup layout not found")
            await self.vm.key("enter")
            await stop.wait(1.6)
        if stop.is_set():
            return
        await self.vm.click(16, 15)
        if await stop.wait(1.15):
            return
        await self._set_view("animated", stop)
        await self._wait(
            partial(self._seen_matches, layout(self.board)), stop, 10, "Battle Chess 4000 starting board not found"
        )
        if stop.is_set():
            return
        if not await self._view_menu(stop):
            return
        if await self._view_checked(122, 111):
            await self.vm.click(175, 113)
            await self._wait(self._view_menu_closed, stop, 4, "Battle Chess 4000 did not accept View menu")
            if not await self._view_menu(stop):
                return
            if await self._view_checked(122, 111):
                raise RuntimeError("Could not disable automatic square selection")
        if not await self._view_checked(122, 147):
            await self.vm.click(150, 148, settle=0.25, hold=0.45)
            await self._wait(self._view_menu_closed, stop, 4, "Battle Chess did not accept Sound menu")
            if not await self._view_menu(stop):
                return
            if not await self._view_checked(122, 147):
                raise RuntimeError("Could not enable original Battle Chess 4000 sound")
        await self.vm.click(620, 25)
        await self._wait(self._view_menu_closed, stop, 4, "Could not close View menu")
        if stop.is_set():
            return
        if await self._view() != "animated":
            raise RuntimeError("Battle Chess changed board while configuring menu")
        self.prepared = True

    async def _start(self, color, stop):
        if not self.prepared:
            await self._prepare_board(stop)
        if stop.is_set():
            return
        self.color = color
        if color == chess.WHITE:
            await self.vm.key("s", alt=True)

    async def _view_menu(self, stop):
        for _ in range(3):
            if stop.is_set():
                return None
            await self._set_view("animated", stop)
            await self.vm.send("m 150 0")
            if await stop.wait(0.6):
                return None
            await self.vm.send("m 150 8")
            if await stop.wait(0.4):
                return None
            if await self._view_menu_visible():
                return True
            await self.vm.click(150, 8, settle=0.25, hold=0.45)
            if await stop.wait(1):
                return None
            if await self._view_menu_visible():
                return True
        raise RuntimeError("Battle Chess 4000 did not open View menu")

    async def _view_menu_visible(self):
        frame = (await self.vm.screenshot()).split(b"\n", 3)
        if frame[:3] != [b"P6", b"640 480", b"255"]:
            return False
        border = (640 * 60 + 109) * 3
        return frame[3][border : border + 6] == bytes.fromhex("454545511c61")  # noqa: E203

    async def _view_menu_closed(self):
        return not await self._view_menu_visible()

    async def _view_checked(self, x, y):
        parts = (await self.vm.screenshot()).split(b"\n", 3)
        if parts[:3] != [b"P6", b"640 480", b"255"]:
            raise RuntimeError("View menu is not visible")
        p = parts[3]
        i = (640 * y + x) * 3
        return p[i] > 190 and p[i + 1] > 170

    @staticmethod
    def _square_center(square):
        row = 7 - chess.square_rank(square)
        y = (151, 182, 217, 255, 296, 341, 391, 446)[row]
        span = (56, 58, 61, 64, 67, 70, 73, 78)[row]
        return round(320 + (chess.square_file(square) - 3.5) * span), y

    async def _aim(self, x, y, stop):
        # Browser frontend uses original 629x447 DOS mouse coordinate range.
        await self.vm.send(f"m {x} {y}")
        deadline = time.monotonic() + 1.0
        while not stop.is_set() and time.monotonic() < deadline:
            square, gx, gy = await self.vm.read_battle_pointer()
            if abs(gx - x) <= 3 and abs(gy - y) <= 3:
                return square, x, y
            await stop.wait(0.07)
        return None

    async def _select_source(self, square, stop):
        x, y = self._square_center(square)
        for dx, dy in (
            (0, 0),
            (22, 0),
            (-22, 0),
            (12, -9),
            (-12, -9),
            (12, 9),
            (-12, 9),
            (24, -9),
            (24, 9),
            (-24, -9),
            (-24, 9),
        ):
            if stop.is_set():
                return False
            aim = await self._aim(x + dx, min(y + dy, 447), stop)
            if aim is None or aim[0] != (square ^ 56):
                continue
            await self.vm.click(*aim[1:], settle=0.15, hold=0.35)
            parked = await self._aim(622, 240, stop)
            if parked is not None and parked[0] == (square ^ 56):
                return True
        return False

    async def _promote(self, piece, stop):
        if not await stop.wait(0.35):
            await self.vm.key({chess.QUEEN: "q", chess.ROOK: "r", chess.BISHOP: "b", chess.KNIGHT: "n"}[piece])

    async def _enter_move(self, move, stop):
        previous = layout(self.board)
        played = self.board.copy(stack=False)
        played.push(move)
        expected = set(legal_results(played)) | {layout(played)}
        x, y = self._square_center(move.to_square)
        targets = iter(((-18, 7), (0, 0), (18, 7), (-16, -8), (16, -8)))
        deadline = time.monotonic() + 55
        retry_at = 0.0
        while not stop.is_set() and time.monotonic() < deadline:
            observed = await self._seen()
            if observed in expected:
                self.board.push(move)
                return
            if observed != previous or time.monotonic() < retry_at:
                await stop.wait(0.15)
                continue
            parked = await self._aim(622, 240, stop)
            if parked is None or parked[0] != (move.from_square ^ 56):
                if not await self._select_source(move.from_square, stop):
                    continue
            offset = next(targets, None)
            if offset is None:
                break
            dx, dy = offset
            aim = await self._aim(x + dx, min(y + dy, 447), stop)
            if aim is None:
                continue
            await self.vm.click(*aim[1:], settle=0.15, hold=0.35)
            if move.promotion and not stop.is_set():
                await self._promote(move.promotion, stop)
            retry_at = time.monotonic() + 3
        if not stop.is_set():
            raise RuntimeError(f"Battle Chess 4000 did not accept {move.uci()}")

    async def _wait_animation(self, stop):
        previous = None
        still_since = time.monotonic()
        limit = still_since + 18
        while not stop.is_set() and time.monotonic() < limit:
            frame = (await self.vm.screenshot()).split(b"\n", 3)
            if frame[:3] != [b"P6", b"640 480", b"255"]:
                return
            image = frame[3][110 * 640 * 3 : 460 * 640 * 3]  # noqa: E203
            now = time.monotonic()
            if image != previous:
                previous, still_since = image, now
            elif now - still_since >= 0.45:
                return
            await stop.wait(0.13)

    async def play(self, position, stop):
        if position.is_game_over():
            return None
        request = position.fen()
        if request == self.last_request:
            return self.last_move
        target = position_key(position)
        incoming = None
        if target != position_key(self.board):
            incoming = next_move(self.board, target)
            if incoming is None:
                raise RuntimeError("Battle Chess 4000 requires canonical current history or one new move")
        if self.color is None:
            await self._start(position.turn, stop)
        if stop.is_set():
            return None
        if self.color != position.turn:
            raise RuntimeError("Battle Chess 4000 wrong side for current game")
        if incoming:
            await self._wait(
                partial(self._seen_matches, layout(self.board)), stop, 3, "Original board not on expected position"
            )
            if not stop.is_set():
                await self._wait_animation(stop)
            if not stop.is_set():
                await self._enter_move(incoming, stop)
        options = legal_results(self.board)

        async def observe():
            return options.get(await self._seen())

        answer = await self._wait(observe, stop, 125, "Battle Chess 4000 did not produce a legal move")
        if answer:
            self.board.push(answer)
            self.last_request, self.last_move = request, answer
        return answer


class BrowserBattle4000Uci:
    def __init__(self):
        self.game = Battle4000()
        self.position = chess.Board()
        self.stop = AsyncStop()
        self.started = False
        self.rewind_failed = False

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        target = chess.Board(fen)
        if (
            self.game.prepared
            and self.game.board.fen() == target.fen()
            and await self.game._seen() == target.board_fen()
        ):
            return target.fen()
        if target.fen() != chess.STARTING_FEN:
            if self.rewind_failed:
                raise RuntimeError("Original DOS history invalid; start a new game")
            if not self.game.prepared or not self.started:
                raise RuntimeError("No verified original DOS history")
            current = self.game.board.copy()
            history = json.loads(history_json)
            if (
                root != chess.STARTING_FEN
                or not isinstance(history, list)
                or len(history) >= len(current.move_stack)
                or history != [x.uci() for x in current.move_stack[: len(history)]]
                or (len(current.move_stack) - len(history)) % 2
            ):
                raise RuntimeError("Only verified complete-turn history rewind is supported")
            probe = current.copy()
            while len(probe.move_stack) > len(history):
                probe.pop()
            if probe.fen() != target.fen() or await self.game._seen() != current.board_fen():
                raise RuntimeError("Original history mismatch")
            self.rewind_failed = True
            while len(current.move_stack) > len(history):
                current.pop()
                await self.game._wait_animation(self.stop)
                if self.stop.is_set():
                    raise RuntimeError("Original DOS rewind cancelled")
                await self.game.vm.key("b", alt=True)
                await self.game._wait(
                    partial(self.game._seen_matches, current.board_fen()),
                    self.stop,
                    20,
                    "Original DOS Take back did not restore expected board",
                )
                await self.game._wait_animation(self.stop)
                if self.stop.is_set():
                    raise RuntimeError("Original DOS rewind cancelled")
                await self.stop.wait(0.8)
            self.game.board = current
            self.game.last_request = self.game.last_move = None
            self.position = target.copy()
            self.rewind_failed = False
            return target.fen()
        await battle4000RPC("reset")
        self.game = Battle4000()
        self.started = False
        self.rewind_failed = False
        await self.game._prepare_board(self.stop)
        if await self.game._seen() != target.board_fen():
            raise RuntimeError("Original DOS starting board not synchronized")
        self.position = target.copy()
        return target.fen()

    async def command(self, line):
        w = line.split()
        if not w:
            return ""
        if w[0] == "uci":
            return "id name Battle Chess 4000 (original DOS)\nid author Interplay Productions\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if w[0] == "isready":
            return "readyok"
        if w[0] == "setoption":
            return ""
        if w[0] == "ucinewgame":
            if self.started or self.game.board.move_stack:
                await battle4000RPC("reset")
                self.game = Battle4000()
            self.position = chess.Board()
            self.started = False
            self.rewind_failed = False
            if not self.game.prepared:
                await self.game._prepare_board(self.stop)
            return ""
        if w[0] == "position":
            self.position = parse_position(w[1:])
            return ""
        if w[0] == "go":
            if self.rewind_failed:
                raise RuntimeError("Original DOS history invalid; start a new game")
            if "infinite" in w or "ponder" in w:
                raise RuntimeError("Original DOS engine does not support non-mutating infinite analysis")
            req = self.position.copy()
            m = await self.game.play(req, self.stop)
            if m is None or m not in req.legal_moves:
                raise RuntimeError("No legal original DOS reply; no substitute move")
            self.started = True
            return "info pv " + m.uci() + "\nbestmove " + m.uci()
        if w[0] == "quit":
            await self.game.vm.close()
            return ""
        return ""


engine = BrowserBattle4000Uci()
