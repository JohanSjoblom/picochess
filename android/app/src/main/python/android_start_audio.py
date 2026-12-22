"""Hold the original startup announcement until Android's first WebSocket."""
import asyncio
import logging
from pathlib import Path
import time

log = logging.getLogger(__name__)
# STARTUP_INFO can emit this clip for both the beeper and the selected voice.
STARTUP_CLIPS = {"picoChess.ogg": 2, "engine_setup.ogg": 1, "ok.ogg": 1}


def install(talker, events):
    original_should = talker._should_emit_web_audio
    original_emit = talker._emit_web_audio
    original_open = events.open
    original_message = talker.process_picotalker_messages
    seen_client = False
    pending = []
    queued = {}

    def should_emit(self):
        return original_should(self) or (
            not seen_client and self.web_audio_backend_remote and self.web_audio_emitter is not None
        )

    async def emit(self, voice_file):
        if original_should(self):
            return await original_emit(self, voice_file)
        name = Path(voice_file).name
        if seen_client or name not in STARTUP_CLIPS or not self.web_audio_backend_remote:
            return
        # Only replay the original success announcement that follows a
        # buffered Engine Setup. Never synthesize OK for a failed startup.
        if name == "ok.ogg" and not queued.get("engine_setup.ogg"):
            return
        if queued.get(name, 0) >= STARTUP_CLIPS[name]:
            return
        try:
            if Path(voice_file).stat().st_size > 512_000:
                return
            clip = await asyncio.to_thread(self._encode_voice_file_for_web, voice_file, self.speed_factor)
            if not clip:
                return
            if original_should(self):
                self.web_audio_emitter(clip)
            elif not seen_client:
                pending.append((time.monotonic(), clip))
                queued[name] = queued.get(name, 0) + 1
        except (OSError, ValueError):
            log.debug("Android startup voice clip unavailable", exc_info=True)

    def ignore_closed(future):
        if not future.cancelled() and future.exception() is not None:
            log.debug("Android startup audio receiver closed: %s", future.exception())

    def opened(self, *args, **kwargs):
        nonlocal seen_client
        result = original_open(self, *args, **kwargs)
        if seen_client or self not in events.clients:
            return result
        seen_client = True
        now = time.monotonic()
        if (self.shared or {}).get("web_audio_backend_remote", False):
            for timestamp, clip in pending:
                if now - timestamp > 60:
                    continue
                try:
                    # Tornado enqueues writes synchronously. Do not schedule
                    # the batch later: a live clip could otherwise overtake it.
                    self.write_message({"event": "WebAudio", "audio": clip}).add_done_callback(ignore_closed)
                except Exception:
                    log.debug("Android startup audio receiver closed", exc_info=True)
                    break
        pending.clear()
        queued.clear()
        return result

    async def process_message(self, message):
        if getattr(message, "android_provisional_engine", False):
            return  # Keep the original display messages, but do not speak them.
        if getattr(message, "android_restore_at_start", False):
            # ENGINE_READY for the restored engine is the real startup OK.
            await self.talk(["confirm.ogg"], self.BEEPER)
            await self.talk(["ok.ogg"])
            return
        await original_message(self, message)

    talker.process_picotalker_messages = process_message
    talker._should_emit_web_audio = should_emit
    talker._emit_web_audio = emit
    events.open = opened
