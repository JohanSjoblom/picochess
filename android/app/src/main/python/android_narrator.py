"""Bind the optional Narrator to Android's existing persistent INI and settings editor."""
import asyncio
import json
import os
from pathlib import Path

KEY = "narrator-voice"
WATCHER_KEY = "narrator-watcher-voice"
FREQUENCY_KEY = "narrator-frequency"
LONG_KEY="narrator-long-comments"


class IniNarrator:
    def __init__(self, base, bank_root):
        self.path = Path(base) / "picochess.ini"
        self.root = bank_root
        self.settings = ("off", True, "medium", False)
        self.refresh()

    def refresh(self):
        from configobj import ConfigObj, ConfigObjError
        try:
            values = ConfigObj(str(self.path), encoding="utf-8", raise_errors=True, file_error=True)
            selected = str(values.get(KEY, "off")).strip().lower()
            keep_watcher = str(values.get(WATCHER_KEY, "off")).strip().lower() == "on"
            frequency = str(values.get(FREQUENCY_KEY, "medium")).strip().lower()
            long_comments=str(values.get(LONG_KEY,"off")).strip().lower()=="on"
            if frequency not in ("low", "medium", "high"):
                frequency = "medium"
        except (OSError, UnicodeError, ConfigObjError):
            selected = "off"
            keep_watcher = False
            frequency = "medium"
            long_comments=False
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
            from commentator_bank import VOICES,root,enabled
            if selected not in VOICES or not enabled(root(self.root),selected):selected="off"
        # One snapshot: refresh runs in a worker thread while commentary reads it.
        self.settings = (selected, selected == "off" or keep_watcher, frequency,long_comments)

    def read_text(self):
        selected, watcher_voice, frequency,long_comments = self.settings
        return json.dumps({"narrator": selected != "off", "watcher_voice": watcher_voice, "voice": selected, "frequency": frequency,"long_comments":long_comments})


def install(server, picochess, base):
    import piconarrator
    # Voice packs built into this app win over packs copied to the device later.
    bundled = piconarrator.ROOT / "commentators"
    os.environ["PICOCHESS_COMMENTATOR_ROOT"] = str(
        bundled if bundled.is_dir() else Path(base) / "private-commentator-banks")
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
        return original_warn([arg for arg in unknown if not arg.startswith(("--" + KEY + "=", "--" + WATCHER_KEY + "=", "--" + FREQUENCY_KEY + "=", "--" + LONG_KEY + "="))])

    picochess._warn_unknown_parameters = warn
