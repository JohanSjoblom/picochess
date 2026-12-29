"""Mac pilot: no UCI, analysis, synthesis or external service at playback time."""

from dataclasses import dataclass, replace
from pathlib import Path
from random import Random
import json
import logging
from time import monotonic

import chess
from narrator_board_motifs import concrete_motif, fork_motif
from narrator_material import observe as material_observation, persistent as material_persistence
from narrator_opening import early_mate, opening_category, quick_mate
from commentator_bank import (
    Commentator,
    VOICES as COMMENTATOR_VOICES,
    root as commentator_root,
    bank as commentator_bank,
    enabled as commentator_enabled,
)

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("piconarrator")
SETTINGS = ROOT / "narrator.json"
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
BAD = {"?", "??", "?!"}


def prefs():
    try:
        data = json.loads(SETTINGS.read_text())
        return (data.get("narrator") is True, data.get("watcher_voice", True) is not False)
    except (OSError, ValueError, AttributeError):
        return False, True  # fail safe; ordinary PicoChess voice remains


def frequency():
    """Missing or mistyped settings deliberately use the selective default."""
    try:
        value = str(json.loads(SETTINGS.read_text()).get("frequency", "medium")).strip().lower()
    except (OSError, ValueError, AttributeError):
        value = "medium"
    return value if value in ("low", "medium", "high") else "medium"


# Concrete tactical events can interrupt the routine silence. The classifier
# still decides whether the position supports the claim; frequency never invents it.
URGENT = {
    "mate_threat",
    "back_rank_threat",
    "queen_loss",
    "rook_loss",
    "material_loss",
    "blunder",
    "fork_material",
    "double_check",
    "discovered_check",
    "recovery",
    "exchange_sacrifice",
}
ROUTINE = {"quiet", "advantage", "under_pressure", "center_pawn", "development", "safe_check", "recapture_likely"}


def priority(topic):
    if topic in URGENT or topic in SACRIFICE_MOTIFS.values():
        return "urgent"
    if topic in ROUTINE or topic.startswith("piece_"):
        return "routine"
    return "motif"


@dataclass(frozen=True)
class Snapshot:
    before: str
    after: str
    move: str
    mark: str
    score: int
    cpl: int
    mate: int
    depth: int
    pv: tuple
    prior: int | None = None
    prior_depth: int = 0
    opponent_castled: str | None = None


@dataclass(frozen=True)
class Clip:
    path: str
    still_current: object
    expires: float
    category: str
    parts: tuple = ()
    dialogue_id: str | None = None
    dialogue_step: int = 0
    dialogue_last: bool = False
    finish: object = None

    def released(self):
        return replace(self, expires=monotonic() + 9)


def _material(board, side):
    # Wrapper Analyst.material_after_pv: count the position after a reply,
    # never count a capture that is only about to be recaptured.
    return sum(v * (len(board.pieces(p, side)) - len(board.pieces(p, not side))) for p, v in VALUES.items())


def _pv_loss(after, moves, side):
    if len(moves) < 2:
        return None
    b = after.copy(stack=False)
    initial = _material(b, side)
    counts = {p: len(b.pieces(p, side)) for p in (chess.QUEEN, chess.ROOK)}
    balances = []
    lost = []
    for i, move in enumerate(moves[:4], 1):
        if move not in b.legal_moves:
            return None
        b.push(move)
        if i % 2 == 0:
            balances.append(_material(b, side) - initial)
            lost.append({p for p, n in counts.items() if len(b.pieces(p, side)) < n})
    if not balances or max(balances) > -3:
        return None
    common = set.intersection(*lost)
    if chess.QUEEN in common:
        return "queen_loss"
    if chess.ROOK in common:
        return "rook_loss"
    return "material_loss"


def _file(file):
    return chess.BB_FILES[file]


def _pawns(board, side, file):
    return board.pieces_mask(chess.PAWN, side) & _file(file)


def _passed(board, side, square):
    file, rank = chess.square_file(square), chess.square_rank(square)
    band = sum(_file(f) for f in range(max(0, file - 1), min(8, file + 2)))
    ahead = sum(chess.BB_RANKS[r] for r in (range(rank + 1, 8) if side else range(rank)))
    return not (board.pieces_mask(chess.PAWN, not side) & band & ahead)


def _doubles(board, side):
    return sum(chess.popcount(_pawns(board, side, i)) >= 2 for i in range(8))


def castle_wing(board, side):
    """Only call for an actual castle; derive opponent's wing from real game history."""
    copy = board.copy(stack=64)
    while copy.move_stack:
        prior = copy.pop()
        if copy.turn == side and copy.is_castling(prior):
            return "king" if copy.is_kingside_castling(prior) else "queen"
    return None


def _pawn_chain(board, side):
    own = board.pieces(chess.PAWN, side)
    triples = set()
    for start in own:
        middles = board.attacks(start) & own
        for middle in middles:
            for end in board.attacks(middle) & own:
                triples.add((start, middle, end))
    return triples


def _locked_files(board):
    white = board.pieces(chess.PAWN, chess.WHITE)
    black = board.pieces_mask(chess.PAWN, chess.BLACK)
    return {chess.square_file(sq) for sq in white if sq < 56 and black & chess.BB_SQUARES[sq + 8]}


