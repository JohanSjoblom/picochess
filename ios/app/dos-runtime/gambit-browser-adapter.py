# Original adapter SHA256 efdd56f6e00006093c3ed0df59b159cf99775decd0adffd2f6eeaf1ff6778cf2
import asyncio, time, chess, json  # noqa: E401, F401
from js import gambitRPC, gambitStopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await gambitRPC("frame")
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
        await gambitRPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.05)))

    async def click(self, x, y):
        await gambitRPC("click", x, y)

    async def send(self, cmd):
        if cmd == "r":
            await gambitRPC("mouse_sync")
            return
        a = cmd.split()
        if a[0] == "m":
            await gambitRPC("move", int(a[1]), int(a[2]))
            return
        raise RuntimeError("Unsupported original control " + cmd)


class AsyncStop:
    def is_set(self):
        return bool(gambitStopRequested())

    async def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            await asyncio.sleep(min(0.025, max(0, end - time.monotonic())))
        return self.is_set()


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


class GambitError(RuntimeError):
    pass


def masks(frame):
    header = frame.split(b"\n", 3)
    if len(header) != 4 or header[0] != b"P6" or header[2] != b"255":
        return None
    width, height = (int(value) for value in header[1].split())
    pixels = header[3]
    if width != 640 or height not in (400, 480) or len(pixels) != width * height * 3:
        return None
    squares = []
    for row in range(8):
        for file in range(8):
            shape = light = visible = 0
            x0 = 15 + file * 37
            for y in range(3, 27):
                start = ((145 + row * 30 + y) * height // 400 * width + x0) * 3
                for x in range(3, 34):
                    i = start + x * 3
                    red, green, blue = pixels[i : i + 3]  # noqa: E203
                    shape = shape << 1 | (red > blue + 16 and red > green + 10)
                    light = light << 1 | (red >= 175 and green >= 120 and (red > blue + 25))
                    visible = visible << 1 | ((red, green, blue) not in ((255, 255, 255), (12, 12, 20)))
            squares.append((shape, light, visible))
    return (height, squares)


SCREEN_SQUARES = tuple((chess.square(file, rank) for rank in reversed(range(8)) for file in range(8)))


def symbols(board):
    return tuple((piece.symbol() if (piece := board.piece_at(square)) else "." for square in SCREEN_SQUARES))


def distance(left, right):
    return ((left[0] ^ right[0]) & left[2]).bit_count() + ((left[1] ^ right[1]) & left[2]).bit_count()


class Gambit:

    def __init__(self, opponent="Gambit"):
        self.dosbox = BrowserDosbox()
        self.opponent = opponent
        self.board = chess.Board()
        self.templates = None
        self.height = 400
        self.last_request = None
        self.last_move = None
        self.engine_color = None
        self._intro_delay = 0.5

    async def _prepare_board(self, stop):
        # On slower Android WebView frames the initial key event can arrive
        # before the DOS guest accepts input. Retry only the recognized title.
        expires = time.monotonic() + 75
        intro_attempts = 0
        last_enter = 0.0
        intro_since = None
        while not stop.is_set() and time.monotonic() < expires:
            frame = await self.dosbox.screenshot(timeout=3)
            detected = masks(frame)
            if detected:
                self.height, squares = detected
                if all((shape.bit_count() >= 130 for shape, _, _ in squares[:16] + squares[48:])) and all(
                    (shape == 0 for shape, _, _ in squares[16:48])
                ):
                    self.templates = {}
                    for square, piece in zip(squares, symbols(self.board)):
                        self.templates.setdefault(piece, set()).add(square)
                    break
                if intro_attempts < 3 and sum((shape.bit_count() for shape, _, _ in squares[16:48])) > 2000:
                    now = time.monotonic()
                    if intro_since is None:
                        intro_since = now
                    if now - intro_since >= self._intro_delay and now - last_enter >= 2.0:
                        await self.dosbox.key("enter", hold=0.18)
                        intro_attempts += 1
                        last_enter = now
            await stop.wait(0.2)
        if self.templates is None:
            if stop.is_set():
                return
            raise GambitError("Gambit's starting board did not appear.")
        if not await stop.wait(0.2):
            await self.dosbox.send("r")

    async def _start(self, white, stop):
        if self.templates is None:
            await self._prepare_board(stop)
        if stop.is_set():
            return
        self.engine_color = chess.WHITE if white else chess.BLACK
        if white:
            await self.dosbox.key("w")
            await stop.wait(0.2)
        if self.opponent != "Gambit":
            await self._select_opponent(white, stop)

    async def _click(self, x, y):
        await self.dosbox.click(x, y * self.height // 400)

    async def _select_opponent(self, white, stop):
        offsets = {
            "Einstein": 158,
            "Marie Curie": 172,
            "Shakespeare": 185,
            "Picasso": 198,
            "Abe Lincoln": 210,
            "Thomas Edison": 224,
        }
        await self.dosbox.key("c")
        if await stop.wait(0.25):
            return
        await self._click(222 if white else 438, 113)
        if self.opponent == "Neanderthal":
            for y in [212] * 7 + [222] * 5 + [132]:
                if stop.is_set():
                    return
                await self._click(304, y)
            await self._click(166, 132)
        else:
            await self._click(170, offsets[self.opponent] - (13 if white else 0))
        await self._click(221, 305)
        await stop.wait(0.3)

    async def _read_board(self):
        frame = masks(await self.dosbox.screenshot())
        if not frame:
            return None
        self.height, squares = frame
        result = []
        for square in squares:
            matches = sorted(
                (
                    (min((distance(square, sample) for sample in templates)), name)
                    for name, templates in self.templates.items()
                )
            )
            (score, name), (second, _) = matches[:2]
            if score > 30 or second - score < 13:
                return None
            result.append(name)
        return tuple(result)

    async def _square(self, square):
        await self._click(33 + 37 * chess.square_file(square), 160 + 30 * (7 - chess.square_rank(square)))

    async def _send_move(self, move):
        await self._square(move.from_square)
        await self._square(move.to_square)
        await self.dosbox.send(f"m 335 {170 * self.height // 400}")
        if move.promotion:
            options = {chess.KNIGHT: 258, chess.BISHOP: 299, chess.ROOK: 342, chess.QUEEN: 383}
            expires = time.monotonic() + 2.5
            while time.monotonic() < expires:
                frame = await self.dosbox.screenshot()
                if self._pixel(frame, 227, 170) == self._pixel(frame, 416, 170) == (97, 97, 105) and self._pixel(
                    frame, 227, 179
                ) == (146, 146, 158):
                    await self._click(options[move.promotion], 211)
                    await self.dosbox.send(f"m 335 {170 * self.height // 400}")
                    return
                await asyncio.sleep(0.1)
            raise GambitError("Gambit's promotion dialog did not appear.")

    def _pixel(self, frame, x, y):
        rgb = frame.split(b"\n", 3)[3]
        offset = (y * self.height // 400 * 640 + x) * 3
        return tuple(rgb[offset : offset + 3])  # noqa: E203

    def _checked(self, frame, y):
        return sum(self._pixel(frame, 181, y)) < 50

    async def _setup(self, position, stop):
        if self.engine_color != position.turn:
            await self.dosbox.key("w")
            self.engine_color = position.turn
        await self.dosbox.key("e")
        await stop.wait(0.18)
        await self._click(344, 282)
        palette = (158, 177, 194, 212, 230, 249)
        for color in (chess.WHITE, chess.BLACK):
            for piece_type, y in enumerate(palette, 1):
                squares = position.pieces(piece_type, color)
                if squares:
                    await self._click(326 if color else 362, y)
                    for square in squares:
                        if stop.is_set():
                            return
                        await self._square(square)
        await self._click(344, 265)
        await stop.wait(0.18)
        frame = await self.dosbox.screenshot()
        await self._click(181, 133 if position.turn else 155)
        rights = [(color, side) for color in (chess.WHITE, chess.BLACK) for side in (True, False)]
        for y, (color, short) in zip((176, 197, 218, 239), rights):
            available = (
                position.has_kingside_castling_rights(color) if short else position.has_queenside_castling_rights(color)
            )
            if self._checked(frame, y) != available:
                await self._click(181, y)
        if position.has_legal_en_passant():
            await self._click(186, 263)
            for letter in chess.square_name(position.ep_square):
                await self.dosbox.key(letter)
        await self._click(212, 285)
        await self.dosbox.send(f"m 335 {170 * self.height // 400}")
        await self._wait_for_board(position, stop)
        self.board = position.copy()

    async def _wait_for_board(self, board, stop):
        expected = symbols(board)
        expires = time.monotonic() + 2.5
        while not stop.is_set() and time.monotonic() < expires:
            if await self._read_board() == expected:
                return
            await stop.wait(0.12)
        if not stop.is_set():
            raise GambitError("Gambit did not accept the requested position.")

    async def _rewind(self, position, stop):
        ancestor = self.board.copy()
        goal = position.fen()
        while ancestor.move_stack and ancestor.fen() != goal:
            ancestor.pop()
        if ancestor.fen() != goal:
            return False
        while self.board.fen() != goal and (not stop.is_set()):
            await self.dosbox.key("previous")
            self.board.pop()
            await self._wait_for_board(self.board, stop)
        return True

    async def _play_only_legal_move(self, move, stop):
        await self.dosbox.key("w")
        await self._send_move(move)
        result = self.board.copy()
        result.push(move)
        await self._wait_for_board(result, stop)
        if not stop.is_set():
            await self.dosbox.key("w")
        return result

    async def play(self, position, stop):
        request = position.fen()
        if request == self.last_request:
            return self.last_move
        target = position_key(position)
        current = position_key(self.board)
        move = next_move(self.board, target) if current != target else None
        starting = self.engine_color is None
        retry_move = None
        prior_layout = None
        if starting:
            await self._start(position.turn, stop)
        if stop.is_set():
            return None
        if position.is_game_over():
            return None
        if move is not None and self.engine_color == position.turn:
            if await self._read_board() != symbols(self.board):
                raise GambitError("The DOS board changed outside the UCI game.")
            prior_layout = symbols(self.board)
            retry_move = move
            await self._send_move(move)
            self.board.push(move)
        else:
            if current != target or self.engine_color != position.turn:
                if self.engine_color != position.turn or not await self._rewind(position, stop):
                    await self._setup(position, stop)
            if not stop.is_set():
                await self.dosbox.key("f")
        candidates = {}
        for move in self.board.legal_moves:
            self.board.push(move)
            candidates[symbols(self.board)] = move
            self.board.pop()
        entered_at = time.monotonic()
        expires = entered_at + 120
        unchanged_since = None
        retries = 0
        unreadable_since = None
        before = symbols(self.board)
        stable = StableMove()
        while not stop.is_set() and time.monotonic() < expires:
            observed = await self._read_board()
            if observed is None:
                now = time.monotonic()
                unreadable_since = unreadable_since or now
                if now - unreadable_since > 8:
                    raise GambitError("Gambit's board stayed obscured by a dialog or a changed layout.")
            else:
                unreadable_since = None
            if answer := stable.observe(candidates.get(observed)):
                self.board.push(answer)
                self.last_request, self.last_move = (request, answer)
                return answer
            # Only retry original human input on a fully recognized and
            # continuously unchanged PRE-move board. Never resend when the
            # user move or a legal opponent reply is already visible.
            if retry_move is not None and observed == prior_layout:
                now = time.monotonic()
                unchanged_since = unchanged_since or now
                if now - unchanged_since > 1.8:
                    if retries >= 2:
                        raise GambitError(
                            "Original Gambit did not accept the requested human move after verified retries."
                        )
                    # If the first square remained selected, click the originally
                    # intended destination once before repeating the pair. If it
                    # did not, the destination is empty or an opponent piece and
                    # cannot represent a separate legal move by our color.
                    await self._square(retry_move.to_square)
                    await self.dosbox.send(f"m 335 {170 * self.height // 400}")
                    await stop.wait(0.6)
                    if await self._read_board() == prior_layout:
                        await self._send_move(retry_move)
                    retries += 1
                    unchanged_since = None
            else:
                unchanged_since = None
            if len(candidates) == 1 and observed == before and (time.monotonic() - entered_at > 18):
                move = next(iter(candidates.values()))
                if self.board.is_en_passant(move):
                    self.board = await self._play_only_legal_move(move, stop)
                    if not stop.is_set():
                        self.last_request, self.last_move = (request, move)
                        return move
            await stop.wait(0.18)
        if stop.is_set():
            return None
        raise GambitError("Timed out waiting for a legal move on the DOS board.")


class BrowserGambitUci:
    def __init__(self):
        self.game = Gambit()
        self.position = chess.Board()
        self.stop = AsyncStop()
        self.started = False

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        target = chess.Board(fen)
        if reset:
            await gambitRPC("reset")
            self.game = Gambit()
            self.started = False
            await self.game._prepare_board(self.stop)
        elif self.game.board.fen() != target.fen():
            if self.game.templates is None:
                await self.game._prepare_board(self.stop)
            if not await self.game._rewind(target, self.stop):
                await self.game._setup(target, self.stop)
            self.game.last_request = None
            self.game.last_move = None
        if self.game.board.fen() != target.fen() or await self.game._read_board() != symbols(target):
            raise RuntimeError("Original DOS Gambit board did not synchronize")
        self.position = target.copy()
        return target.fen()

    async def command(self, line):
        words = line.split()
        if not words:
            return ""
        if words[0] == "uci":
            # Do not advertise a playable engine until the ORIGINAL DOS board is visible
            # and its initial squares have been recognized by the genuine adapter.
            if self.game.templates is None:
                await self.game._prepare_board(self.stop)
            if self.game.templates is None:
                raise GambitError("Original DOS board not ready")
            return "id name Kasparov Gambit 1.1 (original DOS)\nid author Heuristic Software / Electronic Arts\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if words[0] == "isready":
            return "readyok"
        if words[0] == "setoption":
            return ""
        if words[0] == "ucinewgame":
            if self.started:
                await gambitRPC("reset")
                self.game = Gambit()
            self.position = chess.Board()
            self.started = False
            if self.game.templates is None:
                await self.game._prepare_board(self.stop)
            if self.game.templates is None:
                raise GambitError("Original DOS board not ready")
            return ""
        if words[0] == "position":
            self.position = parse_position(words[1:])
            return ""
        if words[0] == "go":
            if "infinite" in words or "ponder" in words:
                raise RuntimeError("Original DOS Gambit cannot do non-mutating infinite analysis")
            m = await self.game.play(self.position, self.stop)
            if m is None:
                raise RuntimeError("No legal guest reply; no substitute move")
            assert m in self.position.legal_moves
            self.started = True
            return "info pv " + m.uci() + "\nbestmove " + m.uci()
        if words[0] == "quit":
            await gambitRPC("quit")
            return ""
        return ""


engine = BrowserGambitUci()
