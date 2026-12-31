"""Small, read-only UCI artwork projection. No engine control or disk writes."""
import re
import json

# The public snapshot contains only specific chess configuration fields, not
# arbitrary engine string options, account credentials, file names or stderr.
SAFE_OPTIONS = {
    key.casefold(): key for key in (
        "Skill Level", "SearchWidth", "Historical Model", "Promotion Review",
        "Tactical Extension", "Linked Tactical Goals", "Adaptive Candidates",
        "Positional Goals", "Safety Net", "Safety Depth", "Safety Reserve",
        "Trace", "Trace Depth", "Threads", "Hash", "MultiPV", "UCI_Elo",
        "UCI_LimitStrength", "OwnBook", "Ponder",
    )
}
VALUE = re.compile(r"(?:true|false|-?\d{1,9})", re.I)
MOVE = r"(?:[a-h][1-8][a-h][1-8][qrbn]?|0000)"
MOVES = rf"(?: {MOVE})+"
POSITION = re.compile(
    rf"(?:startpos|fen [prnbqkPRNBQK1-8/]+ [wb] [KQkq-]+ (?:[a-h][1-8]|-) \d+ \d+)(?: moves{MOVES})?"
)
GO = re.compile(
    rf"go(?:(?: (?:depth|nodes|movetime|mate|wtime|btime|winc|binc|movestogo) \d+)|(?: infinite| ponder)|(?: searchmoves{MOVES}))*"
)
BESTMOVE = re.compile(rf"bestmove {MOVE}(?: ponder {MOVE})?")
INFO_DEPTH = re.compile(
    rf"info depth \d+(?: (?:seldepth|multipv|nodes|nps|time|hashfull|tbhits|cpuload) \d+| score (?:cp|mate) -?\d+(?: (?:upperbound|lowerbound))?| pv{MOVES})*"
)
# Only documented, structured trajectory records. Generic arbitrary info
# string, debugging text, and numeric-only options outside the safe list are
# intentionally omitted. A Pionier viewer receives real plans, not guesses.
TRACE = re.compile(
    r"info string (?:zone (?:white|black) |  chain \d+ (?:white|black) |"
    r"initial plan [a-h][1-8][a-h][1-8]|evaluation dM=|linked-fork [a-h][1-8]|"
    r"review ply=\d+ |review [a-h][1-8]|tree ply=\d+ |tree summary reviews=|"
    r"zones ply=\d+ |endgame |blocked plan |cleared plan |promotion review |"
    r"SafetyNet (?:keeps |replaces |final PV score |no safe replacement |incomplete;)|"
    r"plan [a-h][1-8])"
)


