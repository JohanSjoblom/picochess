# Async adaptation of existing native Battle Chess adapter and common helpers.
# common/battle.py SHA-256 177885fe8f3ec9250986d7b2385d9790ec818ad04ddc5b811d20f7c7bb6ae42e
# battle_1988/adapter.py SHA-256 695ef9a5e394eff94a4f3828c49c17e2946b7f5603aac9f7e062eb80f67907c6
# No chess engine or graphics asset is bundled here: the original DOS game computes every reply.
import asyncio, time, json  # noqa: E401
from functools import partial
import chess
from js import battle88RPC, battle88StopRequested


class BrowserDosbox:
    async def screenshot(self, timeout=4):
        r = await battle88RPC("frame")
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
        await battle88RPC("key", code, alt, 1000 * (hold if hold is not None else (0.07 if alt else 0.05)))

    async def read_battle_board(self):
        r = await battle88RPC("board")
        b = bytes(r.raw.to_py())
        return b[4:68] if len(b) == 70 and b[0] else b""

    async def read_battle_selection(self):
        r = await battle88RPC("board")
        b = bytes(r.raw.to_py())
        return int.from_bytes(b[68:70], "little") if len(b) == 70 and b[0] else 255

    async def click(self, x, y, *, settle=0.06, hold=0.08, right=False):
        await battle88RPC("click", x, y, 1000 * settle, 1000 * hold, right)

    async def send(self, cmd):
        parts = cmd.split()
        if parts[0] == "m":
            await battle88RPC("move", int(parts[1]), int(parts[2]))
        elif parts[0] == "b":
            await battle88RPC("button", bool(int(parts[1])), len(parts) > 4 and parts[-1] == "3")
        else:
            raise RuntimeError("Unsupported browser input")

    async def close(self):
        await battle88RPC("quit")


class AsyncStop:
    def is_set(self):
        return bool(battle88StopRequested())

    async def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set() and time.monotonic() < end:
            await asyncio.sleep(min(0.025, max(0, end - time.monotonic())))
        return self.is_set()


PIECES = {1: chess.BISHOP, 2: chess.KING, 3: chess.KNIGHT, 4: chess.PAWN, 5: chess.QUEEN, 6: chess.ROOK}
COLORS = {0x20: chess.BLACK, 0x40: chess.WHITE}


def layout(board):
    return board.board_fen()


def decode(raw, *, classic=False):
    if len(raw) != 64:
        return None
    board = chess.Board.empty()
    try:
        for index, value in enumerate(raw):
            if value:
                piece = PIECES[value & (7 if classic else 15)]
                color = bool(value & 0x40) if classic else COLORS[value & 0x60]
                board.set_piece_at(index ^ 56, chess.Piece(piece, color))
    except KeyError:
        return None
    if board.king(chess.WHITE) is None or board.king(chess.BLACK) is None:
        return None
    return layout(board)


def legal_results(board):
    matches = {}
    for move in list(board.legal_moves):
        board.push(move)
        matches[layout(board)] = move
        board.pop()
    return matches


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


