"""Android transport for the unmodified PicoChess Chessnut board protocol."""
import asyncio
import json
import logging
from pathlib import Path
import re
import tempfile
import time

from android_board_status import BatteryNotice, ClockNotice

log = logging.getLogger(__name__)
PLACEMENT = re.compile(r"[prnbqkPRNBQK1-8]+(?:/[prnbqkPRNBQK1-8]+){7}\Z")
SQUARE = re.compile(r"[a-h][1-8]\Z")


def workspace(base, transport="chessnut-bridge"):
    return Path(base).parent / transport


def read_snapshot(path):
    try:
        with path.open("rb") as source:
            data = source.read(2049)
        if len(data) > 2048:
            return {}
        row = json.loads(data)
        if not isinstance(row, dict):
            return {}
        return row
    except (OSError, ValueError):
        return {}


def enabled(base, transport="chessnut-bridge"):
    return read_snapshot(workspace(base, transport) / "board.json").get("enabled") is True


def valid_placement(fen):
    if not isinstance(fen, str) or not PLACEMENT.fullmatch(fen):
        return False
    return all(sum(int(p) if p.isdigit() else 1 for p in rank) == 8 for rank in fen.split("/"))


def _write_feedback(root, name, payload):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root,
                                         prefix="." + name + "-", delete=False) as out:
            tmp = Path(out.name)
            json.dump(payload, out)
        tmp.replace(root / (name + ".json"))
        return True
    except OSError:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        return False


def install_evo_move_confirmation(base, transport="chessnut-evo-bridge", *, destination_only=False):
    """Observe accepted human moves without altering the original display queue."""
    from dgt.api import Message
    from utilities import DisplayMsg

    root = workspace(base, transport)
    show = DisplayMsg.show
    last = None

    async def confirm(message):
        nonlocal last
        if isinstance(message, Message.USER_MOVE_DONE):
            row = read_snapshot(root / "board.json")
            generation = row.get("link")
            revision = row.get("positionRevision" if destination_only else "revision")
            key = (generation, revision)
            move = message.move.uci()
            squares = [move[2:4]] if destination_only else [move[:2], move[2:4]]
            if (row.get("enabled") is True and row.get("mode") == "connected"
                and type(generation) is int and generation > 0
                and type(revision) is int and revision > 0 and key != last
                and all(SQUARE.fullmatch(square) for square in squares)
                and row.get("fen") == message.game.board_fen()
                and _write_feedback(root, "confirm", dict(link=generation, boardRevision=revision, squares=squares))):
                last = key
        await show(message)

    DisplayMsg.show = staticmethod(confirm)


def _own_lift_square(before, after, turn):
    import chess

    prior, current = chess.Board.empty(), chess.Board.empty()
    try:
        prior.set_board_fen(before)
        current.set_board_fen(after)
    except ValueError:
        return None
    changed = [s for s in chess.SQUARES if prior.piece_at(s) != current.piece_at(s)]
    if len(changed) == 1:
        square = changed[0]
        piece = prior.piece_at(square)
        if piece and piece.color == turn and current.piece_at(square) is None:
            return chess.square_name(square)
    return None


def _lift_ready(state, *, first_go_move=False):
    from dgt.util import Mode

    return (state is not None and
            state.interaction_mode in (Mode.NORMAL, Mode.BRAIN, Mode.TRAINING, Mode.REMOTE)
            and state.is_user_turn() and not state.done_computer_fen
            and (first_go_move or not state.flag_startup) and not state.error_fen and not state.fen_error_occured
            and not state.position_mode and not state.set_position_ack_pending
            and not state.set_position_ack_target_fen and not state.position_checkpoint_restore_pending
            and not state.dgtmenu.inside_main_menu())


class GoLiftPreview:
    """The raw GO channel is for LEDs only, never for a PicoChess board event."""

    def __init__(self, root, state):
        self.root, self.state = root, state
        self.previous = None
        self.seen = None

    def observe(self, board):
        raw = read_snapshot(self.root / "raw.json")
        link, revision, fen = raw.get("link"), raw.get("revision"), raw.get("fen")
        if (board.get("enabled") is not True or board.get("mode") != "connected"
            or not valid_placement(board.get("fen"))
            or type(link) is not int or link <= 0 or link != board.get("link")
            or type(revision) is not int or revision <= 0 or not valid_placement(fen)):
            self.previous = self.seen = None
            return
        key = (link, revision)
        state = self.state()
        active = _lift_ready(state, first_go_move=True)
        baseline = state.get_board_fen() if active else None
        # A true baseline must be the same position in the raw scan, the
        # ordinary debounced transport and PicoChess's current game.
        if fen == baseline and fen == board.get("fen"):
            self.previous = (link, revision, fen)
            self.seen = key
            return
        if key == self.seen:
            return
        previous = self.previous
        self.previous = None
        self.seen = key
        if (active and previous and previous[0] == link and previous[1] < revision
            and previous[2] == baseline):
            square = _own_lift_square(baseline, fen, state.game.turn)
            if square:
                _write_feedback(self.root, "preview",
                                dict(link=link, boardRevision=revision, squares=[square]))


