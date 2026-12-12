import grp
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
            self.assertIn('"/usr/local/libexec/picochess/reconnect-dgt-bt.sh"', text, source)


class TestFixBluetoothBluepyHelper(unittest.TestCase):
    def test_gives_rights_only_to_the_root_owned_helper(self):
        script = (REPO_ROOT / "Fix_bluetooth.sh").read_text(encoding="utf-8")
        self.assertIn('BLUEPY_HELPER="/usr/local/libexec/picochess/bluepy-helper"', script)
        self.assertNotIn("/opt/picochess/venv", script)


class TestInstallBluepyHelper(unittest.TestCase):
    PINNED = "2a71edafe103565fb990256ff3624c1653036a837dfc90e1e32b839f83971cec"

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.libexec = self.root / "libexec"
        self.log = self.root / "log"
        stubs = {
            "wget": 'echo "wget $4" >> "$LOG"; echo source > "$3"',
            "sha256sum": 'echo "$TEST_SHA256  $1"',
            "tar": 'mkdir -p "$4/bluepy-1.3.0/bluepy"',
            "make": 'echo "make $*" >> "$LOG"; echo helper > "$2/bluepy-helper"',
            "install": 'echo "install $*" >> "$LOG"\n'
            'if [ "$1" = "-d" ]; then eval "mkdir -p \\"\\${$#}\\""; exit 0; fi\n'
            'eval "src=\\${$(($# - 1))}"; eval "dst=\\${$#}"; cp "$src" "$dst"',
            "setcap": 'echo "setcap $*" >> "$LOG"; [ -z "$FAIL_SETCAP" ]',
            "chgrp": 'echo "chgrp $*" >> "$LOG"',
            "getcap": '[ -z "$TEST_CAPS" ] || echo "$1 $TEST_CAPS"',
            "id": 'echo "$TEST_GROUP"',
        }
        # The group the temporary files get, so the script's own group check runs for real.
        self.group = grp.getgrgid(os.getegid()).gr_name
        for name, body in stubs.items():
            write_executable(self.bin / name, "#!/bin/sh\n" + body + "\n")

    def run_script(self, sha256, fail_setcap="", caps=""):
        self.log.write_text("", encoding="utf-8")
        result = subprocess.run(
            ["sh", str(REPO_ROOT / "install-bluepy-helper.sh")],
            env={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "BLUEPY_HELPER_DIR": str(self.libexec),
                "INSTALL_USER": "pi",
                "TEST_SHA256": sha256,
                "LOG": str(self.log),
                "FAIL_SETCAP": fail_setcap,
                "TEST_CAPS": caps,
                "TEST_GROUP": self.group,
            },
            capture_output=True, text=True, check=False,
        )
        return result, self.log.read_text(encoding="utf-8")

    def test_checksum_mismatch_builds_and_installs_nothing(self):
        result, log = self.run_script("0" * 64)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("SHA-256 mismatch", result.stderr)
        self.assertNotIn("make", log)
        self.assertNotIn("setcap", log)
        self.assertFalse((self.libexec / "bluepy-helper").exists())

    def test_installs_a_root_owned_helper_for_the_install_group(self):
        result, log = self.run_script(self.PINNED)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("files.pythonhosted.org/packages/source/b/bluepy/bluepy-1.3.0.tar.gz", log)
        self.assertIn(f"install -o root -g {self.group} -m 0750 ", log)
        self.assertIn(f"setcap cap_net_raw,cap_net_admin+eip {self.libexec}/bluepy-helper.new", log)
        self.assertEqual("helper\n", (self.libexec / "bluepy-helper").read_text())
        self.assertFalse((self.libexec / "bluepy-helper.new").exists())
        self.assertEqual(self.PINNED, (self.libexec / "bluepy-helper.sha256").read_text().strip())

    def test_a_helper_that_cannot_get_its_rights_leaves_the_installed_one(self):
        self.libexec.mkdir()
        (self.libexec / "bluepy-helper").write_text("old helper\n", encoding="utf-8")
        result, _ = self.run_script(self.PINNED, fail_setcap="1")
        self.assertNotEqual(0, result.returncode)
        self.assertEqual("old helper\n", (self.libexec / "bluepy-helper").read_text())
        self.assertFalse((self.libexec / "bluepy-helper.new").exists())
        self.assertFalse((self.libexec / "bluepy-helper.sha256").exists())

    def install_pinned(self):
        self.run_script(self.PINNED)
        (self.libexec / "bluepy-helper").chmod(0o750)  # the stub install does not set the mode
        (self.libexec / "bluepy-helper").write_text("installed helper\n", encoding="utf-8")

    def test_a_configured_helper_of_the_pinned_version_is_left_alone(self):
        self.install_pinned()
        result, log = self.run_script(self.PINNED, caps="cap_net_admin,cap_net_raw=eip")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("", log)
        self.assertEqual("installed helper\n", (self.libexec / "bluepy-helper").read_text())

    def test_a_helper_without_its_rights_is_repaired_on_a_copy(self):
        self.install_pinned()
        result, log = self.run_script(self.PINNED)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn("wget", log)
        self.assertNotIn("chgrp", log)
        self.assertIn(f"setcap cap_net_raw,cap_net_admin+eip {self.libexec}/bluepy-helper.new", log)
        self.assertEqual("installed helper\n", (self.libexec / "bluepy-helper").read_text())
        self.assertFalse((self.libexec / "bluepy-helper.new").exists())

    def test_a_failed_repair_leaves_the_live_helper_untouched(self):
        self.install_pinned()
        result, log = self.run_script(self.PINNED, fail_setcap="1")
        self.assertNotEqual(0, result.returncode)
        live = f"{self.libexec}/bluepy-helper"
        self.assertFalse([line for line in log.splitlines() if line.endswith(" " + live)], log)
        self.assertEqual("installed helper\n", (self.libexec / "bluepy-helper").read_text())
        self.assertFalse((self.libexec / "bluepy-helper.new").exists())