class BattleClassic:
    name = "Battle Chess (1988)"

    def __init__(self):
        self.vm = BrowserDosbox()
        self.board = chess.Board()
        self.color = None
        self.last_request = self.last_move = None
        self.prepared = False
        self.manual = False

    async def close(self):
        await self.vm.close()

    async def _seen(self):
        return decode(await self.vm.read_battle_board(), classic=True)

    async def _seen_matches(self, expected):
        return await self._seen() == expected

    async def _wait(self, check, stop, seconds, message):
        expires = time.monotonic() + seconds
        while not stop.is_set() and time.monotonic() < expires:
            if answer := await check():
                return answer
            await stop.wait(0.13)
        if not stop.is_set():
            raise RuntimeError(message)
        return None

    async def _prepare_board(self, stop):
        expires = time.monotonic() + 40
        while not stop.is_set() and time.monotonic() < expires:
            frame = (await self.vm.screenshot(timeout=3)).split(b"\n", 3)
            if frame[:3] == [b"P6", b"320 200", b"255"] and frame[3].count(b"\x00\xaa\xaa") > 10000:
                if await self._seen() == layout(self.board):
                    self.prepared = True
                    return
            await self.vm.key("enter")
            await stop.wait(1)
        if not stop.is_set():
            raise RuntimeError("The original Battle Chess did not reach its animated board.")

    async def _start(self, color, stop):
        if not self.prepared:
            await self._prepare_board(stop)
        if stop.is_set():
            return
        self.color = color
        if self.manual:
            await self._settings(92 if color == chess.WHITE else 108, stop)
            self.manual = False
        elif color == chess.WHITE:
            await self._settings(108, stop)
            await self._settings(92, stop)

    async def _settings(self, row, stop):
        if stop.is_set():
            return
        await self.vm.send("m 168 11")
        await stop.wait(0.20)
        await self.vm.send("b 1 168 11 3")
        destination = (168, 11)
        try:
            if await self._wait(self._menu_visible, stop, 7, "Original Battle Chess settings menu did not open."):
                destination = (185, row)
                await self.vm.send(f"m 185 {row}")
                await self._wait(
                    partial(self._menu_visible, row),
                    stop,
                    7,
                    "Original Battle Chess did not highlight the player setting.",
                )
        finally:
            await self.vm.send(f"b 0 {destination[0]} {destination[1]} 3")

        async def closed():
            return not await self._menu_visible()

        await self._wait(closed, stop, 7, "The original Battle Chess settings menu did not close.")

    async def _menu_visible(self, selected_row=None):
        frame = (await self.vm.screenshot(timeout=3)).split(b"\n", 3)
        if frame[:3] != [b"P6", b"320 200", b"255"]:
            return False
        pixels = frame[3]

        def at(x, y):
            index = (320 * y + x) * 3
            return pixels[index : index + 3]  # noqa: E203

        if at(145, 60) != b"\xff\xff\x55" or at(147, 60) != b"\x00\x00\xaa":
            return False
        return selected_row is None or at(260, selected_row) == b"\x00\x00\xaa"

    async def _promote(self, piece, stop):
        if stop.is_set():
            return
        frame = (await self.vm.screenshot()).split(b"\n", 3)
        if frame[:3] != [b"P6", b"320 200", b"255"]:
            return
        pixels = frame[3]
        border = ((61 * 320 + 81) * 3, (61 * 320 + 238) * 3, (138 * 320 + 81) * 3, (138 * 320 + 238) * 3)
        if any(pixels[index : index + 3] != b"\xff\xff\x55" for index in border):  # noqa: E203
            return
        x = {chess.QUEEN: 112, chess.BISHOP: 144, chess.KNIGHT: 176, chess.ROOK: 208}[piece]
        await self.vm.click(x, 100, settle=0.06, hold=0.30)

    async def _square(self, square, *, destination=False):
        row = 7 - chess.square_rank(square)
        y = (45, 61, 79, 98, 116, 137, 159, 184)[row]
        span = (32, 33, 34, 36, 37, 39, 42, 43)[row]
        x = round(160 + (chess.square_file(square) - 3.5) * span)
        await self.vm.click(x, y, settle=0.06, hold=0.30)

    async def _enter_move(self, move, stop):
        previous = layout(self.board)
        played = self.board.copy(stack=False)
        played.push(move)
        expected = {layout(played)} if self.manual else set(legal_results(played)) | {layout(played)}
        source = move.from_square ^ 56
        deadline = time.monotonic() + 55
        retry_at = 0.0
        destination_sent = False
        while not stop.is_set() and time.monotonic() < deadline:
            observed = await self._seen()
            if observed in expected:
                self.board.push(move)
                return
            if time.monotonic() < retry_at:
                await stop.wait(0.07)
                continue
            selected = await self.vm.read_battle_selection()
            if observed != previous:
                if not (move.promotion and destination_sent and selected == 0xFF):
                    await stop.wait(0.07)
                    continue
                await self._promote(move.promotion, stop)
            elif selected == source:
                await self._square(move.to_square, destination=True)
                destination_sent = True
            elif selected == 0xFF:
                await self._square(move.from_square)
            else:
                await stop.wait(0.07)
                continue
            retry_at = time.monotonic() + 0.15
        if not stop.is_set():
            raise RuntimeError(f"{self.name} did not accept {move.uci()} on its animated board.")

    async def play(self, position, stop):
        if position.is_game_over():
            return None
        request = position.fen()
        if request == self.last_request:
            return self.last_move
        target = position_key(position)
        current = position_key(self.board)
        incoming = None
        if target != current:
            incoming = next_move(self.board, target)
            if incoming is None:
                raise RuntimeError("Battle Chess requires canonical history or one new move.")
        if self.color is None:
            await self._start(position.turn, stop)
        if stop.is_set():
            return None
        if self.color != position.turn:
            raise RuntimeError("Battle Chess to move on the wrong side of this game.")
        if incoming:
            await self._wait(
                partial(self._seen_matches, layout(self.board)), stop, 3, "Animated board not on expected position."
            )
            if not stop.is_set():
                await self._enter_move(incoming, stop)
        options = legal_results(self.board)

        async def observe():
            return options.get(await self._seen())

        answer = await self._wait(observe, stop, 125, "Battle Chess did not produce a legal move.")
        if answer:
            self.board.push(answer)
            self.last_request, self.last_move = request, answer
        return answer