def install_evo_lift_preview(mainloop, base):
    """Observe genuine Evo scans; previews never dispatch game/display events."""
    root = workspace(base, "chessnut-evo-bridge")
    previous = mainloop.MainLoop.process_fen
    baseline = None

    def identity(row, fen):
        if (row.get("enabled") is True and row.get("mode") == "connected" and row.get("fen") == fen
            and type(row.get("link")) is int and row["link"] > 0 and type(row.get("revision")) is int):
            return row["link"], row["revision"]
        return None

    async def scan(self, fen, state, artwork_lift_return=False):
        nonlocal baseline
        key = identity(read_snapshot(root / "board.json"), fen)
        game_fen = state.get_board_fen()
        if (key and baseline and baseline[0] == key[0] and baseline[1] < key[1]
            and baseline[2] == game_fen and _lift_ready(state) and fen != game_fen):
            square = _own_lift_square(game_fen, fen, state.game.turn)
            if square:
                _write_feedback(root, "preview", dict(link=key[0], boardRevision=key[1], square=square))
        baseline = None
        await previous(self, fen, state, artwork_lift_return)
        if key and fen == state.get_board_fen() and _lift_ready(state):
            baseline = (*key, fen)

    mainloop.MainLoop.process_fen = scan


def install(picochess, base, transport="chessnut-bridge", name="Chessnut", *, state=None):
    from dgt.api import Message, Dgt
    from utilities import DispatchDgt, DisplayMsg
    prior = picochess.ChessnutBoard
    root = workspace(base, transport)

    class AndroidChessnutBoard(prior):
        def __init__(self, loop):
            super().__init__(loop)
            self._revision = None
            self._last_fen = ""
            self._battery = BatteryNotice()
            if transport == "chessnut-bridge":
                from android_chessnut_notices import ChessnutClockLocale
                self._notice = ClockNotice(name, name, ChessnutClockLocale(Path(base) / "picochess.ini"))
            else:
                self._notice = ClockNotice(name, name)
            self._runner = None
            self._output_rev = 0
            self._link = 0
            self._preview = GoLiftPreview(root, state) if transport == "chessnut-bridge" and state else None

        def run(self):
            if self._runner is None:
                self._runner = self.loop.create_task(self._poll())

        async def _poll(self):
            await DisplayMsg.show(Message.EBOARD_CONNECTION(connected=False))
            while True:
                status = read_snapshot(root / "board.json")
                revision = status.get("revision")
                if type(revision) is int and revision != self._revision:
                    self._revision = revision
                    await self._receive(status)
                elif not status and self.connected:
                    self._revision = None
                    await self._receive({})
                else:
                    await self._notice.publish(status, self.connected, self._clock_notice)
                if self._preview is not None:
                    self._preview.observe(status)
                await asyncio.sleep(.075)

        async def _clock_notice(self, detail):
            text = self._display_text(detail, 'Chessnut', 'Chessnut', 'Chnut')
            await DisplayMsg.show(Message.DGT_NO_EBOARD_ERROR(text=text))

        async def _receive(self, data):
            mode = data.get("mode")
            fen = data.get("fen")
            live = data.get("enabled") is True and mode == "connected" and valid_placement(fen)
            just_connected = live and not self.connected
            link = data.get("link")
            self._link = link if live and type(link) is int and link > 0 else 0
            if live != self.connected:
                self.connected = live
                self._last_fen = ""
                msg = Message.EBOARD_CONNECTION(connected=live)
                await DisplayMsg.show(msg)
                if live:
                    log.info("Android %s board connected", name)
                else:
                    log.info("Android %s board disconnected", name)
            if live and fen != self._last_fen:
                self._last_fen = fen
                await DisplayMsg.show(Message.DGT_FEN(fen=fen, raw=True))
            if just_connected:
                # The stock display drops no-board messages once connected.
                # Restore its real clock output after the first valid board snapshot.
                await DispatchDgt.fire(Dgt.DISPLAY_TIME(force=True, wait=True, devs={"web"}))
            async def report_battery(percent):
                await DisplayMsg.show(Message.BATTERY(percent=percent))
            await self._battery.publish(data, self.connected, report_battery)
            await self._notice.publish(data, self.connected, self._clock_notice)

        def _led(self, squares):
            if not self.connected:
                return
            clean = [s for s in squares if SQUARE.fullmatch(s)]
            self._output_rev = max(time.monotonic_ns(), self._output_rev + 1)
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".led-", delete=False) as out:
                    tmp = Path(out.name)
                    output = {"revision": self._output_rev, "squares": clean}
                    if transport == "chessnut-bridge":
                        output["link"] = self._link
                    json.dump(output, out)
                tmp.replace(root / "led.json")
            except OSError:
                log.debug("Android Chessnut LED mailbox unavailable")
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

        def light_squares_on_revelation(self, uci_move):
            if isinstance(uci_move,str) and len(uci_move) in (4,5):
                self._led([uci_move[:2], uci_move[2:4]])

        def light_square_on_revelation(self, square):
            if isinstance(square,str):
                self._led([square])

        def clear_light_on_revelation(self):
            self._led([])

    picochess.ChessnutBoard = AndroidChessnutBoard
