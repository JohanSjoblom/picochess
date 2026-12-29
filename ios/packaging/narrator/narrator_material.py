"""Factual post-commit board material situation. Never an evaluation or search."""

import chess
from dataclasses import dataclass

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
MIN_DEFICIT = 3
MIN_WORSEN = 2


@dataclass(frozen=True)
class MaterialSituation:
    topic: str
    color: bool
    before_deficit: int
    after_deficit: int
    delayed: bool = False


def balance(board):
    """White minus black material, traditional pawn units, kings omitted."""
    return sum(
        value * (len(board.pieces(piece, chess.WHITE)) - len(board.pieces(piece, chess.BLACK)))
        for piece, value in VALUES.items()
    )


def _deficit(board, color):
    return -balance(board) if color else balance(board)


def _legal_prior(board):
    if not board.move_stack or not board.is_valid():
        return None
    b = board.copy(stack=2)
    m = b.pop()
    if not b.is_valid() or m not in b.legal_moves:
        return None
    return b, m


def _recapture_clears(bar, move, color, prior_deficit):
    # Conservative suppression only: a direct legal capture of the last mover
    # on the landing square would erase the new significant material deficit.
    # This is not a forecast and does not ask an engine or inspect PVs/scores.
    if bar.turn != color or not bar.piece_at(move.to_square):
        return False
    for m in bar.generate_legal_captures(to_mask=chess.BB_SQUARES[move.to_square]):
        b = bar.copy(stack=False)
        b.push(m)
        deficit = _deficit(b, color)
        if deficit < MIN_DEFICIT or deficit - prior_deficit < MIN_WORSEN:
            return True
    return False


def observe(after):
    """Return a factual event for a newly committed, clearly changed deficit."""
    if type(after) is not chess.Board or not after.move_stack or not after.is_valid() or after.is_game_over():
        return None
    prev = _legal_prior(after)
    if not prev:
        return None
    before, move = prev
    white_diff = balance(after)
    if abs(white_diff) < MIN_DEFICIT:
        return None
    color = chess.BLACK if white_diff > 0 else chess.WHITE
    deficit = abs(white_diff)
    old = _deficit(before, color)
    topic = "material_white_behind" if color else "material_black_behind"
    if deficit - old >= MIN_WORSEN:
        if _recapture_clears(after, move, color, old):
            return None
        return MaterialSituation(topic, color, max(0, old), deficit)
    # If the previous moment was conservatively held for an equalizing legal
    # recapture but that side made a different actual move, confirm the
    # persistent new material situation on this committed board instead.
    prev2 = _legal_prior(before)
    if prev2 and old >= MIN_DEFICIT:
        before2, prev_move = prev2
        old2 = _deficit(before2, color)
        if (
            deficit - old2 >= MIN_WORSEN
            and old - old2 >= MIN_WORSEN
            and _recapture_clears(before, prev_move, color, old2)
        ):
            return MaterialSituation(topic, color, max(0, old2), deficit, True)
    return None


def persistent(after, span=14):
    """High-only reminder candidate: same side at least 3 down for 14 commits."""
    if type(after) is not chess.Board or not after.is_valid() or after.is_game_over() or len(after.move_stack) < span:
        return None
    diff = balance(after)
    if abs(diff) < MIN_DEFICIT:
        return None
    color = chess.BLACK if diff > 0 else chess.WHITE
    b = after.copy(stack=span)
    for _ in range(span):
        b.pop()
        if _deficit(b, color) < MIN_DEFICIT:
            return None
    return MaterialSituation("material_white_behind" if color else "material_black_behind", color, abs(diff), abs(diff))
