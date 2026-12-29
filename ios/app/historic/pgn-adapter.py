"""Resumable native V1.1 source on Pyodide; no native threads or audio playback."""

import ast, sys, types, json  # noqa: E401
from pathlib import Path
from pgn_host import send, audio
import audio_sync

bindings = {}
scope = {"__name__": "browser_pgn_engine", "__file__": "/home/pyodide/pgn_engine.py"}


class Music:
    filename = ""

    def __init__(self):
        self.generation = 0
        self.offset = 0
        self.absolute = 0
        self.state = "stopped"

    def load(self, name):
        self.filename = Path(name).name

    def _emit(self, action):
        same = scope.get("sync") is not None and getattr(scope["sync"], "markers", None) is not None
        b = bindings.get(self.filename, {}) if same else {}
        audio(
            action,
            self.filename,
            int(self.offset),
            self.generation,
            bool(same),
            b.get("source_sha256", ""),
            b.get("sha256", ""),
        )

    def play(self, start=0):
        self.generation += 1
        self.offset = float(start) * 1000
        self.absolute = self.offset
        self.state = "loading"
        self._emit("play")

    def pause(self):
        if self.state not in ("stopped", "error", "ended"):
            self.state = "paused"
            self._emit("pause")

    def unpause(self):
        if self.state == "paused":
            self.state = "loading"
            self._emit("resume")

    def stop(self):
        self._emit("stop")
        self.state = "stopped"
        self.generation += 1
        self.offset = self.absolute = 0

    def get_pos(self):
        if self.state in ("stopped", "error", "ended"):
            return -1
        return max(0, self.absolute - self.offset)

    def get_busy(self):
        return self.state not in ("stopped", "error", "ended", "paused")

    def receive(self, generation, absolute, state):
        if int(generation) != self.generation or self.state == "stopped":
            return
        if state not in ("loading", "playing", "buffering", "paused", "ended", "error", "blocked"):
            return
        value = float(absolute)
        if value >= 0:
            self.absolute = max(self.absolute, value)
        self.state = state


music = Music()
sys.modules["pygame"] = types.SimpleNamespace(
    error=RuntimeError, mixer=types.SimpleNamespace(init=lambda: None, get_init=lambda: True, music=music)
)


class BrowserAudioSync(audio_sync.AudioSync):
    def configure(self, index, pgn, audio_path, moves, max_guess):
        self.reset()
        if max_guess:
            raise ValueError("AudioSync requires max_guess=0; Guess remains ordinary replay")
        if not index or not audio_path:
            raise ValueError("audio and timestamp index required")
        name = Path(audio_path).name
        b = bindings.get(name)
        if not b or not b.get("source_sha256") or not b.get("sha256"):
            raise ValueError("verified private source/derived audio binding unavailable")
        self.markers, self.catchups = audio_sync.read_schedule(
            index, pgn, audio_path, moves, verified_audio_digest=b["source_sha256"]
        )
        self.path = audio_path


source = Path("/home/pyodide/pgn_engine.py").read_text()
tree = ast.parse(source)
loop = tree.body[-1]
assert isinstance(loop, ast.While) and isinstance(loop.test, ast.Constant) and loop.test.value is True
scope["print"] = lambda *args, **kw: send(" ".join(map(str, args)))


# Suppress only native stdin thread start, preserve every original UCI branch.
def is_thread_start(node):
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "start"
        and isinstance(node.value.func.value, ast.Call)
        and isinstance(node.value.func.value.func, ast.Attribute)
        and node.value.func.value.func.attr == "Thread"
    )


nodes = [n for n in tree.body[:-1] if not is_thread_start(n)]
assert len(nodes) == len(tree.body) - 2
exec(compile(ast.Module(nodes, []), "pgn_engine.py", "exec"), scope)
scope["AudioSync"] = BrowserAudioSync
scope["time"] = types.SimpleNamespace(time=scope["time"].time, sleep=lambda _: None)


class StepQueue:
    def __init__(self):
        self.line = None
        self.tick = False

    def get(self, timeout=None):
        if self.line is not None:
            line = self.line
            self.line = None
            return line
        if self.tick:
            self.tick = False
            raise scope["queue"].Empty()
        return None


commands = StepQueue()
scope["commands"] = commands
# Original continue/break retain semantics; next get returns None after a single command/tick.
step = ast.While(test=ast.Constant(True), body=loop.body + [ast.Break()], orelse=[])
body = compile(ast.fix_missing_locations(ast.Module([step], [])), "pgn_engine.py", "exec")


def _step(line):
    commands.line = line
    commands.tick = False
    exec(body, scope)


def handle(line):
    _step(line)


def tick():
    if scope.get("sync") is not None and scope["sync"].pending is not None:
        commands.line = None
        commands.tick = True
        exec(body, scope)


def delay(line):
    return (
        scope["think_time"]
        if line.startswith("go") and scope["move_counter"] > 0 and not scope.get("p_audio_sync")
        else 0
    )


def prepare_request():
    if not scope.get("p_audio_sync") or scope.get("sync_attempted"):
        return ""
    return json.dumps({"audio": Path(scope["p_audio_comment"]).name, "index": Path(scope["p_audio_index"]).name})


def set_binding(name, source_sha, derived_sha):
    bindings[name] = {"source_sha256": source_sha, "sha256": derived_sha}


def receive_clock(generation, position, state):
    music.receive(generation, position, state)


def sync_active():
    return scope.get("sync") is not None and scope["sync"].markers is not None