class BrowserBattle88Uci:
    def __init__(self):
        self.game = BattleClassic()
        self.position = chess.Board()
        self.stop = AsyncStop()
        self.started = False

    def state(self):
        return self.game.board.fen()

    async def sync(self, fen, reset=False, root=None, history_json="[]"):
        target = chess.Board(fen)
        history = json.loads(history_json)
        if (
            self.game.prepared
            and self.game.board.fen() == target.fen()
            and await self.game._seen() == target.board_fen()
        ):
            return target.fen()
        if not reset and (root != chess.STARTING_FEN or len(history) > 200):
            raise RuntimeError("Battle Chess only replays legal start-position history.")
        await battle88RPC("reset")
        self.game = BattleClassic()
        self.started = False
        await self.game._prepare_board(self.stop)
        if not reset and history:
            # Original menu toggles black from computer to human. Replay every canonical legal move on real DOS board.
            await self.game._settings(108, self.stop)
            self.game.manual = True
            for uci in history:
                move = self.game.board.parse_uci(uci)
                await self.game._enter_move(move, self.stop)
                if self.game.board.peek() != move or await self.game._seen() != layout(self.game.board):
                    raise RuntimeError("Original DOS history replay interrupted or diverged.")
        if self.game.board.fen() != target.fen() or await self.game._seen() != target.board_fen():
            raise RuntimeError("Original DOS board did not synchronize with requested FEN.")
        self.position = target.copy()
        return target.fen()

    async def command(self, line):
        words = line.split()
        if not words:
            return ""
        if words[0] == "uci":
            return "id name Battle Chess (1988 original DOS)\nid author Interplay Productions\noption name Analysis type check default false\noption name Ponder type check default false\nuciok"
        if words[0] == "isready":
            return "readyok"
        if words[0] == "setoption":
            return ""
        if words[0] == "ucinewgame":
            if self.started or self.game.board.move_stack:
                await battle88RPC("reset")
                self.game = BattleClassic()
            self.position = chess.Board()
            self.started = False
            if not self.game.prepared:
                await self.game._prepare_board(self.stop)
            return ""
        if words[0] == "position":
            self.position = parse_position(words[1:])
            return ""
        if words[0] == "go":
            if "infinite" in words or "ponder" in words:
                raise RuntimeError("Original DOS engine does not support non-mutating infinite analysis.")
            req = self.position.copy()
            if (
                position_key(self.game.board) != position_key(req)
                and next_move(self.game.board, position_key(req)) is None
            ):
                if req.root().fen() != chess.STARTING_FEN:
                    raise RuntimeError("Battle Chess cannot set an arbitrary FEN.")
                await self.sync(req.fen(), False, req.root().fen(), json.dumps([m.uci() for m in req.move_stack]))
            m = await self.game.play(req, self.stop)
            if m is None or m not in req.legal_moves:
                raise RuntimeError("No legal guest reply; no substitute move.")
            self.started = True
            return "info pv " + m.uci() + "\nbestmove " + m.uci()
        if words[0] == "quit":
            await self.game.close()
            return ""
        return ""


engine = BrowserBattle88Uci()