class TestInstallerBluepyUpdate(unittest.TestCase):
    """install-picochess.sh moves the Bluetooth rights only once the new helper works."""

    def run_section(self, helper_installs, venv_caps=True, root_helper=False):
        installer = (REPO_ROOT / "install-picochess.sh").read_text(encoding="utf-8")
        section = installer[
            installer.index("# Bluetooth rights go to a root-owned bluepy-helper"):
            installer.index('echo " ------- setcap end ------- "')
        ]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bin_dir, repo, libexec = root / "bin", root / "repo", root / "libexec"
            bin_dir.mkdir()
            libexec.mkdir()
            venv_helper = repo / "venv" / "lib" / "python3.13" / "site-packages" / "bluepy" / "bluepy-helper"
            venv_helper.parent.mkdir(parents=True)
            venv_helper.write_text("", encoding="utf-8")
            if root_helper:
                write_executable(libexec / "bluepy-helper", "")
            log = root / "log"
            caps = "= cap_net_admin,cap_net_raw+eip" if venv_caps else ""
            write_executable(bin_dir / "getcap", f'#!/bin/sh\n[ -n "{caps}" ] && echo "$1 {caps}"\nexit 0\n')
            write_executable(bin_dir / "setcap", f'#!/bin/sh\necho "setcap $*" >> "{log}"\n')
            write_executable(repo / "install-bluepy-helper.sh", f"#!/bin/sh\nexit {0 if helper_installs else 1}\n")
            script = section.replace("/usr/local/libexec/picochess", str(libexec))
            script = (
                f'REPO_DIR="{repo}"; INSTALL_USER=pi; INSTALL_ERRORS=""\n' + script
                + 'echo "after bluepy section, errors:$INSTALL_ERRORS"\n'
            )
            env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
            result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False, env=env)
            removed = log.read_text(encoding="utf-8") if log.exists() else ""
        return result, removed

    def test_the_venv_helper_loses_its_rights_once_the_new_helper_is_installed(self):
        result, setcap = self.run_section(helper_installs=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("setcap -r ", setcap)

    def test_a_failed_update_keeps_a_working_bluetooth_setup_and_is_reported(self):
        for venv_caps, root_helper in ((True, False), (False, True)):
            with self.subTest(venv_caps=venv_caps, root_helper=root_helper):
                result, setcap = self.run_section(helper_installs=False, venv_caps=venv_caps, root_helper=root_helper)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual("", setcap)
                self.assertIn("after bluepy section, errors: bluepy-helper", result.stdout)

    def test_a_setup_without_bluetooth_rights_only_warns(self):
        result, setcap = self.run_section(helper_installs=False, venv_caps=False)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("Warning: bluepy-helper was not installed", result.stderr)
        self.assertEqual("", setcap)
        self.assertIn("errors:\n", result.stdout + "\n")


def installer_section(start, end):
    installer = (REPO_ROOT / "install-picochess.sh").read_text(encoding="utf-8")
    return installer[installer.index(start):installer.index(end) if end else len(installer)]


class TestInstallerFailures(unittest.TestCase):
    """A failed step keeps the old rights, lets the rest of the update run and fails it at the end."""

    def test_the_python_clock_rights_stay_while_the_clock_service_is_missing(self):
        section = installer_section('echo " ------- setcap start ------- "', "# Bluetooth rights go to a root-owned")
        for errors, expect_removed in (("", True), (" dgtpi-clock", False)):
            with self.subTest(errors=errors), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "bin").mkdir()
                (root / "repo" / "venv" / "bin").mkdir(parents=True)
                python = root / "python3.13"
                write_executable(python, "")
                (root / "repo" / "venv" / "bin" / "python").symlink_to(python)
                log = root / "log"
                write_executable(root / "bin" / "getcap", '#!/bin/sh\necho "$1 cap_sys_rawio+eip"\n')
                write_executable(root / "bin" / "setcap", f'#!/bin/sh\necho "setcap $*" >> "{log}"\n')
                script = f'REPO_DIR="{root / "repo"}"; INSTALL_ERRORS="{errors}"\n' + section
                env = dict(os.environ, PATH=f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}")
                result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False, env=env)
                self.assertEqual(0, result.returncode, result.stderr)
                removed = log.read_text(encoding="utf-8") if log.exists() else ""
                self.assertEqual(expect_removed, f"setcap -r {python.resolve()}" in removed, removed)

    def test_the_installer_fails_at_the_end_when_a_step_failed(self):
        section = installer_section('if [ -n "$INSTALL_ERRORS" ]; then', None)
        for errors, rc in (("", 0), (" dgtpi-clock bluepy-helper", 1)):
            with self.subTest(errors=errors):
                result = subprocess.run(
                    ["sh", "-c", f'INSTALL_ERRORS="{errors}"\n' + section], capture_output=True, text=True, check=False
                )
                self.assertEqual(rc, result.returncode)
                if rc:
                    self.assertIn("dgtpi-clock bluepy-helper", result.stderr)

    def test_an_existing_wifi_sudoers_rule_is_narrowed(self):
        section = installer_section("# Older enable-wifi-setup.sh", "# backup folder ownership fix")
        for exists in (True, False):
            with self.subTest(exists=exists), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                rule = root / "picochess-nmcli"
                if exists:
                    rule.write_text("pi ALL=NOPASSWD: /usr/bin/nmcli\n", encoding="utf-8")
                write_executable(root / "enable-wifi-setup.sh", '#!/bin/sh\necho "wifi rule for $SUDO_USER"\n')
                script = f'REPO_DIR="{root}"; INSTALL_USER=pi\n' + section.replace(
                    "/etc/sudoers.d/picochess-nmcli", str(rule)
                )
                result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(exists, "wifi rule for pi" in result.stdout)


