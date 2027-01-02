"""A long trace must never freeze the search figures of the engine artwork."""
import re
import sys

sys.path.insert(0, "app/src/main/python")
from android_uci_artwork import UciArtwork


def start(position="startpos"):
    art = UciArtwork()
    for line in ("ucinewgame", "position " + position, "go movetime 5000"):
        art.feed("in", (line + "\n").encode())
    return art


def out(art, line):
    art.feed("out", (line + "\n").encode())
    assert art.size <= art.LIMIT and len(art.search) <= art.MAX_LINES
    assert art.size == sum(len(x.encode()) + 32 for _, x in art.search)


def nodes(art):
    found = [re.search(r" nodes (\d+)", x) for _, x in art.snapshot()["lines"] if x.startswith("info depth ")]
    return int(found[-1][1]) if found else None


def info(depth, count):
    return f"info depth {depth} seldepth {depth} score cp 10 nodes {count} time 100 nps 500 pv e7e5"


def test():
    trace = "info string tree ply=0 e7e5 " + "x" * 60
    # No figures yet, small and very large counts.
    art = start()
    assert nodes(art) is None
    for count in (0, 9, 1111, 6104, 987654321012):
        out(art, info(4, count))
        assert nodes(art) == count
    # Both bounds: many bytes and many lines.
    for line in (trace, "info string endgame a"):
        art = start()
        for i in range(2000):
            out(art, line)
            if i % 50 == 0:
                out(art, info(1 + i // 50, 1000 + i))
                assert nodes(art) == 1000 + i
        out(art, "bestmove e7e5")
        shown = art.snapshot()["lines"]
        assert shown[-1][1] == "bestmove e7e5" and nodes(art) == 2950
        assert shown[0][1] == "position startpos" and shown[1][1] == "go movetime 5000"
        assert not any(x.startswith("info string ") for _, x in shown)
        # Private algorithm traces are parsed only by the engine package.
    # Only figures, no trace: the newest one always wins.
    art = start()
    for i in range(1500):
        out(art, info(1, i))
        assert nodes(art) == i
    out(art, "bestmove e7e5")
    assert nodes(art) == 1499
    # New Game clears everything, a new search does not show old figures as its own.
    art.feed("in", b"ucinewgame\n")
    assert art.snapshot()["lines"] == [] and nodes(art) is None
    print("PASS: figures stay current with long traces, large counts, no counts and after New Game")


if __name__ == "__main__":
    test()
