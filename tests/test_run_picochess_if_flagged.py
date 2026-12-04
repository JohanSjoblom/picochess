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


class TestRepairPythonBindCapability(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.repo = self.root / "repo"
        (self.repo / "venv" / "bin").mkdir(parents=True)
        self.log = self.root / "update.log"
        self.executed = self.root / "python-executed"
        self.setcap_args = self.root / "setcap-args"

        # Root check, empty capabilities and a recording setcap.
        write_executable(self.bin / "id", "#!/bin/sh\necho 0\n")
        write_executable(self.bin / "getcap", "#!/bin/sh\nexit 0\n")
        write_executable(self.bin / "setcap", f'#!/bin/sh\necho "$@" > "{self.setcap_args}"\n')
        self.python = self.root / "python3.13"
        write_executable(self.python, f'#!/bin/sh\ntouch "{self.executed}"\necho "{self.python}"\n')
        (self.repo / "venv" / "bin" / "python3").symlink_to(self.python)

    def run_repair(self):
        script = FLAGGED_SCRIPT.read_text(encoding="utf-8")
        start = script.index("find_cap_tool() {")
        end = script.index("\n}\n", script.index("repair_python_bind_capability() {")) + 3
        command = f'REPO_DIR="$1"\nLOGFILE="$2"\n{script[start:end]}\nrepair_python_bind_capability\n'
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        return subprocess.run(
            ["sh", "-c", command, "flagged-test", str(self.repo), str(self.log)],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_resolves_venv_python_without_executing_it(self):
        result = self.run_repair()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.executed.exists(), "user-owned venv Python was executed as root")
        self.assertEqual(
            self.setcap_args.read_text(encoding="utf-8").split(),
            ["cap_net_bind_service=+ep", str(self.python.resolve())],
        )


if __name__ == "__main__":
    unittest.main()