class TestInstallerDgtpiUpdate(unittest.TestCase):
    """An automatic update runs the installer without the dgtpi flag."""

    def run_section(self, ini, dgt3000=False, flag=False, clock_script=None, driver=True):
        clock_script = clock_script or '#!/bin/sh\necho "clock installed for $INSTALL_USER"\n'
        installer = (REPO_ROOT / "install-picochess.sh").read_text(encoding="utf-8")
        section = installer[
            installer.index("# Install DGTPi clock support, or remove legacy GPIO support"):
            installer.index("# Install Bluetooth unblock service")
        ]
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            (repo / "picochess.ini").write_text(ini, encoding="utf-8")
            write_executable(repo / "install-dgtpi-clock.sh", clock_script)
            if driver:
                arch = subprocess.run(["uname", "-m"], capture_output=True, text=True, check=True).stdout.strip()
                (repo / "etc" / arch).mkdir(parents=True)
                (repo / "etc" / arch / "dgtpicom").write_text("", encoding="utf-8")
            script = (
                f'. "{REPO_ROOT / "install-managed-files.sh"}"\n'
                'configure_dgtpi_clock_timing() { echo "timing configured"; }\n'
                'remove_dgtpi_clock_support() { echo "clock removed"; }\n'
                f'REPO_DIR="{repo}"; INSTALL_USER=pi; INSTALL_ERRORS=""; INSTALL_DGTPI={"true" if flag else "false"}\n'
                f'INSTALL_DGT3000={"true" if dgt3000 else "false"}\n' + section
                + 'echo "after clock section, errors:$INSTALL_ERRORS"\n'
            )
            result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=False)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_existing_dgtpi_setting_installs_the_clock_service(self):
        output = self.run_section("dgtpi = True\n")
        self.assertIn("clock installed for pi", output)
        self.assertNotIn("timing configured", output)

    def test_web_and_dgt3000_setups_do_not_install_it(self):
        self.assertNotIn("clock installed", self.run_section("# dgtpi = True\n"))
        output = self.run_section("dgtpi = True\n", dgt3000=True)
        self.assertNotIn("clock installed", output)
        self.assertIn("clock removed", output)

    def test_a_failed_clock_install_is_reported_and_the_update_goes_on(self):
        for flag in (False, True):
            output = self.run_section("dgtpi = True\n", flag=flag, clock_script="#!/bin/sh\nexit 1\n")
            self.assertIn("after clock section, errors: dgtpi-clock", output)

    def test_an_update_without_a_clock_driver_for_this_machine_skips_the_clock(self):
        output = self.run_section("dgtpi = True\n", driver=False)
        self.assertNotIn("clock installed", output)
        self.assertIn("no DGTPi clock driver", output)
        self.assertIn("errors:\n", output)


