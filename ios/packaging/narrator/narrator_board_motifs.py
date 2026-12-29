"""Position-derived commentary predicates. No second engine or search."""

import chess


def _file(square):
    return chess.square_file(square)


def _relative(square, side):
    rank = chess.square_rank(square)
    return rank if side else 7 - rank


def _neighbor_files(file):
    return range(max(0, file - 1), min(8, file + 2))


def _isolated_undefended(board, side, square):
    pawns = board.pieces_mask(chess.PAWN, side)
    return (
        board.piece_at(square) == chess.Piece(chess.PAWN, side)
        and not any(pawns & chess.BB_FILES[f] for f in _neighbor_files(_file(square)) if f != _file(square))
        and not board.attackers_mask(side, square)
    )


def _creates_isolated_undefended(before, after, move):
    side = before.turn
    for square in after.pieces(chess.PAWN, side):
        if not _isolated_undefended(after, side, square):
            continue
        # Compare the same pawn, not merely a newly occupied square.
        original = move.from_square if square == move.to_square else square
        if not _isolated_undefended(before, side, original):
            return True
    return False


def _passed(board, side, square):
    file = _file(square)
    ahead = lambda enemy: _relative(enemy, side) > _relative(square, side)
    return not any(
        _file(enemy) in _neighbor_files(file) and ahead(enemy) for enemy in board.pieces(chess.PAWN, not side)
    )


def _connected_passers(before, after, move):
    side = before.turn
    end = move.to_square
    if not _passed(after, side, end):
        return False
    start = move.from_square
    for other in after.pieces(chess.PAWN, side):
        if (
            abs(_file(other) - _file(end)) == 1
            and abs(_relative(other, side) - _relative(end, side)) <= 1
            and _passed(after, side, other)
        ):
            already = (
                abs(_file(other) - _file(start)) == 1
                and abs(_relative(other, side) - _relative(start, side)) <= 1
                and _passed(before, side, start)
                and _passed(before, side, other)
            )
            if not already:
                return True
    return False


def _breaks_into_lock(before, after, move):
    side = before.turn
    end = move.to_square
    enemy_pawn = chess.Piece(chess.PAWN, not side)
    own_pawn = chess.Piece(chess.PAWN, side)
    for contact in after.attacks(end):
        if before.piece_at(contact) != enemy_pawn:
            continue
        # A friendly pawn already had this enemy pawn blocked head-to-head.
        locked = contact + (-8 if side else 8)
        if 0 <= locked < 64 and before.piece_at(locked) == own_pawn:
            return True
    return False


def _central_distance(square):
    return min(abs(_file(square) - x) + abs(chess.square_rank(square) - y) for x in (3, 4) for y in (3, 4))


def concrete_motif(snapshot, before, move, after):
    """Return one new factual motif, after the caller validates snapshot and score."""
    side = before.turn
    start, end = move.from_square, move.to_square
    kind, victim = before.piece_type_at(start), before.piece_type_at(end)
    if before.is_en_passant(move):
        return "en_passant"
    if kind == victim == chess.QUEEN and len(snapshot.pv) > 1:
        reply = snapshot.pv[1]
        if reply.to_square == end and reply in after.legal_moves and after.is_capture(reply):
            return "queen_trade"
    if after.is_check() or before.is_check() or before.is_castling(move) or move.promotion or before.ply() < 8:
        return None
    if kind == chess.PAWN:
        if not before.is_capture(move) and not _passed(after, side, end) and _breaks_into_lock(before, after, move):
            return "pawn_break"
        if _connected_passers(before, after, move):
            return "connected_passers"
    if kind == chess.KING and not before.is_capture(move):
        if any(
            before.is_pinned(side, sq) and not after.is_pinned(side, sq)
            for sq in chess.SquareSet(after.occupied_co[side])
            if sq != end
        ):
            return "unpins_piece"
        heavy = chess.BB_EMPTY
        for color in (chess.WHITE, chess.BLACK):
            heavy |= after.pieces_mask(chess.QUEEN, color) | after.pieces_mask(chess.ROOK, color)
        if (
            not heavy
            and _relative(start, side) < 2 <= _relative(end, side)
            and _central_distance(end) < _central_distance(start)
        ):
            return "king_steps_up"
    if kind == chess.ROOK and _file(start) != _file(end):
        file_mask = chess.BB_FILES[_file(end)]
        if not after.pieces_mask(chess.PAWN, side) & file_mask:
            enemy = after.pieces_mask(chess.PAWN, not side) & file_mask
            targets = after.attacks_mask(end) & enemy
            if chess.popcount(enemy) == 1 and any(
                _relative(sq, side) > _relative(end, side) for sq in chess.scan_forward(targets)
            ):
                return "rook_semi_open"
    if _creates_isolated_undefended(before, after, move):
        return "isolated_undefended_pawn"
    return None


_FORK_POINTS = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
_FORK_TOPICS = {chess.PAWN: "fork_pawn", chess.BISHOP: "fork_bishop", chess.ROOK: "fork_rook"}


