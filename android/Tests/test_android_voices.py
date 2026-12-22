import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from android_voices import config, merge


class VoiceOverlayTests(unittest.TestCase):
    def test_existing_voice_labels_and_files_untouched(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            core = root/"core"
            existing = core/"talker/voices/en/christina"
            existing.mkdir(parents=True)
            ini = existing.parent.parent/"voices.ini"
            ini.write_text("[en]\n  [[christina]]\n  small = native\n  medium = Native\n  large = Native\n")
            (existing/"a.ogg").write_bytes(b"OggS original")
            extras = root/"extras"
            extras.mkdir()
            (extras/"voices.ini").write_text("[en]\n [[christina]]\n small = fake\n [[fritz]]\n small = fritz\n medium = Fritz\n large = Fritz\n")
            for speaker, name in (("christina","a.ogg"),("christina","b.ogg"),
                                  ("fritz","a.ogg"),("glados_orig","clip 1.ogg"),("empty","no.txt")):
                path = extras/"en"/speaker/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"OggS custom")
            (extras/"en/fritz/escape.ogg").symlink_to(ini)
            (extras/"en/link_dir").symlink_to(extras/"en/fritz",target_is_directory=True)
            self.assertEqual(merge(core,extras),(3,2))
            self.assertEqual((existing/"a.ogg").read_bytes(),b"OggS original")
            self.assertEqual((existing/"b.ogg").read_bytes(),b"OggS custom")
            self.assertTrue((existing/"b.ogg").is_symlink())
            self.assertFalse((existing.parent/"fritz/escape.ogg").exists())
            self.assertFalse((existing.parent/"link_dir").exists())
            c=config(ini)
            self.assertEqual(c["en"].sections, ["christina","fritz","glados_orig"])
            self.assertEqual(c["en"]["christina"]["small"], "native")
            self.assertEqual(c["en"]["fritz"]["large"], "Fritz")
            self.assertEqual(c["en"]["glados_orig"]["large"], "glados_orig")
            content=ini.read_bytes()
            self.assertEqual(merge(core,extras),(0,2))
            self.assertEqual(ini.read_bytes(),content)

    def test_private_store_survives_two_upstream_generations(self):
        with tempfile.TemporaryDirectory() as work:
            base=Path(work)
            extra=base/"pico-extra-voices/en/custom/yes.ogg"
            extra.parent.mkdir(parents=True)
            extra.write_bytes(b"OggS test")
            for core in (base/"core-a",base/"core-b"):
                audio=core/"talker/voices"
                audio.mkdir(parents=True)
                (audio/"voices.ini").write_text("[en]\n")
                merge(core,base/"pico-extra-voices")
                self.assertEqual((audio/"en/custom/yes.ogg").read_bytes(),b"OggS test")
                self.assertTrue((audio/"en/custom/yes.ogg").is_symlink())
                self.assertIn("custom",config(audio/"voices.ini")["en"])


if __name__ == "__main__":
    unittest.main()
