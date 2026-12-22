import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from android_retro import saved_machine

class RetroPreference(unittest.TestCase):
    def test_signed_build_update_keeps_machine_identity(self):
        for rev in ("core-93886dcb38bf8c75","core-7cac4a990631ebe6"):
            self.assertEqual(saved_machine(
                f"/data/data/de.molli.picochess.original/files/pico-core/{rev}/engines/aarch64/mame/boris"),"boris")

    def test_stable_profile_id_and_invalid_inputs(self):
        self.assertEqual(saved_machine("mame/amsterd"),"amsterd")
        for value in ("",None,"/tmp/mame/boris","/x/engines/aarch64/a-stockf","mame/../boris","mame/boris;cmd"):
            self.assertIsNone(saved_machine(value))
