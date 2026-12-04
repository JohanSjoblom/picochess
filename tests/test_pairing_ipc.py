import asyncio
import importlib.machinery
import importlib.util
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

import pairing_ipc

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_pair_phone():
    loader = importlib.machinery.SourceFileLoader("pair_phone", str(REPO_ROOT / "pair-phone"))
    spec = importlib.util.spec_from_loader("pair_phone", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@unittest.skipUnless(hasattr(os, "getuid"), "Unix sockets only")
class TestPairingSocketLocation(unittest.TestCase):
    def setUp(self):
        # Short base path: AF_UNIX paths are limited to about 100 bytes.
        self.base = tempfile.mkdtemp(dir="/tmp")
        self.addCleanup(shutil.rmtree, self.base, True)

    def start_bridge(self, socket_path):
        async def run():
            bridge = pairing_ipc.PairingBridge(asyncio.get_running_loop(), lambda text: None, socket_path)
            await bridge.start()
            await asyncio.sleep(0)  # let serve_forever start before closing, as in normal use
            await bridge.close()

        asyncio.run(run())

    def test_default_path_is_in_a_per_user_directory_not_shared_tmp(self):
        path = pairing_ipc.default_socket_path(1000)
        self.assertEqual(path, "/tmp/picochess-1000/pairing.sock")
        self.assertNotEqual(os.path.dirname(path), "/tmp")

    def test_pair_phone_uses_the_directory_of_the_sudo_user(self):
        old = os.environ.get("SUDO_UID")
        os.environ["SUDO_UID"] = "1000"
        try:
            pair_phone = load_pair_phone()
        finally:
            if old is None:
                del os.environ["SUDO_UID"]
            else:
                os.environ["SUDO_UID"] = old
        self.assertEqual(pair_phone.SOCKET_DEFAULT, pairing_ipc.default_socket_path(1000))
        self.assertEqual(pair_phone.SOCKET_UID, 1000)

    def test_start_creates_a_private_directory(self):
        socket_dir = os.path.join(self.base, "sock")
        self.start_bridge(os.path.join(socket_dir, "pairing.sock"))
        self.assertEqual(stat.S_IMODE(os.lstat(socket_dir).st_mode) & 0o077, 0)
        self.assertTrue(pairing_ipc.is_private_dir(socket_dir, os.getuid()))

    def test_start_refuses_a_directory_others_can_write(self):
        socket_dir = os.path.join(self.base, "sock")
        os.mkdir(socket_dir)
        os.chmod(socket_dir, 0o777)
        with self.assertRaises(PermissionError):
            self.start_bridge(os.path.join(socket_dir, "pairing.sock"))
        self.assertFalse(os.path.exists(os.path.join(socket_dir, "pairing.sock")))

    def test_private_dir_check_rejects_other_owners_and_symlinks(self):
        socket_dir = os.path.join(self.base, "sock")
        os.mkdir(socket_dir, 0o700)
        link = os.path.join(self.base, "link")
        os.symlink(socket_dir, link)
        for module in (pairing_ipc, load_pair_phone()):
            self.assertTrue(module.is_private_dir(socket_dir, os.getuid()))
            self.assertFalse(module.is_private_dir(socket_dir, os.getuid() + 1))
            self.assertFalse(module.is_private_dir(link, os.getuid()))
            self.assertFalse(module.is_private_dir(os.path.join(self.base, "missing"), os.getuid()))


if __name__ == "__main__":
    unittest.main()
