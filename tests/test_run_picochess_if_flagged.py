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


class TestBootUpdateInstallUser(unittest.TestCase):
    def test_both_installer_passes_use_repository_owner(self):
        # Exercise the actual installer's user detection without running installation.
        installer = (REPO_ROOT / "install-picochess.sh").read_text(encoding="utf-8")
        parser, marker, _ = installer.partition("\nset_ini_setting() {")
        self.assertTrue(marker, "Installer parser boundary missing. Refusing to run the full installer.")
        for owner, pi_exists in (("installer-test", False), ("installer-test", True), ("pi", True)):
            with self.subTest(owner=owner, pi_exists=pi_exists), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                bin_dir = root / "bin"
                bin_dir.mkdir()
                repo = root / "repo"
                repo.mkdir()
                home = root / "home"
                home.mkdir()
                flag = home / "run_picochess_update.flag"
                flag.write_text("pico\n")
                calls = root / "calls"

                write_executable(bin_dir / "stat", f"#!/bin/sh\necho {owner}\n")
                write_executable(bin_dir / "logname", "#!/bin/sh\nexit 1\n")
                accounts = {owner}
                if pi_exists:
                    accounts.add("pi")
                entries = "\n".join(
                    f'{user}) echo "{user}:x:1000:1000::{home}:/bin/sh" ;;' for user in sorted(accounts)
                )
                write_executable(bin_dir / "getent", f'#!/bin/sh\ncase "$2" in\n{entries}\n*) exit 2 ;;\nesac\n')
                write_executable(repo / "install-picochess.sh", parser.replace("/opt/picochess", str(repo))
                                 + f'\nprintf "%s %s %s\\n" "$INSTALL_USER" "$SKIP_UPDATE" "$SKIP_ENGINES" >> "{calls}"\n')
                script = FLAGGED_SCRIPT.read_text(encoding="utf-8")
                script = script.replace("/opt/picochess", str(repo)).replace("/var/log/", f"{root}/")
                env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
                for name in ("USER", "SUDO_USER", "INSTALL_USER"):
                    env.pop(name, None)
                result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, env=env)

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(calls.read_text().splitlines(), [f"{owner} true true"] * 2)
                self.assertFalse(flag.exists())
                self.assertTrue((root / "picochess-last-update").exists())
                self.assertFalse((root / "picochess-last-update-fail").exists())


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


class TestEngineUpdateRecovery(unittest.TestCase):
    def test_incompatible_engine_job_is_retired_only_after_restore(self):
        for status, restore, retain in ((3, 0, False), (3, 1, True), (1, 0, True)):
            with self.subTest(status=status, restore=restore), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                flag = root / "run_picochess_update.flag"
                flag.write_text("engines")
                write_executable(root / "stat", "#!/bin/sh\necho pi\n")
                write_executable(root / "getent", f"#!/bin/sh\necho 'pi:x:1000:1000::{root}:/bin/sh'\n")
                for name in ("install-engines.sh", "restore-engines-from-backup.sh"):
                    write_executable(root / name, "#!/bin/sh\nexit 99\n")
                write_executable(root / "sudo", (
                    '#!/bin/sh\necho "${4##*/}" >> "$CALLS"\n'
                    'case "${4##*/}" in\n'
                    'install-engines.sh) exit "$INSTALL_STATUS" ;;\n'
                    'restore-engines-from-backup.sh) exit "$RESTORE_STATUS" ;;\n'
                    '*) exit 99 ;; esac\n'
                ))
                calls = root / "calls"
                env = dict(os.environ, PATH=f"{root}{os.pathsep}{os.environ['PATH']}", CALLS=str(calls),
                           INSTALL_STATUS=str(status), RESTORE_STATUS=str(restore))
                script = FLAGGED_SCRIPT.read_text(encoding="utf-8")
                script = script.replace("/opt/picochess", str(root)).replace("/var/log/", f"{root}/")
                result = subprocess.run(["sh", "-c", script], env=env, capture_output=True, text=True)
                self.assertEqual(status, result.returncode, result.stdout + result.stderr)
                self.assertEqual(["install-engines.sh", "restore-engines-from-backup.sh"],
                                 calls.read_text().splitlines())
                self.assertEqual(retain, flag.exists())


if __name__ == "__main__":
    unittest.main()
