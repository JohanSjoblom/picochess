import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from configuration import Configuration


class TestNodeLimitConfiguration(unittest.TestCase):
    def test_every_node_menu_level_is_accepted_from_the_ini_file(self):
        for label in ("1", "5", "10", "25", "50", "100", "250", "500"):
            with self.subTest(node=label), tempfile.TemporaryDirectory() as directory:
                config_file = Path(directory) / "picochess.ini"
                config_file.write_text(f"node = {label}\n", encoding="utf-8")
                with patch.object(sys, "argv", ["picochess"]):
                    args = Configuration(default_config_files=[str(config_file)])._args
                self.assertEqual(int(label), args.node)


if __name__ == "__main__":
    unittest.main()
