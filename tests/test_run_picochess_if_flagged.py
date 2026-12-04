import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
FLAGGED_SCRIPT = REPO_ROOT / "etc" / "run-picochess-if-flagged.sh"
SERVICE_UNIT = REPO_ROOT / "etc" / "picochess.service"
INSTALLER = REPO_ROOT / "install-picochess.sh"


class TestServiceCapabilities(unittest.TestCase):
    """Port 80 and DGTPi rights belong to picochess.service, not to the shared python3 binary."""

    def test_service_grants_port_80(self):
        unit = SERVICE_UNIT.read_text(encoding="utf-8")
        lines = [line for line in unit.splitlines() if line.startswith("AmbientCapabilities=")]
        self.assertEqual(len(lines), 1, unit)
        self.assertIn("CAP_NET_BIND_SERVICE", lines[0])

    def test_installer_no_longer_caps_the_interpreter(self):
        installer = INSTALLER.read_text(encoding="utf-8")
        self.assertNotIn("cap_net_bind_service", installer)
        self.assertNotIn("cap_sys_rawio", installer)
        self.assertIn('setcap -r "$1"', installer)
        self.assertIn("AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_SYS_RAWIO CAP_DAC_OVERRIDE", installer)

    def test_root_updater_does_not_touch_python(self):
        script = FLAGGED_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("setcap", script)
        self.assertNotIn("venv/bin/python", script)


if __name__ == "__main__":
    unittest.main()
