"""Android only routes Johann's recognized physical lift; it doesn't detect it again."""
import ast
import asyncio
import logging
import os
from pathlib import Path
import sys
import tarfile
import unittest
from types import SimpleNamespace
import chess

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app/src/main/python"))
from android_engine_view import install_gesture, provider_for, overlay_levels, overlay_level_value  # noqa: E402

class ViewGestureTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        class Loop:
            def emulation_mode(self):
                return self.retro
        self.loop = Loop()
        self.loop.retro = False
        self.loop.state = SimpleNamespace(dgtmenu=SimpleNamespace(get_engine_rdisplay=lambda: self.rdisplay))
        self.rdisplay = False
        self.flag = "true"
        self.loop.engine = SimpleNamespace(file=Path("/engines/a-oex-cray"), get_pgn_options=lambda:{"Overlay":self.flag})
        self.ids = {"a-oex-cray": "oex:test.cray:libcray.so",
                    "a-oex-battle": "oex:test.battle:libbattle.so"}
        self.imports = SimpleNamespace(launch_id_for=lambda p:self.ids.get(p.name))
        launcher = SimpleNamespace(toggleRetroArtwork=lambda:self.calls.append("retro"),
                                   toggleOexArtwork=self.calls.append)
        install_gesture(Loop, self.imports, launcher)
        self.action = lambda: asyncio.run(self.loop.switch_artwork_window())

    def test_oex_routes_active_engine_independent_of_retro_setting(self):
        self.action()
        self.loop.engine.file = Path("/engines/a-oex-battle")
        self.action()
        self.assertEqual(self.calls, list(self.ids.values()))

    def test_viewer_does_not_override_an_explicit_off_flag(self):
        for flag in ("", "false", "invalid"):
            self.flag = flag
            self.action()
        self.assertEqual(self.calls, [])

    def test_dot_uci_profiles_use_existing_flag_with_level_override(self):
        profile = "[Default]\nOverlay = true\nOverlay_Window = ignored\n[No gesture]\nOverlay = false"
        settings = overlay_levels(profile)
        self.assertEqual(settings, {"Default":"true","No gesture":"false"})
        self.assertEqual(overlay_level_value(settings, "Default"),"true")
        self.assertEqual(overlay_level_value(settings, "Another level"),"true")
        self.assertEqual(overlay_level_value(settings, "No gesture"),"false")
        self.assertEqual(overlay_levels("broken"),{})

    def test_stockfish_and_missing_engine_never_toggle(self):
        self.loop.engine.file = "/engines/a-stockf"
        self.action()
        self.loop.engine = None
        self.action()
        self.assertEqual(self.calls, [])
        self.assertIsNone(provider_for(None, self.imports))

    def test_mame_keeps_existing_setting_and_does_not_send_oex(self):
        self.loop.retro = True
        self.action()
        self.rdisplay = True
        self.action()
        self.assertEqual(self.calls, ["retro"])

    def test_pinned_original_single_lift_return_not_actual_move_or_sensor_flicker(self):
        payload = Path(os.environ.get("PICOCHESS_TEST_CORE_PAYLOAD", ROOT / "app/src/main/assets/picochess-core.payload"))
        with tarfile.open(payload, "r:*") as archive:
            source = archive.extractfile("dgt/display.py").read()
        tree = ast.parse(source)
        methods = [n for c in ast.walk(tree) if isinstance(c,ast.ClassDef)
                   for n in c.body if isinstance(n,ast.FunctionDef)
                   and n.name in {"_reset_artwork_lift","_track_artwork_lift"}]
        ns = {"chess":chess,"logger":logging.getLogger(__name__)}
        exec(compile(ast.Module(body=methods,type_ignores=[]),"<pinned display.py>","exec"),ns)
        recognizer = type("Recognizer",(),{f.name:ns[f.name] for f in methods})()
        start = chess.Board()
        lifted = start.copy()
        lifted.remove_piece_at(chess.E2)
        moved = start.copy()
        moved.push_uci("e2e4")
        cases = [
            ([(start,0),(lifted,1),(start,1.35)],1),
            ([(start,0),(lifted,1),(moved,1.35)],0),
            ([(start,0),(lifted,1),(start,1.04)],0),
            ([(start,0),(lifted,1),(start,17)],0),
            ([(start,0),(lifted,1),(lifted,1.1),(start,1.35),(start,1.45)],1),
        ]
        for sequence,count in cases:
            self.calls.clear()
            recognizer._reset_artwork_lift()
            for board,timestamp in sequence:
                if recognizer._track_artwork_lift(board.board_fen(), True, timestamp):
                    self.action()
            self.assertEqual(len(self.calls),count)
