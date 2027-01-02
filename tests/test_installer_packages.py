import os
import re
from pathlib import Path
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_URL = re.compile(r'releases/download/(v[\d.]+/[^"/]+)"\n\s*[A-Z0-9_]+_SHA256="([0-9a-f]{64})"')


def pinned_hashes():
    """Release and asset -> SHA-256 pinned next to its download URL in install-engines.sh."""
    return dict(RELEASE_URL.findall((REPO_ROOT / "install-engines.sh").read_text(encoding="utf-8")))


# Reports the hash the installer pins for the downloaded asset, so verification passes.
PINNED_SHA256SUM = (
    '#!/bin/sh\nurl=$(cat "$1")\n'
    'printf "%s  %s\\n" "$(grep " ${url##*/download/}$" "$PINNED_HASHES" | cut -d" " -f1)" "$1"\n'
)


class TestInstallerPackages(unittest.TestCase):
    def terminal(self, answer):
        if answer is None:
            return subprocess.DEVNULL
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        os.write(master, answer.encode())
        return slave

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        fake_bin = root / "bin"
        fake_bin.mkdir()
        self.sudo_log = root / "sudo-called"
        stubs = {
            "getent": (
                '#!/bin/sh\n[ "$1" = passwd ] && [ "$2" = installer-test ] || exit 2\n'
                'printf "installer-test:x:1000:1000:Test:%s:/bin/sh\\n" "$HOME"\n'
            ),
            "sudo": '#!/bin/sh\nprintf "unexpected sudo call\\n" > "$SUDO_LOG"\nexit 1\n',
        }
        for name, contents in stubs.items():
            path = fake_bin / name
            path.write_text(contents)
            path.chmod(0o755)
        self.env = {
            **os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "USER": "installer-test", "SUDO_USER": "installer-test", "HOME": str(root),
            "SUDO_LOG": str(self.sudo_log),
        }

    def tearDown(self):
        self.assertFalse(self.sudo_log.exists(), "Installer tests must not invoke sudo")

    def test_artwork_overlay_dependencies_are_optional_and_independent(self):
        source = (REPO_ROOT / "install-picochess.sh").read_text()
        package_step = source.split("# Optional window tools and bindings for the retro artwork overlay.\n", 1)[1]
        package_step = package_step.split("if apt-cache show ydotool", 1)[0]
        result = subprocess.run(
            ["sh", "-ec", 'apt() { printf "%s\\n" "$3"; [ "$3" = gir1.2-wnck-3.0 ]; }\n' + package_step],
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(
            ["wlrctl", "python3-gi", "gir1.2-gtklayershell-0.1", "gir1.2-wnck-3.0"],
            result.stdout.splitlines(),
        )
        self.assertIn("failed to install package 'gir1.2-gtklayershell-0.1'", result.stderr)
        self.assertNotIn("failed to install package 'gir1.2-wnck-3.0'", result.stderr)

    def test_help_is_safe_without_an_install_user(self):
        for script in ("install-picochess.sh", "install-engines.sh"):
            with self.subTest(script=script):
                result = subprocess.run(
                    ["sh", str(REPO_ROOT / script), "--help"],
                    env={**self.env, "USER": "root", "SUDO_USER": "root"},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn("small|large", result.stdout)
                self.assertIn("headless or desktop", result.stdout)

    def test_main_installer_keeps_package_and_hardware_options_independent(self):
        # Stop before installation: exercise the real parser without system changes.
        source = (REPO_ROOT / "install-picochess.sh").read_text()
        parser = source.split("set_ini_setting()", 1)[0]
        parser += '\nprintf "%s %s %s %s\\n" "$ENGINE_VARIANT" "$EXPLICIT_ENGINE_VARIANT" '
        parser += '"$INSTALL_DGTPI" "$INSTALL_KIOSK"\n'
        cases = [
            ([], "small false false false"),
            (["small"], "small true false false"),
            (["large"], "large true false false"),
            (["lite"], "large true false false"),
            (["large", "dgtpi", "kiosk"], "large true true true"),
            (["pico", "lite", "dgtpi"], "large true true false"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                result = subprocess.run(
                    ["sh", "-c", parser, "installer-test", *args],
                    env=self.env,
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(expected, result.stdout.splitlines()[-1])
                self.assertEqual("lite" in args, "deprecated" in result.stderr)

    def test_main_installer_only_replaces_existing_engines_for_large(self):
        source = (REPO_ROOT / "install-picochess.sh").read_text()
        parser = source.split("set_ini_setting()", 1)[0]
        parser += source[source.index("engines_present()"):source.index("# This script can run before")]
        engine_step = source.split("# install engines as install user if needed\n", 1)[1]
        engine_step = engine_step.split("# Remove empty gamesdb placeholder", 1)[0]
        cases = [
            (True, [], []),
            (True, ["pico"], []),
            (True, ["small"], []),
            (True, ["pico", "small"], []),
            (True, ["large"], ["backup", "install large"]),
            (True, ["lite"], ["backup", "install large"]),
            (True, ["large", "noengines"], []),
            (False, [], ["install small"]),
            (False, ["pico"], ["install small"]),
            (False, ["small"], ["install small"]),
            (False, ["large"], ["install large"]),
            (False, ["small", "noengines"], []),
        ]
        for arch in ("aarch64", "x86_64"):
            for existing, args, expected in cases:
                with self.subTest(arch=arch, existing=existing, args=args), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    fake_bin = root / "bin"
                    fake_bin.mkdir()
                    calls = root / "calls"
                    for relative, text in {
                        "bin/uname": 'printf "%s\\n" "$TEST_ARCH"\n',
                        "bin/sudo": '[ "$1" = -u ] || exit 99\nshift 2\n'
                                    '[ "$PWD" = "$TEST_REPO_DIR" ] || exit 99\n'
                                    'case "$1" in\n'
                                    './install-engines.sh) printf "install %s\\n" "$2" >> "$CALL_LOG" ;;\n'
                                    './move-engines-to-backup.sh) printf "backup\\n" >> "$CALL_LOG"\n'
                                    'exit "${BACKUP_STATUS:-0}" ;;\n'
                                    '*) exit 99 ;; esac\n',
                        "install-engines.sh": 'printf "install %s\\n" "$1" >> "$CALL_LOG"\n',
                        "move-engines-to-backup.sh": 'printf "backup\\n" >> "$CALL_LOG"\n',
                    }.items():
                        path = root / relative
                        path.write_text("#!/bin/sh\n" + text)
                        path.chmod(0o755)
                    sentinel = root / "engines" / arch / "my-engine"
                    weights = root / "engines/lc0_weights/my-network"
                    if existing:
                        for path in (sentinel, weights):
                            path.parent.mkdir(parents=True, exist_ok=True)
                            path.write_bytes(b"existing resource")
                    command = ["sh", "-c", parser + '\nREPO_DIR="$TEST_REPO_DIR"\n' + engine_step,
                               "installer-test", *args]
                    env = {**self.env, "PATH": f"{fake_bin}:{self.env['PATH']}", "TEST_REPO_DIR": str(root),
                           "TEST_ARCH": arch, "CALL_LOG": str(calls), "BACKUP_STATUS": "0"}
                    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual(expected, calls.read_text().splitlines() if calls.exists() else [])
                    if "backup" in expected:
                        calls.write_text("")
                        env["BACKUP_STATUS"] = "1"
                        result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
                        self.assertNotEqual(0, result.returncode)
                        self.assertEqual(["backup"], calls.read_text().splitlines())
                    if existing and not expected:
                        self.assertEqual(b"existing resource", sentinel.read_bytes())
                        self.assertEqual(b"existing resource", weights.read_bytes())

    def test_main_installer_adds_install_user_to_dialout_once(self):
        # Serial and Bluetooth e-board ports are root:dialout 0660; usermod is a recording stub.
        source = (REPO_ROOT / "install-picochess.sh").read_text()
        step = source.split("DIALOUT_RELOGIN_REQUIRED=false\n", 1)[1]
        step = step.split("# following lines are for running leela-chess-zero", 1)[0]
        cases = [
            ("installer-test sudo", ["-aG dialout installer-test"], "true"),
            ("installer-test dialout sudo", [], "false"),
            (None, [], "false"),
        ]
        for groups, expected, relogin in cases:
            with self.subTest(groups=groups), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                fake_bin = root / "bin"
                fake_bin.mkdir()
                calls = root / "calls"
                for name, text in {
                    "getent": '[ "$1 $2" = "group dialout" ] && [ -n "$TEST_GROUPS" ]\n',
                    "id": 'printf "%s\\n" "$TEST_GROUPS"\n',
                    "usermod": 'printf "%s\\n" "$*" >> "$CALL_LOG"\n',
                }.items():
                    path = fake_bin / name
                    path.write_text("#!/bin/sh\n" + text)
                    path.chmod(0o755)
                result = subprocess.run(
                    ["sh", "-c", 'INSTALL_USER=installer-test\nDIALOUT_RELOGIN_REQUIRED=false\n'
                     + step + 'printf "%s\\n" "$DIALOUT_RELOGIN_REQUIRED"\n'],
                    env={**self.env, "PATH": f"{fake_bin}:{self.env['PATH']}",
                         "TEST_GROUPS": groups or "", "CALL_LOG": str(calls)},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(relogin, result.stdout.splitlines()[-1])
                self.assertEqual(expected, calls.read_text().splitlines() if calls.exists() else [])
                self.assertEqual(groups is None, "group 'dialout' not found" in result.stderr)

    def install_engines(self, arch, variant, *, existing_weights=False, sha256sum=None, tar=None, root=None,
                        glibc="2.41", cxx=32, answer=None, cancelled=False, extra=()):
        # Real script, isolated filesystem; replace downloads/extraction with logs.
        # The fake download holds its URL, and the fake sha256sum reports the hash the
        # script pins for that asset, so the real verify_sha256 check passes.
        with tempfile.TemporaryDirectory() as directory:
            root = root or Path(directory)  # a caller's root keeps the installed state between runs
            fake_bin = root / "bin"
            fake_bin.mkdir(exist_ok=True)
            library = root / "libstdc++.so.6"
            library.write_bytes(b"\0".join(f"GLIBCXX_3.4.{n}".encode() for n in range(28, cxx + 1)))
            hashes = root / "pinned-hashes"
            hashes.write_text("".join(f"{digest} {name}\n" for name, digest in pinned_hashes().items()))
            stubs = {
                "uname": '#!/bin/sh\nprintf "%s\\n" "$TEST_ARCH"\n',
                "getconf": f'#!/bin/sh\necho "glibc {glibc}"\n',
                "ldconfig": f'#!/bin/sh\necho "libstdc++.so.6 (libc6,x86-64) => {library}"\n',
                "curl": '#!/bin/sh\nprintf "%s\\n" "$4" >> "$DOWNLOAD_LOG"\nprintf "%s" "$4" > "$3"\n',
                "sha256sum": sha256sum or PINNED_SHA256SUM,
                "tar": tar or '#!/bin/sh\nprintf "%s\\n" "$2" >> "$TAR_LOG"\n',
            }
            for name, contents in stubs.items():
                path = fake_bin / name
                path.write_text(contents)
                path.chmod(0o755)
            if existing_weights:
                weights = root / "engines/lc0_weights"
                weights.mkdir(parents=True)
                (weights / "custom.pb.gz").write_bytes(b"user network")
            log = root / "downloads"
            result = subprocess.run(
                ["sh", str(REPO_ROOT / "install-engines.sh"), variant, *extra],
                stdin=self.terminal(answer), timeout=10,
                env={
                    **self.env, "PATH": f"{fake_bin}:{self.env['PATH']}",
                    "REPO_DIR": str(root), "HOME": str(root),
                    "TEST_ARCH": arch, "DOWNLOAD_LOG": str(log),
                    "PINNED_HASHES": str(hashes), "TAR_LOG": str(root / "tar-calls"),
                },
                capture_output=True, text=True, check=False,
            )
            if cancelled:
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(log.exists())
                self.assertFalse((root / "engines").exists())
                return [], result
            if sha256sum or tar:
                return result, (root / "tar-calls").exists()
            self.assertEqual(0, result.returncode, result.stderr)
            if existing_weights:
                self.assertEqual(b"user network", (weights / "custom.pb.gz").read_bytes())
                self.assertFalse((weights / "tinygyal-8.pb.gz").exists())
            return log.read_text().splitlines(), result

    def test_large_and_legacy_alias_select_identical_bundles_on_both_architectures(self):
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch):
                large, result = self.install_engines(arch, "large")
                legacy, alias_result = self.install_engines(arch, "lite")
                self.assertEqual(large, legacy)
                self.assertEqual(7, len(large))
                for component in ("large.tar.gz", "mame", "rodent3", "rodent4", "pgn_audio"):
                    self.assertTrue(any(component in url for url in large), component)
                for index, url in enumerate(large):
                    release = "v4.4.2" if index < 2 else "v4.4.1"
                    self.assertIn(f"/{release}/", url)
                    self.assertNotIn("lite", url)
                for url in large[:4]:
                    self.assertIn("large.tar.gz", url)
                self.assertIn(
                    "https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/lc0_weights.tar.gz",
                    large,
                )
                self.assertIn("variant: large", result.stdout)
                self.assertNotIn("deprecated", result.stderr)
                self.assertIn('use "large" instead', alias_result.stderr)

    def test_small_excludes_large_addons_on_both_architectures(self):
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch):
                urls, _ = self.install_engines(arch, "small")
                self.assertEqual(3, len(urls))
                self.assertTrue(all("/v4.4.1/" in url for url in urls))
                self.assertIn("small.tar.gz", urls[0])
                self.assertIn(
                    "https://github.com/JohanSjoblom/picochess/releases/download/v4.4.1/lc0_weights.tar.gz",
                    urls,
                )
                self.assertTrue(any("script_engines" in url for url in urls))

    def test_bookworm_uses_historical_binaries_and_current_shared_data(self):
        for arch in ("aarch64", "x86_64"):
            for variant in ("small", "large", "lite"):
                with self.subTest(arch=arch, variant=variant):
                    limited = arch == "x86_64" and variant != "small"
                    urls, result = self.install_engines(arch, variant, glibc="2.36", cxx=30,
                                                        answer="2\n" if limited else None)
                    current, _ = self.install_engines(arch, variant)
                    if limited:
                        self.assertEqual(current, urls)
                        self.assertIn("latest large package (v4.4.2)", result.stderr)
                        self.assertNotIn("historical", result.stdout)
                        continue
                    files = [url.split("/download/")[1] for url in urls]
                    expected = ([f"v4.2.0/engines-{arch}-small.tar.gz"] if variant == "small" else
                                [f"v4.2.0/{arch}_engines_lite.tar.gz", f"v4.2.0/{arch}_mame_lite.tar.gz"])
                    self.assertEqual(expected, files[:len(expected)])
                    self.assertEqual(current[len(expected):], urls[len(expected):])
                    self.assertIn("historical", result.stdout)
                    self.assertNotIn("Selection", result.stderr)

    def test_limited_large_prompt(self):
        for answer in ("\n", "invalid\n1\n"):
            urls, result = self.install_engines("x86_64", "large", glibc="2.36", answer=answer)
            self.assertEqual(3, len(urls))
            self.assertIn("engines-x86_64-small", urls[0])
            self.assertIn("Selection [1]", result.stderr)
        for answer in ("3\n", "\x04", None):
            _, result = self.install_engines("x86_64", "lite", cxx=31, answer=answer, cancelled=True)
            self.assertIn("cancelled", result.stderr)
            self.assertIn("small", result.stderr)
        urls, result = self.install_engines("x86_64", "large", glibc="2.36",
                                            answer="", extra=("--confirmed-limited",))
        current, _ = self.install_engines("x86_64", "large")
        self.assertEqual(current, urls)
        self.assertNotIn("Selection", result.stderr)

    def test_main_preflight_before_system_changes(self):
        main = (REPO_ROOT / "install-picochess.sh").read_text()
        engines = (REPO_ROOT / "install-engines.sh").read_text()
        block = re.compile(r"# BEGIN engine selection.*?# END engine selection", re.S)
        self.assertEqual(block.search(main).group(), block.search(engines).group())
        parser = main.split("set_ini_setting()", 1)[0]
        preflight = main[main.index("# BEGIN engine selection"):main.index('if [ "$SKIP_UPDATE" = false ]')]
        root = Path(self.env["HOME"])
        for command, output in (("uname", "x86_64"), ("getconf", "glibc 2.36")):
            stub = root / "bin" / command
            stub.write_text(f"#!/bin/sh\necho {output}\n")
            stub.chmod(0o755)
        for answer, expected in (("\n", "small"), ("2\n", "large --confirmed-limited"),
                                 ("3\n", None), (None, None)):
            script = parser + '\nREPO_DIR="$HOME"\n' + preflight + '\necho "$ENGINE_VARIANT $ENGINE_CONFIRMATION"'
            result = subprocess.run(["sh", "-c", script, "test", "large"], env=self.env,
                                    stdin=self.terminal(answer), capture_output=True, text=True, timeout=5)
            self.assertEqual(expected is None, result.returncode != 0)
            if expected:
                self.assertEqual(expected, result.stdout.strip().splitlines()[-1])

    def test_below_historical_minimum_stops_before_prompt_or_download(self):
        for arch in ("aarch64", "x86_64"):
            for variant in ("small", "large"):
                for glibc, cxx, required in (("2.33", 32, "2.34"), ("2.9", 30, "2.34"),
                                              ("2.41", 29, "GLIBCXX_3.4.30")):
                    with self.subTest(arch=arch, variant=variant, glibc=glibc, cxx=cxx):
                        _, result = self.install_engines(arch, variant, glibc=glibc, cxx=cxx,
                                                         answer="2\n", cancelled=True)
                        self.assertEqual(3, result.returncode)
                        self.assertIn(required, result.stderr)
                        self.assertNotIn("Selection", result.stderr)

    def test_main_skips_runtime_check_only_when_preserving_or_skipping_engines(self):
        main = (REPO_ROOT / "install-picochess.sh").read_text()
        script = main.split("set_ini_setting()", 1)[0] + '\nREPO_DIR="$HOME"\n'
        script += main[main.index("# BEGIN engine selection"):main.index('if [ "$SKIP_UPDATE" = false ]')]
        root = Path(self.env["HOME"])
        for arch in ("aarch64", "x86_64"):
            for command, output in (("uname", arch), ("getconf", "glibc 2.31")):
                stub = root / "bin" / command
                stub.write_text(f"#!/bin/sh\necho {output}\n")
                stub.chmod(0o755)
            for existing in (False, True):
                if existing:
                    folder = root / "engines" / arch
                    folder.mkdir(parents=True)
                    (folder / "engine").touch()
                for variant in ("small", "large", "noengines"):
                    with self.subTest(arch=arch, variant=variant, existing=existing):
                        result = subprocess.run(["sh", "-c", script, "test", variant], env=self.env,
                                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
                        skipped = variant == "noengines" or (variant == "small" and existing)
                        self.assertEqual(skipped, result.returncode == 0, result.stderr)

    def test_runtime_thresholds(self):
        for arch, variant, glibc, cxx, release in (
            ("aarch64", "small", "2.38", 30, "v4.4.1"),
            ("aarch64", "large", "2.38", 31, "v4.2.0"),
            ("x86_64", "small", "2.38", 31, "v4.2.0"),
            ("x86_64", "large", "2.38", 32, "v4.4.2"),
            ("x86_64", "small", "2.37", 32, "v4.2.0"),
            ("aarch64", "small", "2.34", 30, "v4.2.0"),
            ("x86_64", "small", "2.100", 32, "v4.4.1"),
            ("x86_64", "small", "unknown", 32, "v4.4.1"),
        ):
            with self.subTest(arch=arch, variant=variant, glibc=glibc, cxx=cxx):
                urls, result = self.install_engines(arch, variant, glibc=glibc, cxx=cxx)
                self.assertIn(f"/{release}/", urls[0])
                if glibc == "unknown":
                    self.assertIn("incomplete Linux runtime detection", result.stderr)

    def test_every_release_download_is_pinned_and_verified(self):
        for script in ("install-engines.sh", "install-books-games.sh"):
            with self.subTest(script=script):
                text = (REPO_ROOT / script).read_text(encoding="utf-8")
                urls = re.findall(r'_URL="https://github.com/JohanSjoblom/picochess/releases/download/', text)
                pins = re.findall(r'_SHA256="[0-9a-f]{64}"', text)
                self.assertTrue(urls)
                self.assertEqual(len(urls), len(pins))
                # extract_verified checks the hash before its own tar call.
                helper = re.search(r"^extract_verified\(\) \{\n(.*?)^\}\n", text, re.M | re.S)
                if helper:
                    self.assertTrue(helper.group(1).lstrip().startswith("verify_sha256"))
                    text = text.replace(helper.group(0), "")
                for line in text.splitlines():
                    if line.strip().startswith(("tar -xzf", "verify_sha256")) and "tar -xzf" in line:
                        self.assertIn("verify_sha256", line)

    def test_checksum_mismatch_stops_before_extraction(self):
        wrong = '#!/bin/sh\nprintf "%064d  %s\\n" 0 "$1"\n'
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch):
                result, extracted = self.install_engines(arch, "small", sha256sum=wrong)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("SHA-256 mismatch", result.stderr)
                self.assertFalse(extracted)

    def test_checksum_mismatch_leaves_no_directory_and_the_retry_installs(self):
        wrong = '#!/bin/sh\nprintf "%064d  %s\\n" 0 "$1"\n'
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                result, extracted = self.install_engines(arch, "small", sha256sum=wrong, root=root)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(extracted)
                self.assertFalse((root / "engines" / arch).exists())

                self.install_engines(arch, "small", root=root)
                self.assertTrue((root / "engines" / arch).is_dir())
                extracted = (root / "tar-calls").read_text().splitlines()
                self.assertTrue(any(line.endswith("small.tar.gz") for line in extracted), extracted)

    def test_checksum_mismatch_keeps_an_existing_file_at_the_target(self):
        wrong = '#!/bin/sh\nprintf "%064d  %s\\n" 0 "$1"\n'
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / "engines" / arch
                target.parent.mkdir()
                target.write_text("user data")
                result, extracted = self.install_engines(arch, "small", sha256sum=wrong, root=root)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("SHA-256 mismatch", result.stderr)
                self.assertFalse(extracted)
                self.assertEqual("user data", target.read_text())

    def test_failed_mkdir_keeps_a_dangling_link_at_the_target(self):
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / "engines" / arch
                target.parent.mkdir()
                target.symlink_to(root / "missing")
                # A custom sha256sum returns the result; this one still matches the pin.
                result, extracted = self.install_engines(arch, "small", sha256sum=PINNED_SHA256SUM, root=root)
                self.assertNotEqual(0, result.returncode)
                self.assertNotIn("SHA-256 mismatch", result.stderr)
                self.assertFalse(extracted)
                self.assertTrue(target.is_symlink())
                self.assertEqual(root / "missing", Path(os.readlink(target)))

    def add_backup(self, root, name):
        # The real restore script and a backup it would copy over the target.
        (root / "restore-engines-from-backup.sh").write_bytes(
            (REPO_ROOT / "restore-engines-from-backup.sh").read_bytes())
        backup = root / "pico_backups/current/engines_backup" / name
        backup.mkdir(parents=True)
        (backup / "marker").write_text("backup")

    def run_resource_script(self, script, *args):
        root = Path(self.env["HOME"])
        return subprocess.run(
            ["sh", str(REPO_ROOT / script), *args], cwd=root,
            env={**self.env, "REPO_DIR": str(root)}, capture_output=True, text=True, timeout=10,
        )

    def test_small_backup_restores_without_optional_resources_from_previous_backup(self):
        root = Path(self.env["HOME"])
        self.add_backup(root, "mame_emulation")
        resources = (os.uname().machine, "lc0_weights", "script_engines")
        for name in resources:
            folder = root / "engines" / name
            folder.mkdir(parents=True)
            (folder / "marker").write_text(name)
        backup = self.run_resource_script("move-engines-to-backup.sh")
        self.assertEqual(0, backup.returncode, backup.stderr)
        self.assertFalse(any((root / "engines").iterdir()))
        restore = self.run_resource_script("restore-engines-from-backup.sh")
        self.assertEqual(0, restore.returncode, restore.stderr)
        for name in resources:
            self.assertEqual(name, (root / "engines" / name / "marker").read_text())
        self.assertFalse((root / "engines/mame_emulation").exists())
        self.assertNotEqual(0, self.run_resource_script("restore-engines-from-backup.sh", "mame").returncode)

    def test_restore_all_reports_missing_arch_and_failed_optional_copy(self):
        root = Path(self.env["HOME"])
        self.add_backup(root, "rodent3")
        self.assertNotEqual(0, self.run_resource_script("restore-engines-from-backup.sh").returncode)
        self.add_backup(root, os.uname().machine)
        stub = root / "bin/cp"
        stub.write_text('#!/bin/sh\ncase "$2" in */rodent3) exit 1 ;; esac\nexec /bin/cp "$@"\n')
        stub.chmod(0o755)
        self.assertNotEqual(0, self.run_resource_script("restore-engines-from-backup.sh").returncode)

    def test_failed_backup_rolls_back_live_resources_and_keeps_previous_backup(self):
        root = Path(self.env["HOME"])
        arch = os.uname().machine
        self.add_backup(root, arch)
        for name in (arch, "mame_emulation", "pgn_engine/pgn_audio"):
            folder = root / "engines" / name
            folder.mkdir(parents=True)
            (folder / "marker").write_text(name)
        stub = root / "bin/mv"
        stub.write_text(
            '#!/bin/sh\ncase "$2" in "$REPO_DIR/engines/pgn_engine/pgn_audio") '
            '[ "$FAIL_PUBLISH" = no ] && exit 1 ;; esac\n'
            'case "$3" in "$HOME/pico_backups/current/engines_backup") '
            '[ "$FAIL_PUBLISH" = yes ] && [ -d "$2/pgn_engine" ] && exit 1 ;; esac\n'
            'exec /bin/mv "$@"\n'
        )
        stub.chmod(0o755)
        for publish in ("no", "yes"):
            with self.subTest(publish=publish):
                self.env["FAIL_PUBLISH"] = publish
                result = self.run_resource_script("move-engines-to-backup.sh")
                self.assertNotEqual(0, result.returncode)
                for name in (arch, "mame_emulation", "pgn_engine/pgn_audio"):
                    self.assertEqual(name, (root / "engines" / name / "marker").read_text())
                current = root / "pico_backups/current"
                self.assertEqual([current / "engines_backup"], list(current.iterdir()))
                self.assertEqual("backup", (current / "engines_backup" / arch / "marker").read_text())

    def test_backup_does_not_replace_a_target_the_installer_left_untouched(self):
        wrong = '#!/bin/sh\nprintf "%064d  %s\\n" 0 "$1"\n'
        for arch in ("aarch64", "x86_64"):
            cases = [(arch, wrong, "file"), (arch, wrong, "link"), (arch, PINNED_SHA256SUM, "file"),
                     (arch, PINNED_SHA256SUM, "link"),
                     ("lc0_weights", PINNED_SHA256SUM, "file"), ("lc0_weights", PINNED_SHA256SUM, "link")]
            for name, sha256sum, kind in cases:
                mismatch = sha256sum == wrong
                with self.subTest(arch=arch, target=name, kind=kind, mismatch=mismatch), \
                        tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.add_backup(root, name)
                    target = root / "engines" / name
                    target.parent.mkdir()
                    if kind == "file":
                        target.write_text("user data")
                    else:
                        target.symlink_to(root / "missing")
                    result, _ = self.install_engines(arch, "small", sha256sum=sha256sum, root=root)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("Extraction failed", result.stderr)
                    self.assertEqual(mismatch, "SHA-256 mismatch" in result.stderr)
                    self.assertNotIn("Restoring", result.stdout)
                    if kind == "file":
                        self.assertEqual("user data", target.read_text())
                    else:
                        self.assertEqual(root / "missing", Path(os.readlink(target)))

    def test_failed_extraction_still_restores_the_backup(self):
        failing_tar = '#!/bin/sh\nprintf "%s\\n" "$2" >> "$TAR_LOG"\nexit 1\n'
        for arch in ("aarch64", "x86_64"):
            with self.subTest(arch=arch), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                self.add_backup(root, arch)
                result, extracted = self.install_engines(arch, "small", tar=failing_tar, root=root)
                self.assertNotEqual(0, result.returncode)
                self.assertTrue(extracted)
                self.assertIn(f"Restoring engines/{arch} from backup", result.stdout)
                self.assertEqual("backup", (root / "engines" / arch / "marker").read_text())

    def test_engine_installer_requires_a_valid_package(self):
        for args in ([], ["medium"], ["invalid"]):
            with self.subTest(args=args):
                result = subprocess.run(
                    ["sh", str(REPO_ROOT / "install-engines.sh"), *args],
                    env=self.env,
                    capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(0, result.returncode)
                self.assertIn("small|large", result.stdout)

    def test_existing_weights_folder_is_reused_without_checking_individual_networks(self):
        for arch in ("aarch64", "x86_64"):
            for variant in ("small", "large"):
                with self.subTest(arch=arch, variant=variant):
                    urls, _ = self.install_engines(arch, variant, existing_weights=True)
                    self.assertFalse(any("lc0_weights" in url for url in urls))