def _hedgehog(board, side):
    # A conservative signature of the shell, not a claim about the opening name.
    rank = 2 if side else 5
    support = [chess.square(f, rank) for f in (0, 1, 3, 4)]
    if not all(board.piece_at(x) == chess.Piece(chess.PAWN, side) for x in support):
        return False
    relative = lambda sq: chess.square_rank(sq) if side else 7 - chess.square_rank(sq)
    return any(relative(x) > 0 for x in board.pieces(chess.KNIGHT, side)) and any(
        relative(x) > 0 for x in board.pieces(chess.BISHOP, side)
    )


SACRIFICE_MOTIFS = {
    chess.QUEEN: "queen_sacrifice",
    chess.ROOK: "rook_sacrifice",
    chess.BISHOP: "bishop_sacrifice",
    chess.KNIGHT: "knight_sacrifice",
}


def _line_checkpoints(after, replies, limit=4):
    """Measure material after the mover has replied, not in mid-recapture."""
    b = after.copy(stack=False)
    checkpoints = []
    for i, move in enumerate(replies[:limit], 1):
        if move not in b.legal_moves:
            return []
        b.push(move)
        if i % 2 == 0:
            checkpoints.append(b.copy(stack=False))
    return checkpoints


def _supported_sacrifice(s, b, m, a):
    # Call it only a material concession in this verified line, not a proof.
    if m.promotion or s.cpl > 28 or len(s.pv) < 2:
        return None
    reply = s.pv[1]
    if reply not in a.legal_moves or not a.is_capture(reply):
        return None
    side = b.turn
    victim = a.piece_at(reply.to_square)
    if victim is None or victim.color != side or victim.piece_type not in SACRIFICE_MOTIFS:
        return None
    kind = victim.piece_type
    if s.mate > 0:
        t = a.copy(stack=False)
        for continuation in s.pv[1:12]:
            if continuation not in t.legal_moves:
                return None
            t.push(continuation)
            if t.is_checkmate():
                return SACRIFICE_MOTIFS[kind] if t.turn != side else None
        return None  # Do not infer mate without the complete shown sequence.
    if s.mate or not (72 <= s.score < 4500) or len(s.pv) < 5:
        return None
    checkpoints = _line_checkpoints(a, s.pv[1:])
    if len(checkpoints) != 2:
        return None
    net = [_material(b, side) - _material(p, side) for p in checkpoints]
    if (
        min(net) < 2
        or any(len(p.pieces(kind, side)) >= len(b.pieces(kind, side)) for p in checkpoints)
        or any(p.is_game_over() for p in checkpoints)
    ):
        return None
    if kind == chess.ROOK:

        def count_minors(board, color):
            return sum(len(board.pieces(x, color)) for x in (chess.BISHOP, chess.KNIGHT))

        if max(net) <= 3 and all(
            len(b.pieces(chess.ROOK, side)) - len(p.pieces(chess.ROOK, side)) == 1
            and all(
                len(b.pieces(x, c)) == len(p.pieces(x, c))
                for x, c in ((chess.QUEEN, side), (chess.QUEEN, not side), (chess.ROOK, not side))
            )
            and count_minors(b, not side) - count_minors(p, not side) == 1
            and count_minors(p, side) == count_minors(b, side)
            for p in checkpoints
        ):
            return "exchange_sacrifice"
    if min(net) < 3:
        return None  # not enough evidence for the plain piece-sacrifice lines
    return SACRIFICE_MOTIFS[kind]


def _has_bishop_pair(board, side):
    bishops = board.pieces_mask(chess.BISHOP, side)
    return bool(bishops & chess.BB_LIGHT_SQUARES and bishops & chess.BB_DARK_SQUARES)


def _loses_bishop_pair(s, b, a):
    side = b.turn
    if not _has_bishop_pair(b, side) or not _has_bishop_pair(a, side) or len(s.pv) < 3:
        return False
    reply = s.pv[1]
    if (
        reply not in a.legal_moves
        or not a.is_capture(reply)
        or a.piece_at(reply.to_square) != chess.Piece(chess.BISHOP, side)
    ):
        return False
    checkpoints = _line_checkpoints(a, s.pv[1:])
    return bool(checkpoints and all(len(p.pieces(chess.BISHOP, side)) == 1 for p in checkpoints))


def _rim_knights(board, side):
    # Exclude the home rank's normal starting squares, but include both flanks
    # and the far back rank.
    rim = _file(0) | _file(7) | chess.BB_RANKS[7 if side else 0]
    return chess.popcount(board.pieces_mask(chess.KNIGHT, side) & rim)


def _back_rank_threat(a, pv):
    if len(pv) < 2:
        return False
    reply = pv[1]
    king = a.king(not a.turn)
    if king is None or reply not in a.legal_moves:
        return False
    side = not a.turn
    home = 0 if side else 7
    if chess.square_rank(king) != home or chess.square_rank(reply.to_square) != home:
        return False
    if a.piece_type_at(reply.from_square) not in (chess.ROOK, chess.QUEEN):
        return False
    king_file = chess.square_file(king)
    wing = range(max(0, king_file - 1), min(8, king_file + 2))
    nearby = [chess.square(f, home + (1 if side else -1)) for f in wing]
    if sum(a.piece_at(x) == chess.Piece(chess.PAWN, side) for x in nearby) < 2:
        return False
    after = a.copy(stack=False)
    after.push(reply)
    return after.is_checkmate() and reply.to_square in after.checkers()


