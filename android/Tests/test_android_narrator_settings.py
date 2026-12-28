"""The independent Watcher voice preference must never change analysis."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_narrator import IniNarrator


class NarratorSettings(unittest.TestCase):
    def test_preferences_and_live_refresh(self):
        root = Path(__file__).resolve().parents[1] / "packaging/narrator"
        with tempfile.TemporaryDirectory() as work:
            ini = Path(work) / "picochess.ini"
            state = IniNarrator(work, root)
            self.assertEqual(json.loads(state.read_text()),
                             {"narrator": False, "watcher_voice": True, "voice": "off", "frequency": "medium", "long_comments": False})
            for voice in ("nicole", "hal", "off", "unknown"):
                for watcher in (None, "off", "on", "ON", "invalid"):
                    with self.subTest(voice=voice, watcher=watcher):
                        ini.write_text(f"narrator-voice = {voice}\n" + (
                            f"narrator-watcher-voice = {watcher}\n" if watcher is not None else ""),
                            encoding="utf-8")
                        state.refresh()
                        enabled = voice in ("nicole", "hal")
                        self.assertEqual(json.loads(state.read_text()),
                                         {"narrator": enabled,
                                          "watcher_voice": not enabled or watcher in ("on", "ON"),
                                          "voice": voice if enabled else "off", "frequency": "medium", "long_comments": False})
            ini.write_text("narrator-voice = nicole\n#narrator-watcher-voice = on\n", encoding="utf-8")
            state.refresh()
            self.assertFalse(json.loads(state.read_text())["watcher_voice"])
            for raw, expected in (("low", "low"), ("medium", "medium"), ("HIGH", "high"), ("invalid", "medium"), ("", "medium")):
                ini.write_text(f"narrator-voice = nicole\nnarrator-watcher-voice = on\nnarrator-frequency = {raw}\n", encoding="utf-8")
                state.refresh()
                self.assertEqual(json.loads(state.read_text()), {"narrator": True, "watcher_voice": True, "voice": "nicole", "frequency": expected, "long_comments": False})
            ini.write_text("narrator-voice = nicole\n#narrator-frequency = high\n", encoding="utf-8")
            state.refresh()
            self.assertEqual(json.loads(state.read_text())["frequency"], "medium")
            # Missing/invalid voice banks must not silence the original Watcher.
            state.root = Path(work) / "missing"
            state.refresh()
            self.assertEqual(json.loads(state.read_text()),
                             {"narrator": False, "watcher_voice": True, "voice": "off", "frequency": "medium", "long_comments": False})