def _fork_capture_gain(board, move):
    """Conservative immediate material balance, including a legal recapture.

    Called only for legal captures on a fork target. Never credits a subsequent
    recapture by the player or a speculative continuation to rescue the tactic.
    """
    victim = board.piece_type_at(move.to_square)
    attacker = board.piece_type_at(move.from_square)
    if victim not in _FORK_POINTS or move.promotion:
        return 0
    value = _FORK_POINTS[victim]
    if attacker is None or value > _FORK_POINTS.get(attacker, 0):
        return value - _FORK_POINTS.get(attacker, 0)
    board.push(move)
    try:
        can_recapture = any(board.generate_legal_captures(to_mask=chess.BB_SQUARES[move.to_square]))
    finally:
        board.pop()
    return value - _FORK_POINTS[attacker] if can_recapture else value


def _fork_bites(board, end, targets, attacker, reply=None):
    """List legal, immediately profitable captures of the original targets."""
    if reply and reply.to_square == end:
        # A forked queen may take a protected rook. Then winning queen for
        # rook by recapture is still a consequence of this fork.
        if reply.from_square not in targets:
            return set()
        return {
            take
            for take in board.generate_legal_captures(to_mask=chess.BB_SQUARES[end])
            if _fork_capture_gain(board, take) > _FORK_POINTS.get(attacker, 0)
        }
    victims = chess.BB_EMPTY
    for square, piece in targets.items():
        # A forked queen can try to interpose and remain capturable at its
        # new square. Follow that piece rather than its old coordinates.
        if reply and square == reply.from_square:
            square = reply.to_square
        if board.piece_at(square) == piece:
            victims |= chess.BB_SQUARES[square]
    return {
        take
        for take in board.generate_legal_captures(chess.BB_SQUARES[end], victims)
        if _fork_capture_gain(board, take) > 0
    }


def _fork_material(board, pv, bites, reply_capture):
    """The played Tutor PV has to cash in a victim and stay material-positive."""
    if len(pv) < 3 or pv[2] not in bites:
        return False
    take = pv[2]
    base = board.copy(stack=False)
    starting_value = sum(
        value * (len(base.pieces(kind, base.turn)) - len(base.pieces(kind, not base.turn)))
        for kind, value in _FORK_POINTS.items()
    )
    side = base.turn

    # Compare against the board just after the move creating the fork, not a
    # position after the forked piece has already taken our attacking piece.
    starting_value += _FORK_POINTS.get(reply_capture, 0)

    for ply in pv[2:7]:
        if ply not in base.legal_moves:
            return False
        base.push(ply)
    value = sum(
        weight * (len(base.pieces(kind, side)) - len(base.pieces(kind, not side)))
        for kind, weight in _FORK_POINTS.items()
    )
    if len(pv) == 3 and base.turn != side:
        # Do not announce a prize from a PV truncated before a known recapture.
        if any(base.generate_legal_captures(to_mask=chess.BB_SQUARES[take.to_square])):
            value -= _FORK_POINTS.get(base.piece_type_at(take.to_square), 0)
    return value > starting_value


def fork_motif(snapshot, before, move, after, *, expanded):
    """Check actual post-move threats, with no second engine or new evaluation."""
    side, end = before.turn, move.to_square
    attacker = after.piece_type_at(end)
    if attacker is None or move.promotion or before.is_castling(move) or after.is_pinned(side, end):
        return None
    checking = end in after.checkers()
    if not expanded and (attacker != chess.KNIGHT or not checking):
        return None
    prior = before.attacks(move.from_square)
    targets = {
        sq: after.piece_at(sq)
        for sq in after.attacks(end)
        if after.color_at(sq) == after.turn
        and after.piece_type_at(sq) in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
    }
    if not targets or (not checking and len(targets) < 2):
        return None
    if not checking and not (set(targets) - set(prior)):
        return None
    if checking and after.king(after.turn) in prior and not (set(targets) - set(prior)):
        return None
    if not checking:
        quiet = after.copy(stack=False)
        quiet.turn = side
        quiet.ep_square = None
        # Discovered checks belong to their existing, separate motif.
        if after.is_check() or len(_fork_bites(quiet, end, targets, attacker)) < 2:
            return None

    trial = after.copy(stack=False)
    best_reply = snapshot.pv[1] if len(snapshot.pv) > 1 else None
    if best_reply is not None and best_reply not in after.legal_moves:
        return None
    won = False
    for reply in list(after.legal_moves):
        takes_attacker = reply.to_square == end
        # Exclude winning the opposite victim by chance after some unrelated
        # attacker captures our fork piece, including offensive en passant.
        if takes_attacker and reply.from_square not in targets:
            return None
        captured = chess.PAWN if after.is_en_passant(reply) else after.piece_type_at(reply.to_square)
        trial.push(reply)
        try:
            if not takes_attacker and trial.piece_at(end) != chess.Piece(attacker, side):
                return None
            bites = _fork_bites(trial, end, targets, attacker, reply)
            if not bites:
                return None
            if expanded and reply == best_reply:
                won = _fork_material(trial, snapshot.pv, bites, captured)
        finally:
            trial.pop()
    if won:
        return "fork_material"
    if attacker == chess.KNIGHT and checking:
        return "knight_fork"
    return _FORK_TOPICS.get(attacker, "fork_other")