def _is_outpost(board, side, square):
    f, r = chess.square_file(square), chess.square_rank(square)
    relative = r if side else 7 - r
    if f not in range(2, 6) or relative not in (3, 4, 5):
        return False
    support = board.attackers_mask(side, square) & board.pieces_mask(chess.PAWN, side)
    adjacent = _file(f - 1) | _file(f + 1)
    ahead = sum(chess.BB_RANKS[i] for i in (range(r + 1, 8) if side else range(r)))
    return bool(support and not (board.pieces_mask(chess.PAWN, not side) & adjacent & ahead))


def _opposite_bishops(board):
    wb = board.pieces(chess.BISHOP, chess.WHITE)
    bb = board.pieces(chess.BISHOP, chess.BLACK)
    return len(wb) == len(bb) == 1 and bool(int(wb) & chess.BB_LIGHT_SQUARES) != bool(int(bb) & chess.BB_LIGHT_SQUARES)


def _extra(s, b, m, a):
    side = b.turn
    file = chess.square_file(m.to_square)
    rank = chess.square_rank(m.to_square)
    home = 0 if side else 7
    relative = rank if side else 7 - rank
    kind = b.piece_type_at(m.from_square)
    phase = b.ply()
    if b.is_castling(m):
        wing = "king" if b.is_kingside_castling(m) else "queen"
        return "castle_opposite" if s.opponent_castled and s.opponent_castled != wing else "castle"
    if kind == chess.BISHOP and phase < 28 and relative == 1 and file in (1, 6):
        flank_pawn = chess.square(file, home + (2 if side else -2))
        if a.piece_at(flank_pawn) == chess.Piece(chess.PAWN, side):
            return "fianchetto"
    if kind == chess.KNIGHT and _is_outpost(a, side, m.to_square) and not _is_outpost(b, side, m.from_square):
        return "knight_outpost"
    if kind == chess.KNIGHT and _rim_knights(a, side) == 2 and _rim_knights(b, side) < 2:
        return "two_rim_knights"
    if b.is_capture(m):
        if _has_bishop_pair(a, side) and len(a.pieces(chess.BISHOP, not side)) == 1 and _has_bishop_pair(b, not side):
            return "bishop_pair"
        if (
            _opposite_bishops(a)
            and not _opposite_bishops(b)
            and not (
                a.pieces_mask(chess.QUEEN, True)
                | a.pieces_mask(chess.QUEEN, False)
                | a.pieces_mask(chess.ROOK, True)
                | a.pieces_mask(chess.ROOK, False)
            )
        ):
            return "opposite_bishops"
    if kind == chess.ROOK:
        other = a.pieces_mask(chess.ROOK, side) & _file(file)
        if chess.square_file(m.from_square) != file and chess.popcount(other) >= 2:
            return "doubled_rooks"
        if relative == 6 and chess.square_rank(m.from_square) != rank:
            return "rook_seventh"
        if chess.square_file(m.from_square) != file and not (
            a.pieces_mask(chess.PAWN, True) | a.pieces_mask(chess.PAWN, False)
        ) & _file(file):
            return "rook_open"
    if kind == chess.PAWN and not m.promotion and phase >= 8:
        if _hedgehog(a, side) and not _hedgehog(b, side):
            return "hedgehog"
        locked = _locked_files(a)
        if file in locked - _locked_files(b) and (file - 1 in locked or file + 1 in locked):
            return "locked_pawns"
        if _passed(a, side, m.to_square):
            protected = bool(a.attackers_mask(side, m.to_square) & a.pieces_mask(chess.PAWN, side))
            was_protected = bool(b.attackers_mask(side, m.from_square) & b.pieces_mask(chess.PAWN, side))
            was_passed = _passed(b, side, m.from_square)
            if protected and not (was_passed and was_protected):
                return "protected_passer"
            if not was_passed:
                return "passed_pawn"
        if _doubles(a, side) > _doubles(b, side):
            return "doubled_pawns"
        if b.is_capture(m):
            adjacent = sum(_file(f) for f in (file - 1, file + 1) if 0 <= f < 8)
            old = chess.square_file(m.from_square)
            old_adjacent = sum(_file(f) for f in (old - 1, old + 1) if 0 <= f < 8)
            if not (a.pieces_mask(chess.PAWN, side) & adjacent) and b.pieces_mask(chess.PAWN, side) & old_adjacent:
                return "isolated_pawn"
        if any(m.to_square in chain for chain in _pawn_chain(a, side) - _pawn_chain(b, side)):
            return "pawn_chain"
    if len(s.pv) > 1 and b.is_capture(m):
        r = s.pv[1]
        if r in a.legal_moves and r.to_square == m.to_square and a.is_capture(r):
            return "recapture_likely"
    if a.is_check():
        return "safe_check"
    if phase < 18:
        if kind in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(m.from_square) == home and relative >= 2:
            return "development"
        if (
            kind == chess.PAWN
            and file in (3, 4)
            and relative == 3
            and chess.square_rank(m.from_square) == (1 if side else 6)
        ):
            return "center_pawn"
    return None


