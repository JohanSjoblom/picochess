import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_levels import capabilities, levels
from android_oex import Imports


class LevelsTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_berserk_ranges_and_incompatible_options(self):
        self.assertEqual(levels({"verified_search_depth": True}),
                         {"Full strength": {"PicoChess_SearchDepth":"0"},
                          "Easy (depth 3)": {"PicoChess_SearchDepth":"3"},
                          "Medium (depth 7)": {"PicoChess_SearchDepth":"7"}})
        self.assertEqual(levels({"UCI_Elo":[1320,3190]}), {"Default":{}})
        self.assertEqual(levels({"Threads":[4,256], "Hash":[128,256]}), {"Default":{}})
        self.assertNotIn("Elo@1600", levels({"UCI_LimitStrength":True,"UCI_Elo":[2000,3100]}, True))

    async def test_old_import_migrates_without_changing_category(self):
        id = "oex:example.fixture:libberserk.so"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"oex-imported.json").write_text(json.dumps({id:"special"}))
            catalog = Imports(base, base, object())
            catalog.discovered[id] = {"name":"Berserk", "error":None}
            async def probe(_launcher, _id):
                return {"verified_search_depth": True}
            with patch("android_uci.probe_oex", probe):
                await catalog.migrate()
            reopened = Imports(base, base, object())
            self.assertEqual(reopened.imports, {id:"special"})
            self.assertIn("Medium (depth 7)", levels(reopened.caps[id]))


if __name__ == "__main__":
    unittest.main()
