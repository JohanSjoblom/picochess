import unittest
from pathlib import Path

from packaging.requirements import Requirement


class TestWindowsRequirements(unittest.TestCase):
    def test_new_python_dependencies_are_windows_only(self):
        path = Path(__file__).resolve().parents[1] / "requirements.txt"
        requirements = [
            Requirement(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        platforms = [("Linux", "aarch64"), ("Linux", "x86_64"), ("Darwin", "arm64"), ("Windows", "AMD64")]
        for system, machine in platforms:
            for minor in range(11, 16):
                env = {"platform_system": system, "platform_machine": machine, "python_version": f"3.{minor}"}
                with self.subTest(**env):
                    selected = [
                        (req.name, str(req.specifier)) for req in requirements
                        if req.name in {"pygame", "pygame-ce", "numpy"} and
                        (req.marker is None or req.marker.evaluate(env))
                    ]
                    pygame = ("pygame", "==2.6.1")
                    numpy = ("numpy", "==2.3.5")
                    if system == "Windows" and minor >= 14:
                        pygame = ("pygame-ce", "==2.5.8")
                    if system == "Windows" and minor >= 15:
                        numpy = ("numpy", "==2.5.5")
                    self.assertCountEqual(selected, [pygame, numpy])
