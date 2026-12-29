"""Private PGN marker controller. Audio position derives from playback samples, not wall time alone."""

import hashlib
import json
import math
import time
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _finite_ms(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def read_schedule(index, pgn, audio, moves, verified_audio_digest=None):
    """Schema 1 ordinary spoken markers; schema 2 explicit editorial catch-ups.
    Catch-up plies have NO individual time_ms: one observed anchor owns the group.
    validated audio digest may be supplied by an authorized browser media binding.
    """
    data = json.loads(Path(index).read_text(encoding="utf-8"))
    schema = data.get("schema")
    if (
        schema not in (1, 2)
        or data.get("pgn_sha256") != sha256(pgn)
        or data.get("audio_sha256") != (verified_audio_digest or sha256(audio))
    ):
        raise ValueError("index schema or exact PGN/audio SHA256 mismatch")
    rows = data.get("markers")
    if not isinstance(rows, list) or not moves or len(rows) != len(moves) or data.get("unmatched"):
        raise ValueError("incomplete timestamp index; all PGN plies required")
    groups, by_ply = {}, {}
    if schema == 2:
        raw = data.get("catchups")
        if not isinstance(raw, list) or not raw:
            raise ValueError("schema 2 requires explicit editorial catchups")
        for group in raw:
            if not isinstance(group, dict):
                raise ValueError("invalid catchup object")
            key, first, last, ms = (group.get(k) for k in ("id", "first_ply", "last_ply", "anchor_ms"))
            if (
                not isinstance(key, str)
                or not key
                or key in groups
                or type(first) is not int
                or type(last) is not int
                or not (1 <= first <= last < len(moves))
                or not _finite_ms(ms)
            ):
                raise ValueError("invalid catchup range/anchor; terminal catchup unsupported")
            if (
                not isinstance(group.get("source_provenance"), str)
                or not group["source_provenance"].strip()
                or not isinstance(group.get("reason"), str)
                or not group["reason"].strip()
            ):
                raise ValueError("catchup must identify observed anchor and reason")
            groups[key] = (key, first - 1, last - 1, float(ms))
            for n in range(first - 1, last):
                if n in by_ply:
                    raise ValueError("overlapping catchups")
                by_ply[n] = groups[key]
    elif data.get("catchups"):
        raise ValueError("schema 1 cannot contain catchups")
    result, last_ms = [], -1.0
    for i, (row, move) in enumerate(zip(rows, moves), 1):
        if row.get("ply") != i or row.get("uci") != move:
            raise ValueError(f"invalid marker at ply {i}")
        group = by_ply.get(i - 1)
        if group:
            if row.get("catchup") != group[0] or row.get("time_ms") is not None:
                raise ValueError(f"catchup ply {i} must have group only, not historical timestamp")
            ms = group[3]
            result.append(None)
        else:
            ms = row.get("time_ms")
            if row.get("catchup") is not None or not _finite_ms(ms):
                raise ValueError(f"invalid ordinary marker at ply {i}")
            result.append(float(ms))
        if ms < last_ms:
            raise ValueError(f"non-monotone marker/catchup anchor at ply {i}")
        last_ms = ms
    return result, by_ply


def read_index(index, pgn, audio, moves, verified_audio_digest=None):
    """Keep the former numeric schema-1 API strict. Schema-2 callers use read_schedule."""
    rows, groups = read_schedule(index, pgn, audio, moves, verified_audio_digest)
    if groups:
        raise ValueError("explicit catchup requires AudioSync read_schedule support")
    return rows


class PlaybackClock:
    """Pause-aware sample clock. Pygame get_pos is relative to each play(), so
    a seek establishes a track offset; pause/resume rebase sample differences."""

    def __init__(self, music):
        self.music = music
        self.started = False
        self.paused = False
        self.base_ms = 0.0
        self.sample_ms = 0.0
        self.wall = 0.0
        self.high_ms = 0.0

    def start(self, path, offset_ms=0.0):
        self.music.load(str(path))
        self.music.play(start=offset_ms / 1000)
        self.started, self.paused = True, False
        self.base_ms = self.high_ms = float(offset_ms)
        self.sample_ms = max(0, self.music.get_pos())
        self.wall = time.monotonic()

    def position(self):
        if not self.started or self.paused:
            return self.high_ms
        reported = self.music.get_pos()
        if reported >= 0:
            delta = max(0.0, reported - self.sample_ms)
        elif self.music.get_busy():
            delta = max(0.0, (time.monotonic() - self.wall) * 1000)
        else:
            return self.high_ms
        self.high_ms = max(self.high_ms, self.base_ms + delta)
        return self.high_ms

    def pause(self):
        if self.started and not self.paused:
            self.position()
            self.music.pause()
            self.paused = True

    def resume(self):
        if self.started and self.paused:
            self.music.unpause()
            self.base_ms = self.high_ms
            self.sample_ms = max(0, self.music.get_pos())
            self.wall = time.monotonic()
            self.paused = False

    def stop(self):
        if self.started:
            self.music.stop()
        self.started = self.paused = False
        self.base_ms = self.sample_ms = self.high_ms = 0.0

    def ended(self):
        return self.started and not self.paused and not self.music.get_busy() and self.music.get_pos() < 0


class AudioSync:
    def __init__(self, music):
        self.clock = PlaybackClock(music)
        self.markers = None
        self.catchups = {}
        self.active_catchup = None
        self.awaiting_catchup_confirmation = False
        self.path = None
        self.pending = None
        self.last_issued = 0
        self.reason = ""
        self.generation = 0

    def reset(self):
        self.clock.stop()
        self.markers = self.pending = None
        self.catchups = {}
        self.active_catchup = None
        self.awaiting_catchup_confirmation = False
        self.last_issued = 0
        self.reason = ""
        self.generation += 1

    def configure(self, index, pgn, audio, moves, max_guess):
        self.reset()
        if max_guess:
            raise ValueError("AudioSync requires max_guess=0; Guess remains ordinary replay")
        if not index or not audio:
            raise ValueError("audio and timestamp index required")
        self.markers, self.catchups = read_schedule(index, pgn, audio, moves)
        self.path = audio

    def _anchor(self, i):
        group = self.catchups.get(i)
        return group[3] if group else self.markers[i]

    def _offset(self, ply_index):
        return self._anchor(ply_index - 1) if ply_index else 0

    def begin(self, ply_index):
        if self.pending is not None:
            raise ValueError("go already pending")
        if self.awaiting_catchup_confirmation:
            raise ValueError("catchup move awaiting confirmed position")
        if self.markers is None or not 0 <= ply_index < len(self.markers):
            return False
        group = self.catchups.get(ply_index)
        if not self.clock.started:
            self.clock.start(self.path, self._offset(ply_index))
        # The next go follows the previous UCI move's physical/core confirmation.
        # Keep audio paused for the entire catch-up group, including last issued
        # move until a following go. No extra moves are emitted without go.
        if self.active_catchup is not None and (not group or group[0] != self.active_catchup):
            self.active_catchup = None
        if self.clock.paused and self.active_catchup is None:
            self.clock.resume()
        self.pending = (self.generation, ply_index)
        return True

    def due(self):
        if self.pending is None:
            return False
        gen, i = self.pending
        if gen != self.generation:
            self.pending = None
            return False
        group = self.catchups.get(i)
        if group and self.active_catchup == group[0]:
            return True
        if self.clock.position() >= self._anchor(i):
            if group:
                self.clock.pause()
                self.active_catchup = group[0]
            return True
        if self.clock.ended():
            raise RuntimeError(f"audio ended before marker at ply {i+1}")  # noqa: E226
        return False

    def issued(self):
        if self.pending:
            _, i = self.pending
            self.last_issued = i + 1
            self.awaiting_catchup_confirmation = i in self.catchups
        self.pending = None

    def reposition(self, ply_index, confirmed=True):
        """Actual PGN position is authoritative. Rewind soundtrack on takeback,
        but never seek forward just because the physical board is catching up."""
        self.pending = None
        self.generation += 1
        if not confirmed:
            return
        self.awaiting_catchup_confirmation = False
        if self.markers is not None and self.clock.started and ply_index < self.last_issued:
            offset = self._offset(ply_index)
            self.active_catchup = None
            was_paused = self.clock.paused
            self.clock.start(self.path, offset)
            if was_paused:
                self.clock.pause()
        self.last_issued = ply_index

    def pause(self):
        self.clock.pause()
