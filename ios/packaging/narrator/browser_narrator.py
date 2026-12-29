"""Private current Narrator overlay; browser-only tagged audio transport."""

import asyncio, json, os, uuid, hashlib, base64, math  # noqa: E401
from functools import lru_cache
from pathlib import Path
from time import monotonic
import browser_host
from configobj import ConfigObj

KEY = "narrator-voice"


class Settings:
    def read_text(self):
        try:
            p = ConfigObj("/upstream/picochess.ini", encoding="utf-8")
            voice = str(p.get(KEY, "off")).lower()
            folder = Path("/upstream/nicole-clips" if voice == "nicole" else "/upstream/clips")
            if voice in ("nicole", "hal"):
                enabled = (folder / "manifest.json").is_file()
            else:
                from commentator_bank import enabled as bank_enabled

                folder = Path("/upstream/commentators") / (
                    "Danny-Rensch-PRIVATE-ONLY" if voice == "danny" else "original/" + voice
                )
                enabled = (
                    bank_enabled(Path("/upstream/commentators"), voice)
                    if voice in ("duo_yasser_john", "duo_danny_nicole")
                    else (folder / "manifest.json").is_file() and bank_enabled(Path("/upstream/commentators"), voice)
                )
            return json.dumps(
                {
                    "narrator": enabled,
                    "voice": voice if enabled else "off",
                    "frequency": p.get("narrator-frequency", "medium"),
                    "watcher_voice": not enabled or p.get("narrator-watcher-voice", "off") == "on",
                    "long_comments": p.get("narrator-long-comments", "off") == "on",
                    "output": p.get("narrator-output", "voice"),
                }
            )
        except Exception:
            return '{"narrator":false,"watcher_voice":true,"voice":"off","frequency":"medium"}'


def install(picochess):
    import piconarrator

    os.environ["PICOCHESS_COMMENTATOR_ROOT"] = "/upstream/commentators"
    os.environ["PICOCHESS_NICOLE_ROOT"] = "/upstream/nicole-clips"
    piconarrator.SETTINGS = Settings()
    old = picochess._warn_unknown_parameters

    def warn(unknown):
        return old(
            [
                v
                for v in unknown
                if not any(
                    v.startswith("--" + k + "=")
                    for k in (
                        KEY,
                        "narrator-watcher-voice",
                        "narrator-frequency",
                        "narrator-long-comments",
                        "narrator-output",
                    )
                )
            ]
        )

    picochess._warn_unknown_parameters = warn


@lru_cache(maxsize=7)
def gain_table(voice):
    if voice not in ("dmitri", "maurice", "yasser", "zugaddict", "danny", "nicole"):
        return {}
    folder = (
        Path("/upstream/nicole-clips")
        if voice == "nicole"
        else Path("/upstream/commentators") / ("Danny-Rensch-PRIVATE-ONLY" if voice == "danny" else "original/" + voice)
    )
    try:
        table = json.loads((folder / "narrator-gain.json").read_text())
        return table.get("sha256_gain_db", {}) if table.get("schema") == 1 else {}
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=7)
def text_table(voice):
    if voice not in ("nicole", "hal", "dmitri", "maurice", "yasser", "zugaddict", "danny"):
        return {}
    folder = Path(
        "/upstream/nicole-clips"
        if voice == "nicole"
        else (
            "/upstream/clips"
            if voice == "hal"
            else "/upstream/commentators/" + ("Danny-Rensch-PRIVATE-ONLY" if voice == "danny" else "original/" + voice)
        )
    )
    try:
        table = json.loads((folder / "narrator-text.json").read_text())
        return table.get("sha256_text", {}) if table.get("schema") == 1 else {}
    except (OSError, ValueError):
        return {}


def actual_voice(selected, path):
    if selected == "duo_danny_nicole":
        return "nicole" if "/nicole-clips/" in path else "danny"
    return (
        next((v for v in ("yasser", "zugaddict") if "/" + v + "/" in path), selected)
        if selected == "duo_yasser_john"
        else selected
    )


def output_mode():
    value = json.loads(Settings().read_text()).get("output", "voice")
    return value if value in ("voice", "text", "both") else "voice"


