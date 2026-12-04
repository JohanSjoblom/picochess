import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def write_executable(path, contents):
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


class TestPrivilegedHelperSudoers(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.opt = self.root / "opt"
        self.opt.mkdir()
        self.sudoers = self.root / "sudoers.d"
        self.sudoers.mkdir()
        self.libexec = self.root / "libexec"
        self.install_log = self.root / "install-args"

        # Root check, a recording install that copies like the real one, and a passing visudo.
        write_executable(self.bin / "id", '#!/bin/sh\n[ "$1" = "-u" ] && echo 0 || echo pi\n')
        write_executable(
            self.bin / "install",
            f'#!/bin/sh\necho "$@" >> "{self.install_log}"\n'
            'if [ "$1" = "-d" ]; then eval "mkdir -p \\"\\${$#}\\""; exit 0; fi\n'
            'eval "src=\\${$(($# - 1))}"; eval "dst=\\${$#}"; cp "$src" "$dst"\n',
        )
        write_executable(self.bin / "visudo", "#!/bin/sh\nexit 0\n")

    def run_enable(self, name, replacements=()):
        script = (REPO_ROOT / name).read_text(encoding="utf-8")
        for old, new in (
            ("/etc/sudoers.d", str(self.sudoers)),
            ("/opt/picochess", str(self.opt)),
            ("/usr/local/libexec/picochess", str(self.libexec)),
            *replacements,
        ):
            script = script.replace(old, new)
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", SUDO_USER="pi")
        return subprocess.run(["sh", "-c", script], check=False, capture_output=True, text=True, env=env)

    def assert_root_owned_copy(self, enable_script, helper, sudoers_name):
        write_executable(self.opt / helper, "#!/bin/sh\necho original\n")

        result = self.run_enable(enable_script)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rule = (self.sudoers / sudoers_name).read_text(encoding="utf-8")
        self.assertEqual(rule, f"pi ALL=NOPASSWD: {self.libexec / helper}\n")
        self.assertNotIn(str(self.opt), rule)
        self.assertIn(
            f"-o root -g root -m 0755 {self.opt / helper} {self.libexec / helper}",
            self.install_log.read_text(encoding="utf-8"),
        )
        self.assertEqual((self.libexec / helper).read_text(encoding="utf-8"), "#!/bin/sh\necho original\n")

    def test_bluetooth_fix_sudo_rule_points_at_root_owned_copy(self):
        self.assert_root_owned_copy("enable-bluetooth-fix.sh", "Fix_bluetooth.sh", "picochess-bluetooth-fix")

    def test_dgt_reconnect_sudo_rule_points_at_root_owned_copy(self):
        self.assert_root_owned_copy("enable-dgt-bt-reconnect.sh", "reconnect-dgt-bt.sh", "picochess-dgt-bt-reconnect")

    def test_wifi_sudo_rule_only_allows_the_commands_server_runs(self):
        result = self.run_enable("enable-wifi-setup.sh", (("[ ! -x /usr/bin/nmcli ]", "false"),))

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rule = (self.sudoers / "picochess-nmcli").read_text(encoding="utf-8")
        self.assertEqual(
            rule,
            "pi ALL=NOPASSWD: /usr/bin/nmcli dev wifi connect *, "
            "/usr/bin/nmcli -g IP4.ADDRESS dev show wlan0\n",
        )

    def test_callers_use_root_owned_helper_paths(self):
        for source in ("server.py", "dgt/menu.py"):
            text = (REPO_ROOT / source).read_text(encoding="utf-8")
            self.assertNotIn('"/opt/picochess/Fix_bluetooth.sh"', text, source)
            self.assertNotIn('"/opt/picochess/reconnect-dgt-bt.sh"', text, source)
            self.assertIn('"/usr/local/libexec/picochess/Fix_bluetooth.sh"', text, source)


class TestFixBluetoothBluepyLookup(unittest.TestCase):
    def test_finds_bluepy_helper_without_running_venv_python(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            venv = root / "venv"
            helper = venv / "lib" / "python3.13" / "site-packages" / "bluepy" / "bluepy-helper"
            helper.parent.mkdir(parents=True)
            helper.write_text("", encoding="utf-8")
            executed = root / "python-executed"
            (venv / "bin").mkdir()
            write_executable(venv / "bin" / "python", f'#!/bin/sh\ntouch "{executed}"\necho python3.13\n')

            script = (REPO_ROOT / "Fix_bluetooth.sh").read_text(encoding="utf-8")
            start = script.index('PICOCHESS_VENV="/opt/picochess/venv"')
            end = script.index('step "Limpiando')
            snippet = script[start:end].replace("/opt/picochess/venv", str(venv))
            result = subprocess.run(
                ["bash", "-c", f'{snippet}\necho "$BLUEPY_HELPER"'], check=False, capture_output=True, text=True
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(helper))
            self.assertFalse(executed.exists())


if __name__ == "__main__":
    unittest.main()