def choose(s: Snapshot, *, watcher_announced: bool, expanded: bool = False):
    try:
        b = chess.Board(s.before)
        m = chess.Move.from_uci(s.move)
        if not b.is_valid() or m not in b.legal_moves or s.depth < 10:
            return None
        a = b.copy(stack=False)
        a.push(m)
        if a.fen() != s.after or a.is_game_over() or not s.pv or s.pv[0] != m:
            return None
    except (ValueError, TypeError):
        return None
    if s.mate < 0 and expanded and _back_rank_threat(a, s.pv):
        return "back_rank_threat"  # adds the cause even when Watcher announced mate
    if s.mate < 0 and not watcher_announced:
        return "mate_threat"
    # A real material-winning fork can still be worth describing if the
    # position remains clearly winning and the tutor prefers another move.
    # This narrow exception never labels an unsupported or losing fork.
    if (
        expanded
        and not s.mate
        and s.score >= 250
        and (s.mark in BAD or s.cpl > 90)
        and fork_motif(s, b, m, a, expanded=True) == "fork_material"
    ):
        return "fork_material"
    if s.mark in BAD:
        # A specific material consequence adds more than echoing a Watcher mark.
        extra = _pv_loss(a, s.pv[1:], b.turn)
        if extra in ("queen_loss", "rook_loss"):
            return extra
        if expanded and not s.mate and _loses_bishop_pair(s, b, a):
            return "bishop_pair_lost"
        if extra:
            return extra
        return "blunder" if s.mark == "??" and not watcher_announced and not s.mate else None
    if expanded:
        sacrifice = _supported_sacrifice(s, b, m, a)
        if sacrifice:
            return sacrifice
    if s.mate or s.cpl > 90:
        return None
    checkers = a.checkers()
    fork = fork_motif(s, b, m, a, expanded=expanded)
    if fork:
        return fork
    # Structural concepts ported from the wrapper's board_concepts and pin_or_skewer.
    if len(checkers) > 1:
        return "double_check"
    if checkers and m.to_square not in checkers and not b.is_castling(m):
        return "discovered_check"
    if a.piece_type_at(m.to_square) in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        for i in a.attacks(m.to_square):
            if (
                a.color_at(i) == a.turn
                and a.piece_type_at(i) not in (chess.PAWN, chess.KING)
                and a.is_pinned(a.turn, i)
                and m.to_square in a.pin(a.turn, i)
                and not b.is_pinned(a.turn, i)
            ):
                return "pin"
    if expanded:
        if _loses_bishop_pair(s, b, a):
            return "bishop_pair_lost"
        concrete = concrete_motif(s, b, m, a)
        if concrete in ("en_passant", "queen_trade"):
            return concrete
        extra = _extra(s, b, m, a)
        if concrete and (
            extra in (None, "center_pawn", "development")
            or (concrete, extra)
            in {
                ("isolated_undefended_pawn", "isolated_pawn"),
                ("connected_passers", "passed_pawn"),
                ("connected_passers", "protected_passer"),
            }
        ):
            return concrete
        if extra:
            return extra
        if b.ply() >= 10 and 150 <= s.score <= 4800:
            return "advantage"
        if b.ply() >= 10 and -4800 <= s.score <= -150:
            return "under_pressure"
    if (
        s.prior is not None
        and abs(s.depth - s.prior_depth) <= 3
        and s.prior_depth >= 10
        and abs(s.prior) < 5000
        and abs(s.score) < 5000
    ):
        if s.prior <= -180 and s.score >= -50 and s.score - s.prior >= 150:
            return "recovery"
        if (
            b.ply() >= 8
            and s.mark == ""
            and s.cpl <= 35
            and abs(s.prior - s.score) <= 25
            and max(abs(s.prior), abs(s.score)) <= 80
            and not b.is_check()
            and not (b.is_capture(m) or a.is_check() or m.promotion or b.is_castling(m))
        ):
            return "quiet"
    if (
        expanded
        and b.ply() >= 8
        and s.mark == ""
        and s.cpl <= 45
        and abs(s.score) <= 85
        and not (b.is_capture(m) or b.is_check() or a.is_check() or m.promotion)
    ):
        return "quiet"
    return None


def piece_observation(s):
    """Literal board fact only; no speculation about intent or move quality."""
    if not s or s.depth < 10 or s.mate or s.mark in BAD or s.cpl > 85:
        return None
    try:
        board = chess.Board(s.before)
        move = chess.Move.from_uci(s.move)
        if (
            not board.is_valid()
            or not s.pv
            or s.pv[0] != move
            or move not in board.legal_moves
            or move.promotion
            or board.is_castling(move)
        ):
            return None
        mover = board.piece_type_at(move.from_square)
        victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
        side = board.turn
        after = board.copy(stack=False)
        after.push(move)
        if after.fen() != s.after or after.is_game_over() or after.is_check():
            return None
        if victim:
            return "piece_capture_" + chess.piece_name(victim)
        rank = chess.square_rank(move.to_square)
        relative = rank if side else 7 - rank
        if mover == chess.PAWN and relative >= 5:
            return "piece_pawn_near_queen"
        return "piece_move_" + chess.piece_name(mover)
    except (ValueError, TypeError):
        return None


