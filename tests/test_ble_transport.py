import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from eboard import ble_transport

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestUseRootBluepyHelper(unittest.TestCase):
    def use_helper(self, mode):
        with tempfile.TemporaryDirectory() as temp:
            helper = os.path.join(temp, "bluepy-helper")
            Path(helper).write_text("", encoding="utf-8")
            os.chmod(helper, mode)
            fake = SimpleNamespace(btle=SimpleNamespace(helperExe="/venv/bluepy-helper"))
            with mock.patch.object(ble_transport, "bluepy", fake, create=True), mock.patch.object(
                ble_transport, "ROOT_BLUEPY_HELPER", helper
            ):
                return ble_transport.use_root_bluepy_helper(), fake.btle.helperExe, helper

    def test_a_runnable_root_helper_is_used(self):
        chosen, helper_exe, helper = self.use_helper(0o750)
        self.assertEqual(helper, chosen)
        self.assertEqual(helper, helper_exe)

    def test_a_root_helper_this_user_cannot_run_keeps_bluepys_own(self):
        with self.assertLogs("eboard.ble_transport", "WARNING") as logs:
            chosen, helper_exe, _ = self.use_helper(0o640)
        self.assertEqual("/venv/bluepy-helper", chosen)
        self.assertEqual("/venv/bluepy-helper", helper_exe)
        self.assertIn("install-bluepy-helper.sh", logs.output[0])

    def test_the_drivers_look_where_the_installer_puts_the_helper(self):
        script = (REPO_ROOT / "install-bluepy-helper.sh").read_text(encoding="utf-8")
        helper_dir = re.search(r'HELPER_DIR="\$\{BLUEPY_HELPER_DIR:-([^}]+)\}"', script).group(1)
        self.assertEqual(f"{helper_dir}/bluepy-helper", ble_transport.ROOT_BLUEPY_HELPER)


if __name__ == "__main__":
    unittest.main()
