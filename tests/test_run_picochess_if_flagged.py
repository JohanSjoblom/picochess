import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
FLAGGED_SCRIPT = REPO_ROOT / "etc" / "run-picochess-if-flagged.sh"


def write_executable(path, contents):
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


class TestPort80Capability(unittest.TestCase):
    def test_picochess_service_grants_port_80(self):
        unit = (REPO_ROOT / "etc" / "picochess.service").read_text(encoding="utf-8")
        self.assertIn("AmbientCapabilities=CAP_NET_BIND_SERVICE", unit.splitlines())

    def test_boot_updater_leaves_python_capabilities_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            repo = root / "repo"
            (repo / "venv" / "bin").mkdir(parents=True)
            home = root / "home"
            home.mkdir()
            calls = root / "calls"
            executed = root / "python-executed"

            # Root without an update flag; record any capability tool call.
            write_executable(bin_dir / "id", "#!/bin/sh\necho 0\n")
            write_executable(bin_dir / "stat", "#!/bin/sh\necho pi\n")
            write_executable(bin_dir / "getent", f"#!/bin/sh\necho 'pi:x:1000:1000::{home}:/bin/sh'\n")
            for tool in ("getcap", "setcap"):
                write_executable(bin_dir / tool, f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\n')
            python = root / "python3.13"
            write_executable(python, f'#!/bin/sh\ntouch "{executed}"\n')
            (repo / "venv" / "bin" / "python3").symlink_to(python)

            script = FLAGGED_SCRIPT.read_text(encoding="utf-8")
            script = script.replace("/opt/picochess", str(repo)).replace("/var/log/", f"{root}/")
            env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
            result = subprocess.run(["sh", "-c", script], check=False, capture_output=True, text=True, env=env)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse(calls.exists(), calls.read_text(encoding="utf-8") if calls.exists() else "")
            self.assertFalse(executed.exists(), "user-owned venv Python was executed as root")


if __name__ == "__main__":
    unittest.main()
