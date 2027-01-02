from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_uci import configure_bundled_syzygy, verified_syzygy_path


class SyzygyPackTest(unittest.TestCase):
    def test_requires_marker_and_both_intact_table_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            self.assertIsNone(verified_syzygy_path(directory))
            tables = {"KQvK.rtbw": bytes.fromhex("71e8235d") + b"\0" * 28,
                      "KQvK.rtbz": bytes.fromhex("d7660ca5") + b"\0" * 28}
            for name, data in tables.items():
                (directory / name).write_bytes(data)
            self.assertIsNone(verified_syzygy_path(directory))
            marker = directory / "SHA256SUMS"
            lines = [sha256(tables["KQvK.rtbw"]).hexdigest() + "  ./KQvK.rtbw",
                     sha256(tables["KQvK.rtbz"]).hexdigest() + " *KQvK.rtbz"]
            marker.write_text("\n".join(lines))
            self.assertEqual(verified_syzygy_path(directory), str(directory.resolve()))
            marker.write_text("\n".join(lines + lines[:1]))
            self.assertIsNone(verified_syzygy_path(directory))
            marker.write_text("\n".join(lines))
            (directory / "KQvK.rtbz").write_bytes(tables["KQvK.rtbz"][:-1] + b"!")
            self.assertIsNone(verified_syzygy_path(directory))
            (directory / "KQvK.rtbz").unlink()
            self.assertIsNone(verified_syzygy_path(directory))


class SyzygyChannelTest(unittest.IsolatedAsyncioTestCase):
    async def test_configures_only_when_enabled_and_option_exists(self):
        events = []
        class Protocol:
            options = {}
            async def configure(self, opts):
                events.append(opts)
            async def ping(self):
                events.append("ready")
        protocol = Protocol()
        await configure_bundled_syzygy(protocol, "/test/files/pico-extra-syzygy")
        self.assertEqual(events, [])
        protocol.options["SyzygyPath"] = object()
        await configure_bundled_syzygy(protocol, None)
        self.assertEqual(events, [])
        await configure_bundled_syzygy(protocol, "/test/files/pico-extra-syzygy")
        self.assertEqual(events, [{"SyzygyPath": "/test/files/pico-extra-syzygy"}, "ready"])
