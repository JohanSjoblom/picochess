import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


class TestKioskSupervisor(unittest.TestCase):
    def wait_for_lines(self, path: Path, expected: int, timeout: float = 5) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists() and len(path.read_text(encoding="utf-8").splitlines()) >= expected:
                return
            time.sleep(0.05)
        self.fail(f"Timed out waiting for {expected} lines in {path}")

    def test_browser_follows_picochess_service_lifecycle(self):
        repo = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            bin_dir = temp / "bin"
            bin_dir.mkdir()
            service_state = temp / "service-state"
            browser_started = temp / "browser-started"
            browser_stopped = temp / "browser-stopped"
            cursor_hidden = temp / "cursor-hidden"
            service_state.write_text("active", encoding="utf-8")

            systemctl = bin_dir / "systemctl"
            systemctl.write_text(
                "#!/bin/sh\n"
                "if [ \"$3\" = \"picochess-update.service\" ]; then exit 1; fi\n"
                f"[ \"$(cat '{service_state}')\" = \"active\" ]\n",
                encoding="utf-8",
            )
            systemctl.chmod(0o755)

            chromium = bin_dir / "chromium"
            chromium.write_text(
                "#!/bin/sh\n"
                f"echo started >> '{browser_started}'\n"
                f"trap \"echo stopped >> '{browser_stopped}'; exit 0\" HUP INT TERM\n"
                "while true; do sleep 0.05; done\n",
                encoding="utf-8",
            )
            chromium.chmod(0o755)

            ydotool = bin_dir / "ydotool"
            ydotool.write_text(
                "#!/bin/sh\n"
                f"echo hidden >> '{cursor_hidden}'\n",
                encoding="utf-8",
            )
            ydotool.chmod(0o755)

            pkill = bin_dir / "pkill"
            pkill.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            pkill.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(temp),
                    "USER": "test-user",
                    "PATH": f"{bin_dir}:{env['PATH']}",
                    "XDG_SESSION_TYPE": "wayland",
                    "PICOCHESS_KIOSK_CHROMIUM": str(chromium),
                    "PICOCHESS_KIOSK_URL": "http://127.0.0.1:8080",
                    "PICOCHESS_KIOSK_POLL_INTERVAL": "0.05",
                    "PICOCHESS_KIOSK_STARTUP_POLL_INTERVAL": "0.05",
                }
            )

            kiosk = subprocess.Popen(
                ["bash", str(repo / "kiosk.sh")],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                self.wait_for_lines(browser_started, 1)
                self.wait_for_lines(cursor_hidden, 1)
                self.assertIsNone(kiosk.poll())

                service_state.write_text("inactive", encoding="utf-8")
                self.wait_for_lines(browser_stopped, 1)
                self.assertIsNone(kiosk.poll())

                service_state.write_text("active", encoding="utf-8")
                self.wait_for_lines(browser_started, 2)
            finally:
                kiosk.terminate()
                kiosk.communicate(timeout=5)

            self.wait_for_lines(browser_stopped, 2)
            self.assertEqual(0, kiosk.returncode)

    def locks_seen_by_browser(self, lock_owner: str) -> list[str]:
        """Start the kiosk with an old profile lock; return the lock links left when the browser starts."""
        repo = Path(__file__).parents[1]
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            profile = temp / "profile"
            profile.mkdir()
            (profile / "SingletonLock").symlink_to(lock_owner)
            (profile / "SingletonSocket").symlink_to("/nonexistent/SingletonSocket")
            (profile / "SingletonCookie").symlink_to("123")
            seen = temp / "seen"
            bin_dir = temp / "bin"
            bin_dir.mkdir()
            stubs = {
                "systemctl": "exit 0",
                "pkill": "exit 0",
                "ydotool": "exit 0",
                "chromium": f"cd '{profile}' && find . -name 'Singleton*' > '{seen}'",
            }
            for name, body in stubs.items():
                stub = bin_dir / name
                stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                stub.chmod(0o755)
            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(temp),
                    "USER": "test-user",
                    "PATH": f"{bin_dir}:{env['PATH']}",
                    "XDG_SESSION_TYPE": "wayland",
                    "PICOCHESS_KIOSK_CHROMIUM": str(bin_dir / "chromium"),
                    "PICOCHESS_KIOSK_PROFILE": str(profile),
                    "PICOCHESS_KIOSK_URL": "http://127.0.0.1:8080",
                    "PICOCHESS_KIOSK_POLL_INTERVAL": "0.05",
                }
            )
            # The browser stub ends at once, and the kiosk ends with it.
            subprocess.run(["bash", str(repo / "kiosk.sh")], env=env, capture_output=True, timeout=10, check=True)
            return sorted(Path(line).name for line in seen.read_text(encoding="utf-8").splitlines())

    def test_profile_lock_of_another_hostname_is_removed(self):
        self.assertEqual([], self.locks_seen_by_browser(f"old-{os.uname().nodename}-1559"))

    def test_profile_lock_of_this_host_is_left_to_chromium(self):
        self.assertEqual(
            ["SingletonCookie", "SingletonLock", "SingletonSocket"],
            self.locks_seen_by_browser(f"{os.uname().nodename}-1559"),
        )


if __name__ == "__main__":
    unittest.main()