def exact_transcript(voice, path):
    try:
        record = text_table(voice).get(hashlib.sha256(Path(path).read_bytes()).hexdigest(), {})
        text = record.get("text") if isinstance(record, dict) else None
        if not isinstance(text, str):
            return None
        text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
        return text if 0 < len(text) <= 600 else None
    except (OSError, ValueError, TypeError):
        return None


def caption_eligible(entry, voice=None):
    if output_mode() != "text":
        return True
    if voice is None:
        voice = json.loads(Settings().read_text()).get("voice")
    if voice in ("duo_yasser_john", "duo_danny_nicole"):
        voice = entry.get("_duo_voice")
    rec = text_table(voice).get(entry.get("derived_sha256") or entry.get("source_sha256"), {})
    text = rec.get("text") if isinstance(rec, dict) else None
    return isinstance(text, str) and 0 < len(text.strip()) <= 600


async def web_player(talker, clip, prefs):
    selected = json.loads(Settings().read_text()).get("voice")

    def live():
        return bool(
            prefs()[0]
            and not talker.low_time
            and clip.still_current()
            and json.loads(Settings().read_text()).get("voice") == selected
        )

    if not live():
        return False
    mode = output_mode()
    tag = uuid.uuid4().hex
    actual = actual_voice(selected, clip.path)
    spoken_text = None
    if mode in ("text", "both"):
        spoken_text = exact_transcript(actual, clip.path)
        if spoken_text and live() and output_mode() in ("text", "both"):
            browser_host.web_event(
                json.dumps(
                    {
                        "event": "BrowserNarratorText",
                        "id": tag,
                        "text": spoken_text,
                        "duration_ms": min(12000, max(3000, round(len(spoken_text) / 15 * 1000))),
                    }
                )
            )
    if mode == "text" or output_mode() == "text":
        return bool(spoken_text)

    def voice_live():
        return live() and output_mode() != "text"

    if not voice_live() or not talker._should_emit_web_audio() or not talker.web_audio_emitter:
        return False
    original = "/commentators/" in clip.path or bool(clip.dialogue_step)
    data = talker._encode_voice_file_for_web(clip.path, 1.0 if original else talker.speed_factor)
    if not data or not voice_live():
        return False
    if original:
        try:
            db = gain_table(actual).get(hashlib.sha256(base64.b64decode(data["base64"])).hexdigest())
            if isinstance(db, (int, float)) and math.isfinite(db) and -12 <= db <= 12:
                data["gain"] = 10 ** (db / 20)
                data["gain_db"] = db
        except (ValueError, TypeError):
            pass
    data["narrator_id"] = tag
    if clip.dialogue_step:
        data.update(narrator_group=clip.dialogue_id, narrator_step=clip.dialogue_step)
    talker.web_audio_emitter(data)
    deadline = monotonic() + 120
    try:
        while voice_live() and monotonic() < deadline:
            status = str(browser_host.narrator_status(tag))
            if status:
                return status == "ended"
            await asyncio.sleep(0.04)
        return False
    finally:
        if not str(browser_host.narrator_status(tag)):
            talker.web_audio_emitter({"narrator_cancel": tag})
            if not live() or output_mode() == "voice":
                browser_host.web_event(json.dumps({"event": "BrowserNarratorClear", "id": tag}))
            # Await acknowledgement without blocking ordinary moves or stale clips.
            for _ in range(5):
                if str(browser_host.narrator_status(tag)):
                    break
                await asyncio.sleep(0.04)
        browser_host.narrator_clear(tag)


async def web_sequence(talker, clip, prefs):
    from dialogue_sequence import run_dialogue, dwell_until
    from time import monotonic

    def valid(part):
        return bool(prefs()[0] and not talker.low_time and part.still_current())

    async def one(part):
        start = monotonic()
        shown = await web_player(talker, part, prefs)
        if shown and not part.dialogue_last and output_mode() in ("text", "both"):
            selected = json.loads(Settings().read_text()).get("voice")
            text = exact_transcript(actual_voice(selected, part.path), part.path)
            if text:
                return await dwell_until(part, max(0, min(12, max(3, len(text) / 15)) - (monotonic() - start)), valid)
            return output_mode() != "text"
        return shown

    return await run_dialogue(clip, one, valid, lambda: not talker.common_queue.empty(), output_mode)
