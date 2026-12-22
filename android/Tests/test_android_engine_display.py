from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/src/main/python"))
sys.path.insert(0, str(ROOT / "retro-bridge/catalog"))
from android_oex import Imports, engine_display_names
from android_retro import Retro
from android_retro_display import DISPLAY_NAMES
from android_retro_profiles import PROFILES
from generate_pico_profiles import display_names


class EngineDisplay(unittest.TestCase):
    def test_import_only_text_and_override_by_exact_machine(self):
        with tempfile.TemporaryDirectory() as work:
            full = Path(work) / "full.ini"
            randy = Path(work) / "randy.ini"
            full.write_text("[mame/boris]\nweb=Read Boris\nsmall=boris\nexe=do not import\n"
                            "[mame/ignored/extra]\nweb=Ignored\n", encoding="utf-8")
            randy.write_text("[mame/boris]\nweb=Chafitz Boris\n", encoding="utf-8")
            self.assertEqual(display_names([full, randy]),
                             {"boris": {"web": "Chafitz Boris", "small": "boris"}})

    def test_retro_clock_uses_template_fields_not_truncated_full_name(self):
        provider = SimpleNamespace(modern_engines=[], favorite_engines=[], installed_engines=[],
                                   _rebuild_profile_index=lambda: None, _refresh_starred_engines=lambda: None)
        api = SimpleNamespace(Dgt=SimpleNamespace(DISPLAY_TEXT=SimpleNamespace))
        with patch.dict(sys.modules, {"dgt.api": api,
                                      "uci.engine_provider": SimpleNamespace(EngineProvider=provider)}):
            retro = Retro(None, Path("fixture"))
            retro.publish(dict(configured=True, installed=True, available=["boris", "amsterd"]))
        self.assertEqual(set(DISPLAY_NAMES), set(PROFILES))
        names = {row["profile_id"]: row for row in provider.retro_engines}
        boris = names["mame/boris"]
        self.assertEqual(boris["name"], "Chafitz/Applied Concepts Boris (rev. 01) 1978")
        self.assertEqual(boris["text"].web_text, "Chafitz/AC Boris (rev. 01)")
        self.assertEqual((boris["text"].large_text, boris["text"].medium_text, boris["text"].small_text),
                         ("AC Boris", "AC Boris", "boris"))
        self.assertEqual(names["mame/amsterd"]["text"].web_text, "Mephisto Amsterdam")

    def test_oex_preserves_provider_title_and_uses_uci_for_binary_name(self):
        ident = "oex:example.fixture:libberserk_arm64.so"
        self.assertEqual(engine_display_names(ident, "Berserk 12", "Other ID"),
                         ("Berserk 12", "Berserk 12"))
        self.assertEqual(engine_display_names(ident, "libberserk_arm64.so", "Berserk 12"),
                         ("Berserk 12", "Berserk 12"))
        with tempfile.TemporaryDirectory() as work:
            app = Imports(Path(work), Path(work), None)
            app.discovered[ident] = dict(name="libberserk_arm64.so", error=None)
            app.caps[ident] = {"uci_name": "Berserk 12"}
            api = SimpleNamespace(Dgt=SimpleNamespace(DISPLAY_TEXT=SimpleNamespace))
            with patch.dict(sys.modules, {"dgt.api": api}):
                self.assertEqual(app.entry(ident)["text"].web_text, "Berserk 12")
