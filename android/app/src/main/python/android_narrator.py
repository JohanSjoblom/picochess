"""Bind the optional Narrator to Android's existing persistent INI and settings editor."""
import asyncio
import json
from pathlib import Path

KEY = "narrator-voice"
WATCHER_KEY = "narrator-watcher-voice"
FREQUENCY_KEY = "narrator-frequency"


class IniNarrator:
    def __init__(self, base, bank_root):
        self.path = Path(base) / "picochess.ini"
        self.root = bank_root
        self.settings = ("off", True, "medium")
        self.refresh()

    def refresh(self):
        from configobj import ConfigObj, ConfigObjError
        try:
            values = ConfigObj(str(self.path), encoding="utf-8", raise_errors=True, file_error=True)
            selected = str(values.get(KEY, "off")).strip().lower()
            keep_watcher = str(values.get(WATCHER_KEY, "off")).strip().lower() == "on"
            frequency = str(values.get(FREQUENCY_KEY, "medium")).strip().lower()
            if frequency not in ("low", "medium", "high"):
                frequency = "medium"
        except (OSError, UnicodeError, ConfigObjError):
            selected = "off"
            keep_watcher = False
            frequency = "medium"
        if selected in ("nicole", "hal"):
            bank = self.root / ("nicole-clips" if selected == "nicole" else "clips")
            try:
                index = json.loads((bank / "manifest.json").read_text(encoding="utf-8"))
                if not index or not isinstance(index, dict) or not all(
                        isinstance(group, list) and group for group in index.values()):
                    selected = "off"
            except (OSError, UnicodeError, ValueError):
                selected = "off"
        else:
            selected = "off"
        # One snapshot: refresh runs in a worker thread while commentary reads it.
        self.settings = (selected, selected == "off" or keep_watcher, frequency)

    def read_text(self):
        selected, watcher_voice, frequency = self.settings
        return json.dumps({"narrator": selected != "off", "watcher_voice": watcher_voice, "voice": selected, "frequency": frequency})


def install(server, picochess, base):
    import piconarrator
    state = IniNarrator(base, piconarrator.ROOT)
    piconarrator.SETTINGS = state
    original = server.SettingsSaveHandler.post

    async def post(self):
        await original(self)
        if self.get_status() == 200:
            await asyncio.to_thread(state.refresh)

    server.SettingsSaveHandler.post = post
    original_warn = picochess._warn_unknown_parameters

    def warn(unknown):
        return original_warn([arg for arg in unknown if not arg.startswith(("--" + KEY + "=", "--" + WATCHER_KEY + "=", "--" + FREQUENCY_KEY + "="))])

    picochess._warn_unknown_parameters = warn