def terminal_mate_context(before, after, move):
    if 2 <= after.ply() <= 17 and quick_mate(after, move):
        return Snapshot(before.fen(), after.fen(), move.uci(), "", 0, 0, 0, 0, (move,))
    return None


def configured_commentator():
    try:
        v = str(json.loads(SETTINGS.read_text()).get("voice", "off")).lower()
        return v if v in COMMENTATOR_VOICES else None
    except (OSError, ValueError, AttributeError):
        return None


def bank_selection():
    if voice := configured_commentator():
        return voice, commentator_bank(commentator_root(ROOT), voice)

    try:
        voice = "hal" if json.loads(SETTINGS.read_text()).get("voice", "nicole") == "hal" else "nicole"
    except (OSError, ValueError, AttributeError):
        voice = "nicole"
    for pick in (voice, "hal") if voice != "hal" else ("hal",):
        try:
            manifest = ROOT / ("nicole-clips" if pick == "nicole" else "clips") / "manifest.json"
            if bank := json.loads(manifest.read_text()):
                return pick, bank
        except (OSError, ValueError):
            continue
    return "hal", {}


class VariantDeck:
    """One shuffled deck per voice and motif. Persist through games in this process."""

    def __init__(self, rng=None):
        self.rng = rng if rng is not None else Random()
        self.groups = {}
        self.previous = {}

    def draw(self, key, items):
        available = tuple(sorted(set(items)))
        if not available:
            return None
        known, remaining = self.groups.get(key, ((), []))
        if known != available or not remaining:
            remaining = list(available)
            self.rng.shuffle(remaining)
            if len(remaining) > 1 and remaining[-1] == self.previous.get(key):
                j = self.rng.randrange(len(remaining) - 1)
                remaining[-1], remaining[j] = remaining[j], remaining[-1]
            self.groups[key] = (available, remaining)
        item = remaining.pop()
        self.previous[key] = item
        return item