class UciArtwork:
    LIMIT = 24000
    LINE_LIMIT = 4096
    MAX_LINES = 700

    def __init__(self, *, pioneer_fun=False):
        # Caller must verify the installed same-signer viewer capability.
        self.pioneer_fun_enabled = pioneer_fun is True
        self.pioneer_fun = None
        self.options = {}
        self.position = "startpos"
        self.search = []
        self.last = []
        self.size = 0
        self.analysis = False
        self.buffer = b""
        self.discard_line = False

    def _option(self, name, value, *, default=False):
        canonical = SAFE_OPTIONS.get(name.casefold())
        if canonical is not None and VALUE.fullmatch(value):
            if default:
                self.options.setdefault(canonical, value)
            else:
                self.options[canonical] = value

    def _add(self, kind, line):
        cost = len(line.encode("utf-8")) + 32
        if cost > self.LINE_LIMIT:
            return
        if len(self.search) >= self.MAX_LINES or self.size + cost > self.LIMIT:
            # A verbose trace must not freeze depth, nodes, time and score.
            # New search figures and the completed move replace the latest
            # trace records; without any, the oldest search figures.
            if not (BESTMOVE.fullmatch(line) or INFO_DEPTH.fullmatch(line)):
                return
            while len(self.search) >= self.MAX_LINES or self.size + cost > self.LIMIT:
                index = next((i for i in range(len(self.search) - 1, -1, -1)
                              if self.search[i][1].startswith("info string ")), None)
                if index is None:
                    index = next((i for i, (sent, _) in enumerate(self.search) if sent == "out"), None)
                if index is None:
                    return
                _, old = self.search.pop(index)
                self.size -= len(old.encode("utf-8")) + 32
        self.search.append((kind, line))
        self.size += cost

    def _out_lines(self, data):
        # Drop oversized whole lines (not their suffixes), with fixed buffer
        # through arbitrary JNI pipe fragmentation.
        for segment in data.splitlines(keepends=True):
            ended = segment.endswith(b"\n")
            if not self.discard_line:
                if len(self.buffer) + len(segment) <= self.LINE_LIMIT:
                    self.buffer += segment
                else:
                    self.buffer = b""
                    self.discard_line = True
            if ended:
                if not self.discard_line:
                    yield self.buffer
                self.buffer = b""
                self.discard_line = False

    def feed(self, direction, data):
        parts = self._out_lines(data) if direction == "out" else data.splitlines()
        for raw in parts:
            if len(raw) > self.LINE_LIMIT:
                continue
            line = raw.decode("utf-8", "replace").strip()
            if direction == "in":
                m = re.fullmatch(r"setoption name (.+?) value (.+)", line, re.I)
                if m:
                    self._option(*m.groups())
                elif line == "ucinewgame":
                    self.search = []
                    self.last = []
                    self.size = 0
                    self.position = "startpos"
                    self.pioneer_fun = None
                elif line.startswith("position "):
                    pos = line[9:]
                    self.position = pos if POSITION.fullmatch(pos) else None
                elif GO.fullmatch(line):
                    self.analysis = bool(re.search(r"\b(infinite|ponder)\b", line))
                    self.search = []
                    self.size = 0
                    if self.position is not None:
                        self._add("in", "position " + self.position)
                    self._add("in", line)
            elif direction == "out":
                prefix = "info string pico-pioneer-fun "
                if self.pioneer_fun_enabled and line.startswith(prefix):
                    try:
                        obj = json.loads(line[len(prefix):])
                        fen = obj.get("fen")
                        cfg = obj.get("cfg")
                        entity = obj.get("entity")
                        if (obj.get("schema") == "pico.pioneer.fun.state"
                                and type(obj.get("rev")) is int
                                and type(obj.get("gameId")) is int
                                and isinstance(fen,str) and POSITION.fullmatch("fen "+fen)
                                and isinstance(cfg,dict)
                                and cfg.get("character") in ("off","fate","joker","provocateur","bragger","bluffer","adventurous","cautious","veteran","engineer","teacher","monk","strategist","fighter","artist","defender")
                                and cfg.get("strength") in (800,1000,1200,1600,2000,2200,2400)
                                and (entity is None or isinstance(entity,dict))
                                and type(obj.get("thinking")) is bool):
                            self.pioneer_fun = {k:obj.get(k) for k in ("rev","gameId","fen","cfg","entity","thinking","lastMove","evalCp","event")}
                    except (ValueError,TypeError,AttributeError):
                        pass
                    continue
                m = re.match(r"^option name (.+?) type (?:check|spin) default (\S+)(?: |$)", line, re.I)
                if m:
                    self._option(*m.groups(), default=True)
                elif self.search and (
                    INFO_DEPTH.fullmatch(line)
                    or BESTMOVE.fullmatch(line)
                    or (TRACE.match(line) and line.isascii() and all(32 <= ord(ch) < 127 for ch in line))
                ):
                    self._add("out", line)
                    if BESTMOVE.fullmatch(line) and not self.analysis:
                        self.last = list(self.search)

    def snapshot(self):
        # Both transcripts individually have strict byte and line ceilings.
        current = list(self.search)
        return {
            "options": dict(self.options),
            "lines": (self.last if self.last != current else []) + current,
            **({"pioneerFun": self.pioneer_fun} if self.pioneer_fun_enabled and self.pioneer_fun else {}),
        }