class TestInstallDgtpiClock(unittest.TestCase):
    setUp = TestPrivilegedHelperSudoers.setUp
    run_enable = TestPrivilegedHelperSudoers.run_enable

    def run_install(self, failing_systemctl_verb="none", standby_unit=None, arch="aarch64"):
        units = self.root / "units"
        units.mkdir()
        (self.opt / "picochess.ini").write_text("dgtpi = True\n", encoding="utf-8")
        (self.opt / "dgt").mkdir()
        (self.opt / "dgt" / "pi_clock_service.py").write_text("", encoding="utf-8")
        (self.opt / "etc" / "aarch64").mkdir(parents=True)
        for name in ("dgtpicom", "dgtpicom.so"):
            (self.opt / "etc" / "aarch64" / name).write_text("", encoding="utf-8")
        for name in ("dgtpi.service", "dgtpistandby.service", "picochess-dgtpi.service",
                     "picochess-dgtpi.socket", "unblock-bt.service"):
            unit = (REPO_ROOT / "etc" / name).read_text(encoding="utf-8")
            (self.opt / "etc" / name).write_text(unit, encoding="utf-8")
        if standby_unit is not None:
            (units / "dgtpistandby.service").write_text(standby_unit, encoding="utf-8")
        write_executable(self.bin / "uname", f"#!/bin/sh\necho {arch}\n")
        systemctl = f'#!/bin/sh\n[ "$1" = "{failing_systemctl_verb}" ] && exit 1\nexit 0\n'
        write_executable(self.bin / "systemctl", systemctl)
        result = self.run_enable("install-dgtpi-clock.sh", (("/etc/systemd/system", str(units)),))
        return result, units

    def test_a_machine_without_a_clock_driver_fails_before_installing_anything(self):
        result, units = self.run_install(arch="x86_64")
        self.assertNotEqual(0, result.returncode)
        self.assertIn("no DGTPi clock driver for x86_64", result.stderr)
        self.assertEqual([], list(units.iterdir()))

    def test_a_socket_that_does_not_start_fails_the_install(self):
        result, _ = self.run_install(failing_systemctl_verb="restart")
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("installation complete", result.stdout)

    def test_standby_stays_optional(self):
        result, units = self.run_install()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse((units / "dgtpistandby.service").exists())

    def test_a_customized_standby_unit_keeps_everything_but_the_old_executable(self):
        old = (
            "[Unit]\nAfter=local-fs.target\n[Service]\n"
            '#ExecStart=/bin/sh -c "/opt/picochess/etc/dgtpicom"\n'
            'ExecStart=/bin/sh -c "/opt/picochess/etc/dgtpicom; /bin/systemctl --fail --no-block default"\n'
        ).replace("/opt/picochess", str(self.opt))
        result, units = self.run_install(standby_unit=old)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        unit = (units / "dgtpistandby.service").read_text(encoding="utf-8")
        expected = old.replace(
            f'ExecStart=/bin/sh -c "{self.opt}/etc/dgtpicom;', f'ExecStart=/bin/sh -c "{self.libexec}/dgtpicom;'
        )
        self.assertNotEqual(old, expected)
        self.assertEqual(expected, unit)

    def test_shipped_standby_unit_runs_the_root_owned_copy(self):
        unit = (REPO_ROOT / "etc" / "dgtpistandby.service").read_text(encoding="utf-8")
        self.assertIn('ExecStart=/bin/sh -c "/usr/local/libexec/picochess/dgtpicom;', unit)
        self.assertNotIn("/opt/picochess/etc/dgtpicom;", unit)


if __name__ == "__main__":
    unittest.main()
