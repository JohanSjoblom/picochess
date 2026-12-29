"""Private opt-in composed dialogue. Exact existing Danny clips + authored Nicole, two or three parts.
A dialogue is one owner/cooldown and one existing talker queue item; later parts are
never enqueued independently. No retrieval or analysis at playback time.
"""

from pathlib import Path
from dataclasses import replace
from time import monotonic
import asyncio, hashlib, json, math, os, re, uuid  # noqa: E401
from functools import lru_cache

VOICE = "duo_danny_nicole"


def _sha(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


@lru_cache(maxsize=4)
def _load(path, mtime, size):
    try:
        x = json.loads(Path(path).read_text())
        return x["pairs"] if x.get("schema") == 2 and isinstance(x.get("pairs"), list) else []
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _records(nicole_root):
    p = Path(os.environ.get("PICOCHESS_DIALOGUE_MANIFEST", str(nicole_root / "dialogue-manifest.json")))
    try:
        s = p.stat()
        return _load(str(p), s.st_mtime_ns, s.st_size)
    except OSError:
        return []


def _source(record, commentator_root, nicole_root):
    rel = record.get("relative_file", "")
    speaker = record.get("speaker")
    if not isinstance(rel, str) or not re.fullmatch("[a-zA-Z0-9_ ./-]+", rel):
        return None
    if speaker == "danny" and rel.startswith("Danny-Rensch-PRIVATE-ONLY/"):
        root = commentator_root.resolve()
        p = (root / rel).resolve()
    elif (speaker == "nicole" and rel.startswith("nicole-clips/")) or (
        speaker == "danny" and rel.startswith("nicole-clips/duo-d-")
    ):
        root = nicole_root.resolve()
        name = rel.removeprefix("nicole-clips/")
        if not name or Path(name).name != name:
            return None
        p = (root / name).resolve()
    else:
        return None
    seconds = record.get("seconds")
    if (
        not p.is_relative_to(root)
        or p.suffix.lower() not in (".ogg", ".mp3")
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
        or not 0 < seconds <= 8
    ):
        return None
    if _sha(p) != record.get("sha256"):
        return None
    return p


URGENT = {"mate_threat", "back_rank_threat", "queen_loss", "rook_loss", "material_loss", "blunder", "mistake"}
ROUTINE = {"quiet", "neutral", "good_move"}
# (Mindestabstand in Halbzuegen, Wahrscheinlichkeit) je Haeufigkeit und Gewicht des Ereignisses
RATES = {
    "urgent": {"high": (2, 1.0), "medium": (2, 0.8), "low": (4, 0.5)},
    "motif": {"high": (4, 0.6), "medium": (8, 0.5), "low": (14, 0.35)},
    "routine": {"high": (8, 0.4), "medium": (14, 0.3), "low": (24, 0.2)},
    "life": {"high": (0, 0.8), "medium": (0, 0.6), "low": (0, 0.4)},
}
# Andauernde Zustaende nicht bei jedem Zug wiederholen (Halbzuege)
REPEAT = {"mate_threat": 12, "back_rank_threat": 12, "under_pressure": 14, "advantage": 14}
FINISH_LIMIT = 5.0  # so lange darf eine wartende Zugansage hoechstens auf die Pointe warten


def kind(topic):
    if topic in URGENT:
        return "urgent"
    if topic in ("game_start", "idle") or topic.startswith("end_"):
        return "life"
    return "routine" if topic in ROUTINE or topic.startswith("piece_") else "motif"


class DialoguePicker:
    """Waehlt zum Ereignis passende Zwiegespraeche. Jedes hoechstens einmal je Partie, selten gehoerte zuerst."""

    def __init__(self, rng):
        self.rng = rng
        self.game = None
        self.used = set()
        self.said = {}
        self.heard = {}
        self.last_owner = None
        self.rolled = set()

    def _reset(self, game):
        if self.game != game:
            self.game = game
            self.used.clear()
            self.said.clear()
            self.rolled.clear()
            self.last_owner = None

    def _ready(self, pair, ctx, commentator_root, nicole_root, caption_ok):
        if pair.get("color") not in (None, ctx.get("color")) or pair.get("san") not in (None, ctx.get("san")):
            return None
        if pair.get("fresh") and not ctx.get("fresh"):
            return None
        members = pair.get("sequence")
        if (
            not isinstance(members, list)
            or not 2 <= len(members) <= 3
            or {x.get("speaker") for x in members} != {"nicole", "danny"}
        ):
            return None
        parts = []
        for x in members:
            p = _source(x, Path(commentator_root), Path(nicole_root))
            if p is None or not caption_ok(x["speaker"], p):
                return None
            parts.append((str(p), float(x["seconds"])))
        return tuple(parts) if sum(x[1] for x in parts) <= 10 else None

    def pick(
        self,
        topics,
        *,
        rate,
        owner,
        last_ply,
        commentator_root,
        nicole_root,
        ctx,
        caption_ok=lambda speaker, path: True,
        bound=None
    ):
        """Liefert (Teile, Thema) oder None. Danach darf wie bisher auch einer allein kommentieren."""
        self._reset(owner[0])
        if ctx.get("online") or ctx.get("terminal") or owner == self.last_owner:
            return None
        for topic in topics:
            if not topic:
                continue
            group = "life" if bound else kind(topic)
            gap, chance = RATES[group].get(rate, RATES[group]["medium"])
            if not bound and owner[1] - last_ply < gap:
                continue
            if owner[1] - self.said.get(topic, -999) < (999 if topic.startswith("opening_") else REPEAT.get(topic, 0)):
                continue
            pool = [
                p
                for p in _records(Path(nicole_root))
                if topic in p.get("topics", ()) and p.get("id") not in self.used and bool(p.get("bind")) == bool(bound)
            ]
            self.rng.shuffle(pool)
            pool.sort(key=lambda p: self.heard.get(p["id"], 0))
            for pair in pool:
                parts = self._ready(pair, ctx, commentator_root, nicole_root, caption_ok)
                if not parts or (bound and parts[0][0] != str(Path(bound).resolve())):
                    continue
                # Je Zug und Gewicht nur einmal wuerfeln, sonst wuerden Ausweichthemen die Haeufigkeit erhoehen.
                if (owner, group) in self.rolled:
                    return None
                self.rolled.add((owner, group))
                if self.rng.random() >= chance:
                    return None
                self.used.add(pair["id"])
                self.heard[pair["id"]] = self.heard.get(pair["id"], 0) + 1
                self.last_owner = owner
                self.said[topic] = owner[1]
                return parts, topic, pair["id"]
        return None


async def run_dialogue(clip, play_one, valid, pending=lambda: False, mode=lambda: "voice"):
    """Ein Eintrag in der Sprecher-Warteschlange, die Teile strikt nacheinander.
    Vor dem Beginn gilt die strenge Stellungspruefung. Hat das Gespraech begonnen, darf es zu Ende
    gehen, auch wenn der Gegner schon geantwortet hat, solange nur noch wenige Sekunden fehlen.
    Zuruecknahme, neue Partie, Zeitnot, Stimm- oder Moduswechsel brechen sofort ab.
    """
    parts = clip.parts
    if not parts:
        return await play_one(clip)
    selected_mode = mode()
    begun = False

    def owner_live():
        return bool(clip.still_current() or (begun and clip.finish and clip.finish()))

    base = replace(clip, parts=(), still_current=owner_live)

    def live():
        try:
            return bool(mode() == selected_mode and valid(base))
        except Exception:
            return False

    if not live() or pending() or monotonic() > clip.expires:
        return False
    for i, (path, seconds) in enumerate(parts):
        if i:
            rest = sum(x[1] for x in parts[i:])
            if (pending() or not clip.still_current()) and not (clip.finish and clip.finish() and rest <= FINISH_LIMIT):
                return False
        if not live():
            return False
        # Eigene Clip-Instanz je Teil: noetig fuer die Doppelerkennung der Textanzeige.
        part = replace(
            base,
            path=path,
            expires=monotonic() + seconds + 4,
            dialogue_step=i + 1,
            dialogue_last=i == len(parts) - 1,
            still_current=live,
        )
        begun = True
        if not await play_one(part):
            return False
    return True


async def dwell_until(clip, seconds, valid):
    end = monotonic() + max(0, min(seconds, 15))
    while monotonic() < end:
        if not valid(clip):
            return False
        await asyncio.sleep(min(0.05, max(0, end - monotonic())))
    return bool(valid(clip))


# Native and Android split: current local player actually awaits native/SoX completion;
# Android dialogue audio explicitly needs client ACK, never the existing detached monitor.
async def native_sequence(talker, clip, prefs, sf, np, native_available):
    from commentator_audio import local_player, valid
    from narrator_text import send_selected, voice_prefs, output_mode, transcript

    async def one(part):
        has_text = bool(transcript(part.path)) if output_mode() == "text" else True
        audio = await send_selected(talker, part, prefs)
        if not audio:
            # Nur Text: den Satz lesbar stehen lassen, bevor der naechste ihn ersetzt.
            if has_text and not part.dialogue_last:
                return await dwell_until(
                    part, max(3, len(transcript(part.path) or "") / 12), lambda p: valid(p, prefs, talker.low_time)
                )
            return has_text and valid(part, prefs, talker.low_time)
        ok = await local_player(talker, part, lambda: voice_prefs(prefs), sf, np, native_available)
        # Native PortAudio write is blocking but can leave a tail in its buffer; drain
        # only for part 1 of a pair before starting part 2. SoX has process completion.
        if (
            ok
            and part.dialogue_step
            and not part.dialogue_last
            and talker.use_native_audio
            and native_available
            and talker.native_stream is not None
        ):
            await asyncio.to_thread(talker._close_native_stream)
        return bool(ok and valid(part, prefs, talker.low_time))

    return await run_dialogue(
        clip, one, lambda p: valid(p, prefs, talker.low_time), lambda: not talker.common_queue.empty(), output_mode
    )


_ACKS = {}


def acknowledge(tag, status):
    # Random per-emitted-clip token; no arbitrary cache, replay, or unrelated queue mutation.
    if status not in ("ended", "error", "cancelled") or tag not in _ACKS or _ACKS[tag] is not None:
        return False
    _ACKS[tag] = status
    return True


async def android_pair_audio(talker, part, prefs):
    import commentator_audio as a

    if not a.valid(part, prefs, talker.low_time) or not talker._should_emit_web_audio() or not talker.web_audio_emitter:
        return False
    db = await asyncio.to_thread(a.narrator_gain_db, part.path)
    data = await asyncio.to_thread(
        talker._encode_voice_file_for_web, part.path, 1.0 if a._original_speed(part.path, db) else talker.speed_factor
    )
    if not data or not a.valid(part, prefs, talker.low_time):
        return False
    tag = uuid.uuid4().hex
    _ACKS[tag] = None
    data.update(narrator_id=tag, narrator_group=part.dialogue_id, narrator_step=part.dialogue_step)
    if db is not None:
        data["gain"] = 10 ** (db / 20)
    try:
        talker.web_audio_emitter(data)
        while a.valid(part, prefs, talker.low_time) and monotonic() <= part.expires:
            if _ACKS[tag] is not None:
                return _ACKS[tag] == "ended"
            await asyncio.sleep(0.04)
        return False
    finally:
        if _ACKS.pop(tag, None) != "ended":
            talker.web_audio_emitter({"narrator_cancel": tag})


async def android_sequence(talker, clip, prefs):
    from commentator_audio import web_player, valid
    from narrator_text import send_selected, voice_prefs, output_mode, transcript

    async def one(part):
        has_text = bool(transcript(part.path)) if output_mode() == "text" else True
        if not await send_selected(talker, part, prefs):
            return has_text and valid(part, prefs, talker.low_time)
        if part.dialogue_step:
            return await android_pair_audio(talker, part, lambda: voice_prefs(prefs))
        return await web_player(talker, part, lambda: voice_prefs(prefs))

    return await run_dialogue(
        clip, one, lambda p: valid(p, prefs, talker.low_time), lambda: not talker.common_queue.empty(), output_mode
    )
