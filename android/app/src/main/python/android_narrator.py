"""Bind the optional Narrator to Android's existing persistent INI and settings editor."""
import asyncio
import json
from pathlib import Path

KEY = "narrator-voice"


class IniNarrator:
    def __init__(self, base, bank_root):
        self.path = Path(base) / "picochess.ini"
        self.root = bank_root
        self.selected = "off"
        self.refresh()

    def refresh(self):
        from configobj import ConfigObj, ConfigObjError
        try:
            values = ConfigObj(str(self.path), encoding="utf-8", raise_errors=True, file_error=True)
            selected = str(values.get(KEY, "off")).strip().lower()
        except (OSError, UnicodeError, ConfigObjError):
            selected = "off"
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
        self.selected = selected

    def read_text(self):
        enabled = self.selected != "off"
        return json.dumps({"narrator": enabled, "watcher_voice": not enabled, "voice": self.selected})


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
        return original_warn([arg for arg in unknown if not arg.startswith("--" + KEY + "=")])

    picochess._warn_unknown_parameters = warn
