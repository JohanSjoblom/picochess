import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
ENGINE = REPO / "engines" / "pgn_engine" / "pgn_engine.py"


def pgn_games(*whites):
    return "".join(f'[White "{white}"]\n[Black "B"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n\n' for white in whites)


class TestPgnEngineGameRotation(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cwd = Path(temporary.name)
        self.pgn = self.cwd / "games.pgn"
        self.pgn.write_text(pgn_games("W1", "W2", "W3"))
        env = dict(os.environ, SDL_AUDIODRIVER="dummy", PYGAME_HIDE_SUPPORT_PROMPT="1")
        self.proc = subprocess.Popen(
            [sys.executable, str(ENGINE)],
            cwd=self.cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(self.proc.wait, 10)
        self.addCleanup(self.proc.kill)
        self.send("uci")
        self.send(f"setoption name pgn_game_file value {self.pgn}")
        self.send("setoption name game_sequence value backward")

    def send(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def ready(self):
        self.send("isready")
        while (line := self.proc.stdout.readline()).strip() != "readyok":
            self.assertTrue(line, "engine exited before readyok")

    def next_white(self):
        # Picochess pings isready before every ucinewgame to the PGN Replay engine.
        self.ready()
        self.send("ucinewgame")
        self.ready()
        # play the game; ucinewgame before the first moves restarts the same game
        self.send("position startpos moves e2e4 e7e5")
        info = (self.cwd / "pgn_game_info.txt").read_text()
        return next(line.split("=", 1)[1] for line in info.splitlines() if line.startswith("PGN_White="))

    def test_backward_rotation_survives_isready_before_each_new_game(self):
        self.assertEqual([self.next_white() for _ in range(4)], ["W3", "W2", "W1", "W3"])

    def test_forward_rotation_plays_each_game_in_file_order(self):
        self.send("setoption name game_sequence value forward")
        self.assertEqual([self.next_white() for _ in range(4)], ["W1", "W2", "W3", "W1"])

    def test_rewritten_file_is_reloaded(self):
        self.assertEqual(self.next_white(), "W3")
        self.pgn.write_text(pgn_games("N1", "N2"))
        self.assertEqual(self.next_white(), "N2")

    def test_missing_file_reports_file_error(self):
        self.pgn.unlink()
        self.ready()
        self.send("ucinewgame")
        self.ready()
        info = (self.cwd / "pgn_game_info.txt").read_text()
        self.assertIn("PGN_GAME=File-Error", info)
        self.assertIn("PGN_White_ELO=?", info)

    def assert_no_game_reported(self):
        self.ready()
        self.send("ucinewgame")
        self.ready()
        self.assertIn("PGN_GAME=File-Error", (self.cwd / "pgn_game_info.txt").read_text())

    def test_empty_file_reports_file_error(self):
        self.pgn.write_text("")
        self.assert_no_game_reported()

    def test_empty_file_in_random_sequence_reports_file_error(self):
        self.send("setoption name game_sequence value random")
        self.pgn.write_text("")
        self.assert_no_game_reported()

    def test_file_rewritten_empty_reports_file_error(self):
        self.assertEqual(self.next_white(), "W3")
        self.pgn.write_text("")
        self.assert_no_game_reported()


if __name__ == "__main__":
    unittest.main()
