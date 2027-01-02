"""Regression for Narrator commentary frequency, without audio assets."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging/narrator"))
from piconarrator import Narrator, Snapshot, frequency


def position(board, san, **kwargs):
    move = board.parse_san(san)
    after = board.copy()
    after.push(move)
    values = dict(mark="", score=25, cpl=10, mate=0, depth=18,
                  pv=(move,), prior=25, prior_depth=18)
    values.update(kwargs)
    return Snapshot(board.fen(), after.fen(), move.uci(), **values), after


class NarratorFrequency(unittest.TestCase):
    def test_default_and_invalid(self):
        for value, expected in ((None, "medium"), ("LOW", "low"),
                                ("medium", "medium"), ("high", "high"),
                                ("bad", "medium")):
            with patch("piconarrator.SETTINGS") as settings:
                settings.read_text.return_value = json.dumps(
                    {} if value is None else {"frequency": value})
                self.assertEqual(frequency(), expected)

    def test_opening_and_tactical_priority(self):
        line = "d4 d5 Nf3 Nf6 e3 e6 Bd3 Bd6 O-O O-O Nbd2 Nbd7 b3 b6 Bb2 Bb7 c4 c5 Rc1 Rc8 Qe2 Qe7 Rfd1 Rfd8"
        queen, _ = position(chess.Board("3r2k1/8/8/8/8/8/8/3Q2KR w - - 0 1"), "Rh2",
                            mark="??", score=-500, cpl=900,
                            pv=tuple(map(chess.Move.from_uci, ("h1h2", "d8d1", "g1g2"))))
        topics = ("center_pawn", "development", "piece_move_pawn", "castle", "fianchetto",
                  "pawn_chain", "piece_move_queen", "queen_loss")
        bank = {topic: [{"file": topic + ".ogg"}] for topic in topics}
        for voice in ("nicole", "hal"):
            counts = {}
            for rate in ("low", "medium", "high"):
                n = Narrator()
                board = chess.Board()
                plies = []
                with patch("piconarrator.frequency", return_value=rate), \
                     patch("piconarrator.prefs", return_value=(True, False)), \
                     patch("piconarrator.bank_selection", return_value=(voice, bank)), \
                     patch("pathlib.Path.is_file", return_value=True):
                    for san in line.split():
                        s, board = position(board, san)
                        ply = board.ply()
                        if ply % 2 and n.proposal(s, (1, ply, ply), lambda: True, False,
                                                   standard_start=True):
                            plies.append(ply)
                    counts[rate] = len(plies)
                    if rate != "high":
                        self.assertTrue(all(b - a >= (6 if rate == "medium" else 10)
                                            for a, b in zip(plies, plies[1:])))
                    # Do not suppress a concrete major material loss merely because
                    # the previous ordinary comment was recent.
                    owner = (1, 25, 25)
                    clip = n.proposal(queen, owner, lambda: True, False)
                    self.assertIsNotNone(clip)
                    self.assertEqual(clip.category, "queen_loss")
                    self.assertIsNone(n.proposal(queen, owner, lambda: True, False))
                    self.assertIsNotNone(n.proposal(queen, (2, 1, 1), lambda: True, False))
            self.assertLessEqual(counts["low"], counts["medium"])
            self.assertLess(counts["medium"], counts["high"])

    def test_repeated_motifs_are_throttled(self):
        s, _ = position(chess.Board(), "d4")
        bank = {"pin": [{"file": "pin.ogg"}]}
        for voice in ("nicole", "hal"):
            for rate, expected in (("low", 1), ("medium", 2), ("high", 3)):
                n = Narrator()
                with patch("piconarrator.frequency", return_value=rate), \
                     patch("piconarrator.prefs", return_value=(True, False)), \
                     patch("piconarrator.bank_selection", return_value=(voice, bank)), \
                     patch("piconarrator.choose", return_value="pin"), \
                     patch("pathlib.Path.is_file", return_value=True):
                    self.assertEqual(sum(n.proposal(s, (1, ply, ply), lambda: True, False)
                                         is not None for ply in (11, 17, 23)), expected)


if __name__ == "__main__":
    unittest.main()