class Narrator:
    def __init__(self, rng=None):
        self.game = None
        self.last_ply = -99
        self.variants = VariantDeck(rng)
        self.last_key = None
        self.commentator = Commentator(rng)
        from dialogue_sequence import DialoguePicker

        self.dialogues = DialoguePicker(self.commentator.rng)

    def dialogue(self, topics, voice, owner, still_current, ctx, *, finish=None, bound=None):
        """Zwiegespraech von Danny und Nicole zum Ereignis, sonst None."""
        if voice != "duo_danny_nicole" or not still_current():
            return None

        def captions(speaker, path):
            try:
                from browser_narrator import output_mode, exact_transcript

                return output_mode() != "text" or bool(exact_transcript(speaker, str(path)))
            except ImportError:
                from narrator_text import output_mode, transcript

                return output_mode() != "text" or bool(transcript(path))

        from commentator_bank import _nicole_root

        c = self.commentator
        c.reset(owner[0])
        if c.last_owner == owner:
            return None
        found = self.dialogues.pick(
            topics,
            rate=frequency(),
            owner=owner,
            last_ply=c.last_ply,
            commentator_root=commentator_root(ROOT),
            nicole_root=_nicole_root(),
            ctx=ctx,
            caption_ok=captions,
            bound=bound,
        )
        if not found:
            return None
        parts, topic, ident = found
        c.last_owner = owner
        c.last_ply = owner[1]
        LOG.info("Narrator dialogue=%s topic=%s ply=%s parts=%s", ident, topic, owner[1], len(parts))
        selected = lambda: configured_commentator() == voice
        return Clip(
            parts[0][0],
            lambda: still_current() and selected(),
            0.0,
            topic,
            parts=parts,
            dialogue_id=ident,
            finish=(lambda: finish() and selected()) if finish else None,
        )

    def proposal(
        self,
        s,
        owner,
        still_current,
        watcher_announced,
        *,
        opening=None,
        standard_start=False,
        online=False,
        first_move=None,
        finish_current=None,
    ):
        enabled, watcher_voice = prefs()
        if online or not enabled or not still_current():
            return None
        voice, bank = bank_selection()
        rate = frequency()
        tactics = choose(
            s, watcher_announced=watcher_announced and watcher_voice, expanded=voice == "nicole" or bool(bank)
        )
        if voice in COMMENTATOR_VOICES:
            # Keep original move/talker voice untouched, use existing analyzed position classifier.
            if not commentator_enabled(commentator_root(ROOT), voice):
                return None
            try:
                before = chess.Board(s.before)
                san = before.san(chess.Move.from_uci(s.move))
            except (ValueError, AttributeError):
                return None
            if voice == "duo_danny_nicole" and standard_start and (early := early_mate(s)):
                # Narrenmatt, Schaefermatt, Legal: eigener Dialog statt des allgemeinen Mattspruchs.
                clip = self.dialogue([early], voice, owner, still_current, {"online": online}, finish=finish_current)
                if clip:
                    if s.depth == 0:
                        self.commentator.lifecycle.add(("end", owner[0]))
                    return clip
            # No invalid position, fabricated line or terminal ordinary commentary.
            if not s.pv or s.depth < 10 or before.fen() != s.before:
                return None
            after = before.copy(stack=False)
            m = chess.Move.from_uci(s.move)
            if m not in before.legal_moves or s.pv[0] != m:
                return None
            after.push(m)
            if after.fen() != s.after or after.is_game_over():
                return None
            topic = tactics
            opening_key = opening_category(opening) if standard_start and 2 <= owner[1] <= 24 else None
            if (
                opening_key
                and s.mark not in BAD
                and s.cpl <= 85
                and not s.mate
                and tactics
                in (
                    None,
                    "center_pawn",
                    "development",
                    "quiet",
                    "pawn_break",
                    "isolated_undefended_pawn",
                    "rook_semi_open",
                )
            ):
                topic = opening_key
            ctx = {
                "color": "white" if before.turn else "black",
                "san": san,
                "online": online,
                "fresh": s.prior is not None and s.prior > -80,
            }
            if voice == "duo_danny_nicole":
                wanted = []
                if topic and not topic.startswith("opening_"):
                    wanted.append(topic)
                if s.mark == "??":
                    wanted.append("blunder")
                elif s.mark == "?":
                    wanted.append("mistake")
                elif s.mark not in BAD and topic in (None, "quiet", "recapture_likely"):
                    seen = piece_observation(s)
                    if seen and seen.startswith("piece_capture_"):
                        wanted.insert(0, seen)
                    if s.cpl <= 35 and not s.mate:
                        wanted.append("good_move")
                    if seen:
                        wanted.append(seen)
                clip = self.dialogue(wanted, voice, owner, still_current, ctx, finish=finish_current)
                if clip:
                    return clip
            duo = voice == "duo_danny_nicole"
            if duo and topic and s.mark not in ("?", "??"):
                # Einzelkommentar: Dauerzustaende nicht wiederkaeuen, zwischen Randbemerkungen durchatmen.
                from commentator_bank import URGENT
                from dialogue_sequence import REPEAT

                said = self.dialogues.said.get(topic, -999) if self.dialogues.game == owner[0] else -999
                if owner[1] - said < REPEAT.get(topic, 0) or (
                    topic not in URGENT and owner[1] - self.commentator.last_ply < 4
                ):
                    return None
            named = (
                voice == "duo_danny_nicole"
                and bool(topic)
                and topic.startswith("opening_")
                and bool(opening)
                and (opening[0], opening[1]) not in self.commentator.lifecycle
            )

            def opening_talk():
                # Eroeffnungsdialog ohne Danny-Ansage; danach gilt die Eroeffnung als besprochen.
                talk = (
                    self.dialogue([topic], voice, owner, still_current, ctx, finish=finish_current) if named else None
                )
                if talk:
                    self.commentator.lifecycle.add((opening[0], opening[1]))
                return talk

            if named and self.commentator.rng.random() < 0.5:
                clip = opening_talk()
                if clip:
                    return clip
            result = self.commentator.move(
                commentator_root(ROOT),
                voice,
                topic,
                s,
                owner,
                watcher_announced and watcher_voice,
                rate,
                still_current,
                san,
                opening,
                standard_start,
                first_move,
            )
            clip = (
                Clip(result[0], lambda: still_current() and configured_commentator() == voice, 0.0, result[1])
                if result
                else None
            )
            if clip and voice == "duo_danny_nicole" and clip.category.startswith("opening_"):
                # Danny hat seine Eroeffnungsansage schon gezogen; Nicole darf genau darauf antworten.
                self.commentator.last_owner = None
                answer = self.dialogue(
                    [clip.category], voice, owner, still_current, ctx, finish=finish_current, bound=clip.path
                )
                self.commentator.last_owner = owner
                return answer or clip
            if clip and duo and self.dialogues.game == owner[0]:
                self.dialogues.said[clip.category] = owner[1]
            return clip or opening_talk()
        game, ply, revision = owner
        if game != self.game:
            self.game, self.last_ply, self.last_key = game, -99, None
            self.last_topic = None
            self.openings_said = set()
            self.last_piece_ply = -99
            self.topic_history = {}
        topic = tactics
        mate = early_mate(s) if standard_start else None
        opening_key = opening_category(opening) if standard_start and 2 <= ply <= 24 else None
        if mate and bank.get(mate):
            topic = mate
        elif (
            opening_key
            and bank.get(opening_key)
            and opening_key not in self.openings_said
            and len(self.openings_said) < (2 if rate == "high" else 1)
            and s
            and s.depth >= 10
            and not s.mate
            and s.mark not in BAD
            and s.cpl <= 85
            and tactics
            in (None, "center_pawn", "development", "quiet", "pawn_break", "isolated_undefended_pawn", "rook_semi_open")
        ):
            topic = opening_key
        fallback_gap = {"high": 8, "medium": 12, "low": 20}[rate]
        if topic in (None, "quiet") and ply >= 3 and ply - self.last_piece_ply >= fallback_gap:
            fallback = piece_observation(s)
            if fallback and bank.get(fallback):
                topic = fallback
        if not topic:
            return None
        slow = {"quiet", "advantage", "under_pressure"}
        gap = (6 if topic in slow else 2) if voice == "nicole" else (12 if topic == "quiet" else 4)
        if self.last_key == owner:
            return None
        key = (voice, topic)
        if rate == "high":
            # Keep the original, lively personality-dependent commentary mode.
            if topic != mate and ply - self.last_ply < gap:
                return None
            prior = getattr(self, "last_topic", None)
            if voice == "nicole" and prior and prior[:2] == key and ply - prior[2] < (12 if topic in slow else 4):
                return None
        elif topic != mate:
            rank = priority(topic)
            # Do not narrate the routine first few opening moves. A recognized
            # opening or genuine tactical event can still be announced.
            if rank == "routine" and standard_start and ply < 7:
                return None
            if rank == "urgent":
                gap, repeat = (2, 6) if rate == "medium" else (2, 10)
            elif rank == "motif":
                gap, repeat = (6, 12) if rate == "medium" else (10, 18)
            else:
                gap, repeat = (10, 20) if rate == "medium" else (18, 32)
                if voice == "hal":
                    gap += 2
            # Track all recently spoken categories, not just the immediately
            # preceding one: alternating advantage/development no longer spams.
            if ply - self.last_ply < gap or ply - self.topic_history.get(key, -99) < repeat:
                return None
        if bank:
            folder = ROOT / ("nicole-clips" if voice == "nicole" else "clips")
            group = bank.get(topic, [])
            if not group and topic in {*SACRIFICE_MOTIFS.values(), "exchange_sacrifice"}:
                group = bank.get("sound_sacrifice", [])
            names = (x["file"] for x in group)
        else:
            folder = ROOT / "clips"
            names = (f"{topic}-{i}.ogg" for i in range(1, 4))
        available = (name for name in names if Path(name).name == name and (folder / name).is_file())
        name = self.variants.draw(key, available)
        if name is None:
            LOG.debug("no %s clip for %s", voice, topic)
            return None
        file = folder / name
        self.last_key, self.last_ply = owner, ply
        self.last_topic = (voice, topic, ply)
        self.topic_history[key] = ply
        if topic.startswith("opening_"):
            self.openings_said.add(topic)
        if topic.startswith("piece_"):
            self.last_piece_ply = ply
        LOG.info("Narrator voice=%s queued topic=%s ply=%s revision=%s", voice, topic, ply, revision)

        def selected_voice():
            try:
                return str(json.loads(SETTINGS.read_text()).get("voice", "nicole")).strip().lower()
            except (OSError, ValueError, AttributeError):
                return None

        original_selection = selected_voice()
        return Clip(str(file), lambda: still_current() and selected_voice() == original_selection, 0.0, topic)

    def material_proposal(self, after, owner, still_current, *, strong=False, online=False):
        if online or not prefs()[0] or not still_current():
            return None
        # A committed owner may pass through Tutor delivery repeatedly; one
        # consideration, including a suppressed strong-event case, only.
        if getattr(self, "_material_seen_owner", None) == owner:
            return None
        self._material_seen_owner = owner
        if strong:
            return None
        event = material_observation(after)
        reminder = event is None
        if reminder and frequency() == "high":
            event = material_persistence(after)
        if event is None:
            return None
        # These authored lines describe actual material counts, not losing
        # evaluation, blame, a blunder or an inferred bad sacrifice.
        voice, bank = bank_selection()

        def selected_voice():
            try:
                return str(json.loads(SETTINGS.read_text()).get("voice", "nicole")).strip().lower()
            except (OSError, ValueError, AttributeError):
                return None

        selected = selected_voice()
        if selected == "duo_danny_nicole":
            clip = self.dialogue([event.topic], selected, owner, still_current, {"online": online})
            if clip:
                return clip
            # Virtual duo uses the exact Nicole authored material statement;
            # never draw a generic Danny line for an objective material event.
            try:
                bank = json.loads((ROOT / "nicole-clips" / "manifest.json").read_text())
            except (OSError, ValueError, TypeError, AttributeError):
                return None
            if not isinstance(bank, dict):
                return None
            voice = "nicole"
        elif voice != "nicole" or selected != "nicole":
            return None
        game, ply, revision = owner
        if self.game != game:
            self.game, self.last_ply, self.last_key = game, -99, None
            self.last_topic = None
            self.openings_said = set()
            self.last_piece_ply = -99
            self.topic_history = {}
        other_ply = self.commentator.last_ply if self.commentator.game == game else -999
        if self.last_key == owner or ply - max(self.last_ply, other_ply) < (6 if reminder else 2):
            return None
        if (
            reminder
            and ply
            - max(
                self.topic_history.get((voice, "material_white_behind"), -999),
                self.topic_history.get((voice, "material_black_behind"), -999),
            )
            < 14
        ):
            return None
        topic = event.topic
        key = (voice, topic)
        folder = ROOT / "nicole-clips"
        group = bank.get(topic, [])
        # A real selected exit is one Clip for the shared text/audio route.
        from browser_narrator import output_mode, exact_transcript

        transcript = lambda f: exact_transcript("nicole", str(f))
        paths = []
        for entry in group:
            name = entry.get("file", "")
            if not name or Path(name).name != name or not (folder / name).is_file():
                continue
            if output_mode() != "voice" and transcript(folder / name) != entry.get("text"):
                continue
            paths.append(name)
        name = self.variants.draw(key, paths)
        if name is None or not still_current():
            return None
        self.last_key, self.last_ply = owner, ply
        self.last_topic = (voice, topic, ply)
        self.topic_history[key] = ply
        LOG.info(
            "Narrator actual material topic=%s ply=%s deficit=%s delayed=%s",
            topic,
            ply,
            event.after_deficit,
            event.delayed,
        )
        return Clip(str(folder / name), lambda: still_current() and selected_voice() == selected, 0.0, topic)

    def generic_confirmed_proposal(self, owner, still_current, *, online=False, mark="", finish_current=None):
        voice = configured_commentator()
        if online or not voice or not prefs()[0] or not still_current():
            return None
        if voice == "duo_danny_nicole":
            # Ohne Analyse nur Neutrales. Ein einsames "Okay." nach einem Patzer sagt dieses Duo nicht.
            return self.dialogue(
                [{"??": "blunder", "?": "mistake"}.get(mark, "neutral" if owner[1] >= 6 else None)],
                voice,
                owner,
                still_current,
                {"online": online},
                finish=finish_current,
            )
        result = self.commentator.generic_confirmed(
            commentator_root(ROOT), voice, owner, still_current, frequency(), mark
        )
        clip = (
            Clip(result[0], lambda: still_current() and configured_commentator() == voice, 0.0, result[1])
            if result
            else None
        )
        return clip

    def idle_proposal(self, owner, still_current, *, online=False):
        voice = configured_commentator()
        if online or not voice or not prefs()[0] or not still_current():
            return None
        result = self.commentator.idle(commentator_root(ROOT), voice, owner, still_current, frequency())
        return (
            Clip(result[0], lambda: still_current() and configured_commentator() == voice, 0.0, result[1])
            if result
            else None
        )

    def player_idle_proposal(self, owner, still_current, color, analysis_valid, *, online=False, now=None):
        voice = configured_commentator()
        if online or not voice or not prefs()[0]:
            self.commentator.human_idle_owner = None
            return None
        try:
            long_comments = json.loads(SETTINGS.read_text()).get("long_comments", False) is True
        except (OSError, ValueError, AttributeError):
            long_comments = False
        picked = self.commentator.human_idle(
            commentator_root(ROOT), voice, owner, still_current, frequency(), color, analysis_valid, long_comments, now
        )
        clip = (
            Clip(picked[0], lambda: still_current() and configured_commentator() == voice, 0.0, picked[1])
            if picked
            else None
        )
        if clip and voice == "duo_danny_nicole":
            c = self.commentator
            keep = c.last_owner, c.last_ply
            c.last_owner = None
            talk = self.dialogue(
                ["idle"],
                voice,
                (owner[0], owner[1], ("idle", owner[2])),
                still_current,
                {"color": color, "online": online},
            )
            c.last_owner, c.last_ply = keep
            return talk or clip
        return clip

    def start_proposal(self, owner, still_current, *, online=False, explicit_new_game=False, finish_current=None):
        voice = configured_commentator()
        if online or not voice or not prefs()[0] or not still_current():
            return None
        if explicit_new_game and ("start", owner[0]) not in self.commentator.lifecycle and owner[1] == 0:
            clip = self.dialogue(["game_start"], voice, owner, still_current, {"online": online}, finish=finish_current)
            if clip:
                self.commentator.lifecycle.add(("start", owner[0]))
                return clip
        picked = self.commentator.start(commentator_root(ROOT), voice, owner, still_current)
        clip = (
            Clip(picked[0], lambda: still_current() and configured_commentator() == voice, 0.0, picked[1])
            if picked
            else None
        )
        return clip

    def end_proposal(self, owner, still_current, result, *, online=False):
        voice = configured_commentator()
        if online or not voice or not prefs()[0] or not still_current():
            return None
        if (
            voice == "duo_danny_nicole"
            and result not in ("ABORT", None)
            and ("end", owner[0]) not in self.commentator.lifecycle
        ):
            theme = {"MATE": "end_mate", "OUT_OF_TIME": "end_time"}.get(
                result,
                (
                    "end_draw"
                    if result
                    in ("DRAW", "STALEMATE", "INSUFFICIENT_MATERIAL", "SEVENTYFIVE_MOVES", "FIVEFOLD_REPETITION")
                    else "end_other"
                ),
            )
            # Der letzte Zug darf schon kommentiert sein; das Ende ist ein eigenes Ereignis.
            clip = self.dialogue(
                [theme], voice, (owner[0], owner[1], ("end", owner[2])), still_current, {"online": online}
            )
            if clip:
                self.commentator.lifecycle.add(("end", owner[0]))
                return clip
        picked = self.commentator.end(commentator_root(ROOT), voice, owner, still_current, result)
        return (
            Clip(picked[0], lambda: still_current() and configured_commentator() == voice, 0.0, picked[1])
            if picked
            else None
        )


PILOT = Narrator()
