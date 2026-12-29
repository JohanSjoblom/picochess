"""Private genuine recorded commentary banks; independent from ordinary PicoTalker voice."""

import json, os, hashlib, re, unicodedata  # noqa: E401
from time import monotonic
from pathlib import Path
from random import Random
from functools import lru_cache

DUO = "duo_yasser_john"
DUO_MEMBERS = ("yasser", "zugaddict")
DUO_DANNY_NICOLE = "duo_danny_nicole"
DUOS = {DUO: DUO_MEMBERS, DUO_DANNY_NICOLE: ("danny", "nicole")}


def _nicole_root():
    # Existing generated private voice package, or explicit platform/test folder.
    p = os.environ.get("PICOCHESS_NICOLE_ROOT")
    return Path(p).expanduser().resolve() if p else (Path(__file__).parent / "nicole-clips").resolve()


@lru_cache(maxsize=2)
def _nicole_duo_bank():
    try:
        # Exact source hashes pinned in staged index; never re-label a different recording.
        payload = json.loads((_nicole_root() / "nicole_duo_assets.json").read_text())
        return payload["bank"] if payload.get("schema") == 1 else {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {}


VOICES = ("dmitri", "maurice", "yasser", "zugaddict", "danny", "duo_yasser_john", "duo_danny_nicole")
RATES = {"low": (18, 0.10), "medium": (10, 0.20), "high": (2, 0.65)}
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
POSITIVE = {
    "fork_material",
    "fork_bishop",
    "fork_rook",
    "fork_pawn",
    "fork_other",
    "knight_fork",
    "pin",
    "safe_check",
    "double_check",
    "discovered_check",
    "sound_sacrifice",
    "bishop_sacrifice",
    "knight_sacrifice",
    "queen_sacrifice",
    "rook_sacrifice",
    "exchange_sacrifice",
    "passed_pawn",
    "protected_passer",
    "connected_passers",
    "rook_open",
    "rook_semi_open",
    "rook_seventh",
    "development",
    "castle",
    "castle_opposite",
    "center_pawn",
    "recovery",
}


def root(asset_root):
    p = os.environ.get("PICOCHESS_COMMENTATOR_ROOT")
    if p:
        return Path(p).expanduser().resolve()
    bundled = Path(asset_root) / "commentators"
    if bundled.is_dir():
        return bundled.resolve()
    return (
        Path.home()
        / "Desktop/PicoChess Engine Collection/05 - Source and build packages/Common-Resource-Restore-PRIVATE/Commentators-PRIVATE-REVIEW"
    ).resolve()


@lru_cache(maxsize=16)
def _read(r, voice, name):
    base = Path(r)
    folder = base / "original" / voice
    if voice == "danny":
        folder = base / "Danny-Rensch-PRIVATE-ONLY"
    try:
        x = json.loads((folder / name).read_text())
        return x if isinstance(x, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


@lru_cache(maxsize=12)
def _duo_merge(r, name, voice=DUO):
    merged = {}
    for member in DUOS[voice]:
        source = (
            (_nicole_duo_bank() if name == "manifest.json" else {})
            if member == "nicole"
            else _read(str(r), member, name)
        )
        for topic, entries in source.items():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict):
                    # Never mutate a cached source entry. The tag is private routing metadata.
                    merged.setdefault(topic, []).append(dict(entry, _duo_voice=member))
    return merged


def bank(r, voice):
    return _duo_merge(r, "manifest.json", voice) if voice in DUOS else _read(str(r), voice, "manifest.json")


def optional(r, voice):
    return _duo_merge(r, "optional-pools.json", voice) if voice in DUOS else _read(str(r), voice, "optional-pools.json")


def enabled(r, voice):
    if voice in DUOS:
        # Both genuine banks required. Nicole is a private authored-script pack, not a downloaded commentator.
        return all(
            (_nicole_root().is_dir() and bool(_nicole_duo_bank())) if member == "nicole" else enabled(r, member)
            for member in DUOS[voice]
        )
    return voice in VOICES and bool(bank(r, voice) or optional(r, voice))


@lru_cache(maxsize=2048)
def _file_verified(path, expected, size, mtime_ns):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected
    except OSError:
        return False


def _safe_path(r, voice, e):
    if voice in DUOS:
        duo = voice
        voice = e.get("_duo_voice")
        if voice not in DUOS[duo]:
            return None
        if voice == "nicole":
            base = _nicole_root()
            f = e.get("file", "")
            if not f or Path(f).name != f:
                return None
            p = (base / f).resolve()
            if not p.is_relative_to(base) or p.suffix.lower() != ".ogg" or not p.is_file():
                return None
            expected = e.get("source_sha256")
            try:
                st = p.stat()
            except OSError:
                return None
            return p if expected and _file_verified(str(p), expected, st.st_size, st.st_mtime_ns) else None
    base = Path(r).resolve()
    rel = e.get("relative_file")
    if rel is None:
        f = e.get("file", "")
        if Path(f).name != f:
            return None
        rel = f"original/{voice}/{f}"
    if voice == "danny":
        rel = "Danny-Rensch-PRIVATE-ONLY/" + rel
    p = (base / rel).resolve()
    if not p.is_relative_to(base) or p.suffix.lower() not in (".ogg", ".mp3") or not p.is_file():
        return None
    expected = e.get("derived_sha256") or e.get("source_sha256")
    try:
        stat = p.stat()
    except OSError:
        return None
    if not expected or not _file_verified(str(p), expected, stat.st_size, stat.st_mtime_ns):
        return None
    return p


class Commentator:
    def __init__(self, rng=None):
        self.rng = rng or Random()
        self.game = None
        self.last_ply = -999
        self.last_owner = None
        self.history = {}
        self.decks = {}
        self.last = None
        self.lifecycle = set()
        self.human_idle_owner = None
        self.human_idle_since = 0
        self.last_generic_attempt_owner = None

    def reset(self, game):
        if self.game != game:
            self.game = game
            self.last_ply = -999
            self.last_owner = None
            self.history = {}
            self.lifecycle = set()
            self.last_generic_attempt_owner = None

    def _draw(self, r, voice, topic, group):
        # Text-only excludes unavailable captions before shuffle; ordinary voice and both unchanged.
        from browser_narrator import caption_eligible

        group = [e for e in group if caption_eligible(e)]
        options = {str(p): e for e in group if (p := _safe_path(r, voice, e))}
        if voice == DUO_DANNY_NICOLE:
            # Ausformulierte Saetze hoechstens einmal je Partie; kurze Ausrufe duerfen wiederkommen.
            if getattr(self, "_once_game", None) != self.game:
                self._once_game = self.game
                self._once = set()
            options = {p: e for p, e in options.items() if p not in self._once}
        if voice in DUOS:
            if not enabled(r, voice):
                return None
            members = DUOS[voice]
            previous = getattr(self, "_duo_last_by_voice", {}).get(voice)
            available = {entry.get("_duo_voice") for entry in options.values()}
            # First Danny or Yasser. Alternate exact eligible speaker only when both support the same topic.
            preference = next((m for m in members if m in available and m != previous), None)
            member = preference or next((m for m in members if m in available), None)
            if member is None:
                return None
            options = {p: entry for p, entry in options.items() if entry.get("_duo_voice") == member}
            key = (voice, topic, member)  # independent shuffle decks, shared global owner/cooldown
        else:
            key = (voice, topic)
        cur = tuple(sorted(options))
        if not cur:
            return None
        known, left = self.decks.get(key, ((), []))
        if known != cur or not left:
            left = list(cur)
            self.rng.shuffle(left)
            if len(left) > 1 and self.last == left[-1]:
                left[0], left[-1] = left[-1], left[0]
            self.decks[key] = (cur, left)
        self.last = left.pop()
        if voice == DUO_DANNY_NICOLE and options[self.last].get("_duo_voice") == "nicole":
            self._once.add(self.last)
        if voice in DUOS:
            if not hasattr(self, "_duo_last_by_voice"):
                self._duo_last_by_voice = {}
            self._duo_last_by_voice[voice] = member
            if voice == DUO:
                self._duo_last = member  # legacy diagnostic
        return self.last

    def _allowed(self, e, s, watcher, san=None, *, topic=None, opening=None, standard_start=False, first_move=None):
        from browser_narrator import caption_eligible

        if not caption_eligible(e):
            return False
        if e.get("_duo_voice") == "nicole" and topic and topic.startswith("opening_"):
            from narrator_opening import opening_category

            if (
                not standard_start
                or not opening
                or len(opening) < 4
                or not opening[3]
                or opening_category(opening) != topic
                or (opening[0], opening[1]) in self.lifecycle
            ):
                return False
        q = e.get("requires", {})
        score = getattr(s, "score", None)
        mark = getattr(s, "mark", None)
        cpl = getattr(s, "cpl", None)
        if "score_min_cp" in q and (score is None or score < q["score_min_cp"]):
            return False
        if "score_max_cp" in q and (score is None or score > q["score_max_cp"]):
            return False
        if q.get("mark") and mark != q["mark"]:
            return False
        if q.get("watcher_already_announced") is False and watcher:
            return False
        if q.get("good_move_confirmed") and (mark in ("?", "??", "?!") or cpl is None or cpl > 35):
            return False
        if e.get("specific_move") and e["specific_move"] != san:
            return False
        if q.get("san_exact") and q["san_exact"] != san:
            return False
        if q.get("confirmed_actual_move") and not san:
            return False
        if q.get("avoid_duplicate_move_speech"):
            return False  # ordinary move voice always separate; only trimmed general comments allowed automatically
        if q.get("event") == "opening":
            if not (
                standard_start
                and opening
                and len(opening) >= 4
                and opening[3]
                and topic
                and topic.startswith("opening_")
            ):
                return False
            if opening[0] != q.get("eco_exact"):
                return False
            name = " ".join(
                re.findall(
                    r"[a-z0-9]+", unicodedata.normalize("NFKD", opening[1]).encode("ascii", "ignore").decode().lower()
                )
            )
            if not any(x in name for x in q.get("normalized_opening_name_contains_any", [])):
                return False
            if q.get("first_move_uci_exact") and q["first_move_uci_exact"] != first_move:
                return False
            if q.get("once_per_opening") and (opening[0], opening[1]) in self.lifecycle:
                return False
        elif q.get("eco_exact") or q.get("opening_valid"):
            return False
        if q.get("event") and q["event"] not in ("opening", topic):
            return False
        return True

    def _generic_roll(self, owner, chance):
        if self.last_generic_attempt_owner == owner:
            return False
        self.last_generic_attempt_owner = owner
        return self.rng.random() < chance

    def generic_confirmed(self, r, voice, owner, still_current, rate, mark=""):
        """Neutral standalone speech after a confirmed local move, independent of analysis quality."""
        if not still_current():
            return None
        game, ply, rev = owner
        self.reset(game)
        min_gap, chance = RATES.get(rate, RATES["medium"])
        urgent = rate == "high" and mark in ("?", "??")
        if ply < 3 or self.last_owner == owner or (not urgent and ply - self.last_ply < min_gap):
            return None
        if urgent:
            self.last_generic_attempt_owner = owner
        elif not self._generic_roll(owner, chance):
            return None
        # Do not infer score, tactical events, side, concrete moves or opening in the no-analysis path.
        disallowed = {
            "score_min_cp",
            "score_max_cp",
            "mark",
            "good_move_confirmed",
            "san_exact",
            "eco_exact",
            "opening_valid",
            "event_exact",
            "turn_color",
            "difficulty_claim_requires_valid_analysis",
            "not_engine_thinking",
            "minimum_idle_seconds",
            "not_low_time",
            "avoid_duplicate_move_speech",
        }
        entries = [
            e
            for e in optional(r, voice).get("generic_filler", [])
            if not e.get("specific_move")
            and not (set(e.get("requires", {})) & disallowed)
            and self._allowed(e, None, False, topic="generic_filler")
        ]
        category = "generic_filler"
        if urgent:
            # Tutor mark is actual confirmed evidence; only genuinely eligible surprise, never positive praise.
            from types import SimpleNamespace

            evidence = SimpleNamespace(mark=mark, score=None, cpl=None)
            surprise = [
                e
                for e in optional(r, voice).get("generic_surprise", [])
                if not e.get("specific_move") and self._allowed(e, evidence, False, topic="generic_surprise")
            ]
            if surprise:
                category = "generic_surprise"
                entries = surprise
        path = self._draw(r, voice, category, entries)
        if not path or not still_current():
            return None
        self.last_owner = owner
        self.last_ply = ply
        self.history[(voice, category)] = ply
        return path, category

    def move(
        self,
        r,
        voice,
        topic,
        s,
        owner,
        watcher,
        rate,
        still_current,
        san=None,
        opening=None,
        standard_start=False,
        first_move=None,
    ):
        if not still_current() or s is None or getattr(s, "depth", 0) < 10:
            return None
        game, ply, revision = owner
        self.reset(game)
        if self.last_owner == owner:
            return None
        min_gap, chance = RATES.get(rate, RATES["medium"])
        urgent = topic in URGENT
        if ply - self.last_ply < (2 if urgent else min_gap):
            return None
        exact = bank(r, voice)
        opt = optional(r, voice)
        chosen = topic
        allowed = lambda e, t: self._allowed(
            e, s, watcher, san, topic=t, opening=opening, standard_start=standard_start, first_move=first_move
        )
        entries = [e for e in exact.get(topic, []) if allowed(e, chosen)]
        if self.history.get((voice, chosen), -999) > ply - (6 if urgent else min_gap * 2):
            entries = []
        # Broad event related commentary when no literal clip exists; never announces a specific SAN.
        if not entries:
            if getattr(s, "mark", "") == "??" and not watcher and topic in URGENT:
                chosen = "blunder"
                entries = [e for e in exact.get("blunder", []) if allowed(e, chosen)]
            elif ply >= 3 and self._generic_roll(owner, chance):
                if (
                    topic in POSITIVE
                    and getattr(s, "cpl", 999) <= 35
                    and getattr(s, "mark", "") not in ("?", "??", "?!")
                ):
                    chosen = "generic_reaction"
                elif topic in URGENT and not watcher:
                    chosen = "generic_surprise"
                elif topic in (None, "quiet", "advantage", "under_pressure") or topic in POSITIVE:
                    chosen = (
                        "generic_reaction"
                        if self.rng.random() < 0.30
                        and getattr(s, "cpl", 999) <= 35
                        and getattr(s, "mark", "") not in ("?", "??", "?!")
                        else "generic_filler"
                    )
                else:
                    return None
                entries = [e for e in opt.get(chosen, []) if allowed(e, chosen)]
                if not entries and chosen == "generic_surprise":
                    # No other voice fallback. Rare neutral hum/comment, never a concrete claim.
                    chosen = "generic_filler"
                    entries = opt.get(chosen, [])
        if voice == DUO_DANNY_NICOLE and chosen == "generic_filler":
            return None
        if not entries:
            return None
        path = self._draw(r, voice, chosen, entries)
        if not path or not still_current():
            return None
        self.last_owner = owner
        self.last_ply = ply
        self.history[(voice, chosen)] = ply
        if chosen and chosen.startswith("opening_") and opening:
            self.lifecycle.add((opening[0], opening[1]))
        return path, chosen

    def idle(self, r, voice, owner, still_current, rate):
        if not still_current():
            return None
        game, ply, rev = owner
        self.reset(game)
        key = ("idle", owner)
        if key in self.lifecycle or self.last_owner == owner:
            return None
        self.lifecycle.add(key)
        p = {"low": 0.20, "medium": 0.40, "high": 0.70}.get(rate, 0.40)
        if self.rng.random() >= p:
            return None
        entries = [
            e
            for e in optional(r, voice).get("idle_thought", [])
            if not e.get("requires", {}).get("not_engine_thinking")
            and not e.get("requires", {}).get("not_low_time")
            and not e.get("requires", {}).get("difficulty_claim_requires_valid_analysis")
        ]
        path = self._draw(r, voice, "idle_thought", entries)
        if not path or not still_current():
            return None
        self.last_owner = owner
        self.last_ply = ply
        return path, "idle_thought"

    def human_idle(self, r, voice, owner, still_current, rate, color, analysis_valid, long_comments=False, now=None):
        # Timer runs only as part of existing analysis/display updates; reset on any move, clock stop, quit, or mode change.
        now = monotonic() if now is None else now
        if voice not in ("danny", DUO_DANNY_NICOLE) or not still_current():
            self.human_idle_owner = None
            self.human_idle_since = 0
            return None
        game, ply, rev = owner
        self.reset(game)
        if self.human_idle_owner != owner:
            self.human_idle_owner = owner
            self.human_idle_since = now
            return None
        seconds = now - self.human_idle_since
        key = ("human_idle", owner)
        if seconds < 20 or key in self.lifecycle or not analysis_valid:
            return None
        self.lifecycle.add(key)
        chance = {"low": 0.10, "medium": 0.20, "high": 0.35}.get(rate, 0.20)
        if self.rng.random() >= chance:
            return None
        entries = []
        for e in optional(r, voice).get("idle_thought", []):
            q = e.get("requires", {})
            if q.get("turn_color") not in (None, color):
                continue
            if seconds < q.get("minimum_idle_seconds", 20):
                continue
            if q.get("difficulty_claim_requires_valid_analysis") and not analysis_valid:
                continue
            # Longer sentences optional; neutral enough for genuine elapsed human think.
            if not long_comments and len(e.get("text", "").split()) > 9:
                continue
            entries.append(e)
        path = self._draw(r, voice, "idle_thought", entries)
        return (path, "idle_thought") if path and still_current() else None

    def start(self, r, voice, owner, still_current):
        if not still_current():
            return None
        game, ply, rev = owner
        self.reset(game)
        key = ("start", game)
        if key in self.lifecycle or ply != 0 or (voice in DUOS and self.last_owner == owner):
            return None
        self.lifecycle.add(key)
        entries = optional(r, voice).get("game_start", [])
        path = self._draw(r, voice, "game_start", entries)
        if not path or not still_current():
            return None
        if voice in DUOS:
            self.last_owner = owner
        return path, "game_start"

    def end(self, r, voice, owner, still_current, result):
        if not still_current() or result in ("ABORT", None):
            return None
        game, ply, rev = owner
        self.reset(game)
        key = ("end", game)
        if key in self.lifecycle or (voice in DUOS and self.last_owner == owner):
            return None
        self.lifecycle.add(key)
        chosen = {
            "MATE": "game_end_checkmate",
            "DRAW": "game_end_draw",
            "STALEMATE": "game_end_draw",
            "INSUFFICIENT_MATERIAL": "game_end_draw",
            "SEVENTYFIVE_MOVES": "game_end_draw",
            "FIVEFOLD_REPETITION": "game_end_draw",
            "OUT_OF_TIME": "game_end_timeout",
        }.get(result, "game_end")
        # WIN_WHITE/BLACK isn't proof of resignation. Only generic actual-end phrase.
        opt = optional(r, voice)
        entries = opt.get(chosen, []) or opt.get("game_end", [])
        path = self._draw(r, voice, chosen, entries)
        if not path or not still_current():
            return None
        if voice in DUOS:
            self.last_owner = owner
        return path, chosen
