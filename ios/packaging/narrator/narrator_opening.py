"""Interpret PicoTutor's opening label; never recognise by replaying a second book."""

import re
import unicodedata
import chess

FAMILIES = (
    ("grunfeld", ("grunfeld", "gruenfeld")),
    ("pirc", ("pirc",)),
    ("alekhine", ("alekhine",)),
    ("vienna", ("vienna",)),
    ("reti", ("reti",)),
    ("colle", ("colle", "queens pawn colle", "queen s pawn colle")),
    ("budapest", ("budapest",)),
    ("evans", ("evans gambit", "italian evans gambit")),
    ("scandinavian", ("scandinavian", "center counter", "centre counter")),
    ("caro_kann", ("caro kann",)),
    ("french", ("french",)),
    ("ruy_lopez", ("ruy lopez", "spanish")),
    ("italian", ("italian", "giuoco piano", "giuoco pianissimo", "two knights defence", "two knights defense")),
    ("scotch", ("scotch",)),
    ("petrov", ("petrov", "petroff", "russian game")),
    ("kings_gambit", ("king s gambit", "kings gambit", "king s bishop s gambit")),
    ("queens_gambit", ("queen s gambit", "queens gambit", "qgd", "qga")),
    ("slav", ("slav", "semi slav")),
    ("london", ("london", "queens pawn london", "queen s pawn london")),
    ("english", ("english", "anglo indian")),
    ("nimzo", ("nimzo indian", "nimzoindian")),
    ("kings_indian", ("king s indian defence", "king s indian defense", "kings indian", "king s indian")),
    ("dutch", ("dutch",)),
    ("catalan", ("catalan",)),
)


def prefix(name, pattern):
    return name == pattern or name.startswith(pattern + " ")


def opening_category(info):
    if not info or not info[1] or not info[3]:
        return None
    _, raw, _, _ = info
    ascii_name = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    name = " ".join(re.findall(r"[a-z0-9]+", ascii_name.lower()))
    if prefix(name, "sicilian"):
        if "najdorf" in name:
            return "opening_najdorf"
        if re.search(r"\bdragon\b", name):
            return "opening_dragon"
        if re.search(r"\b(sveshnikov|pelikan)\b", name):
            return "opening_sveshnikov"
        return "opening_sicilian"
    if re.match(r"^(spanish|ruy lopez)( ruy lopez)? berlin( |$)", name):
        return "opening_berlin"
    if prefix(name, "english symmetrical") or prefix(name, "symmetrical english"):
        return "opening_english_sym"
    if name in ("queen s pawn mason variation", "queens pawn mason variation") or re.match(
        r"^(indian|neo kings indian|neo king s indian|queen s pawn|queens pawn|d pawn) london( |$)", name
    ):
        return "opening_london"
    if prefix(name, "king s indian attack"):
        return None
    if re.match(r"^(qgd|queen s gambit declined|queens gambit declined) (semi slav|slav)( |$)", name):
        return "opening_slav"
    for topic, aliases in FAMILIES:
        if any(prefix(name, a) for a in aliases):
            return "opening_" + topic
    return None


def quick_mate(after, last):
    if not after.is_checkmate() or last is None:
        return None
    p = after.piece_at(last.to_square)
    if (
        after.ply() == 4
        and p == chess.Piece(chess.QUEEN, chess.BLACK)
        and last == chess.Move.from_uci("d8h4")
        and after.king(chess.WHITE) == chess.E1
        and after.piece_at(chess.G4) == chess.Piece(chess.PAWN, chess.WHITE)
        and any(after.piece_at(x) == chess.Piece(chess.PAWN, chess.WHITE) for x in (chess.F3, chess.F4))
    ):
        return "opening_fools_mate"
    if (
        7 <= after.ply() <= 9
        and p == chess.Piece(chess.QUEEN, chess.WHITE)
        and last.to_square == chess.F7
        and after.king(chess.BLACK) == chess.E8
        and after.piece_at(chess.C4) == chess.Piece(chess.BISHOP, chess.WHITE)
        and chess.F7 in after.attacks(chess.C4)
    ):
        return "opening_scholars_mate"
    if (
        after.ply() <= 17
        and p == chess.Piece(chess.KNIGHT, chess.WHITE)
        and last.to_square == chess.D5
        and after.king(chess.BLACK) == chess.E7
        and after.piece_at(chess.F7) == chess.Piece(chess.BISHOP, chess.WHITE)
        and after.piece_at(chess.E5) == chess.Piece(chess.KNIGHT, chess.WHITE)
        and not after.pieces(chess.QUEEN, chess.WHITE)
    ):
        return "opening_legals_mate"
    return None


def early_mate(s):
    if not s:
        return None
    try:
        b = chess.Board(s.before)
        m = chess.Move.from_uci(s.move)
        if b.ply() > 16 or m not in b.legal_moves:
            return None
        b.push(m)
        if b.fen() != s.after:
            return None
        if found := quick_mate(b, m):
            return found
        if not s.mate or not s.pv or m != s.pv[0]:
            return None
        for reply in s.pv[1:6]:
            if reply not in b.legal_moves:
                return None
            b.push(reply)
            if b.is_checkmate():
                return quick_mate(b, reply)
    except (ValueError, TypeError):
        return None
    return None
