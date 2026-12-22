import tempfile
import unittest
from pathlib import Path
from retro_inventory import devices, scan


class Inventory(unittest.TestCase):
    def test_clone_plugin_and_unsafe_profile(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            ini = root / "retro.ini"
            ini.write_text("[mame/child]\nname = Child 100%\n[mame/../../bad]\n")
            xml = root / "mame.xml"
            xml.write_text("""<mame><machine name="child" cloneof="parent" romof="parent">
              <rom name="x"/><disk optional="yes"/><device_ref name="device"/>
              </machine><machine name="parent"><rom name="p"/></machine>
              <machine name="device"><rom name="d"/></machine></mame>""")
            plugin = root / "plugins" / "chessengine"
            (plugin / "interfaces").mkdir(parents=True)
            for name in ("plugin.json", "init.lua", "interfaces/child.lua"):
                (plugin / name).touch()
            (root / "roms").mkdir()
            (root / "roms" / "parent.7z").touch()
            r = scan(ini, root, devices([xml]))
            self.assertEqual(r["skipped_sections"], ["mame/../../bad"])
            p, = r["profiles"]
            self.assertTrue(p["interface_candidate"])
            self.assertFalse(p["direct_rom_candidate"])
            self.assertEqual(p["manifest"]["parents"], ["parent"])
            self.assertEqual(p["media_not_seen_by_name"], ["child", "device"])
            self.assertEqual(p["state"], "inspection_only")

    def test_missing_metadata_is_unknown(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            ini = root / "retro.ini"
            ini.write_text("[mame/unknown]\n")
            r = scan(ini, root, {})
            self.assertFalse(r["chessengine_plugin_candidate"])
            self.assertEqual(r["profiles"][0]["manifest"]["unknown"], ["unknown"])
            self.assertEqual(r["transport"], "unverified")


if __name__ == "__main__":
    unittest.main()
