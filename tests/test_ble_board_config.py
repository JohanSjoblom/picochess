import json
import os
import tempfile
import unittest
from unittest import mock

from eboard.chessnut import protocol as chessnut_protocol
from eboard.ichessone import protocol as ichessone_protocol


class TestBleBoardConfigKeepsInterface(unittest.TestCase):
    """A user-set btle_iface must survive board discovery and a failed connect."""

    CASES = [
        (chessnut_protocol, "chessnut_config.json"),
        (ichessone_protocol, "ichessone_config.json"),
    ]

    def setUp(self):
        self.cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    @staticmethod
    def _protocol(module):
        proto = module.Protocol.__new__(module.Protocol)  # skip the connecting constructor
        proto.config = {"btle_iface": 1}
        proto.trque = None
        proto.trans = None
        proto.error_condition = False
        return proto

    def test_discovery_keeps_btle_iface(self):
        for module, filename in self.CASES:
            with self.subTest(module=module.__name__):
                proto = self._protocol(module)
                transport = mock.Mock()
                transport.is_init.return_value = True
                transport.search_board.return_value = "AA:BB"
                with mock.patch.object(module, "Transport", return_value=transport):
                    proto._search_board()
                self.assertEqual(transport.search_board.call_args.args[1], 1)
                with open(filename) as f:
                    self.assertEqual(json.load(f), {"btle_iface": 1, "address": "AA:BB"})

    def test_failed_connect_keeps_btle_iface(self):
        for module, filename in self.CASES:
            with self.subTest(module=module.__name__):
                proto = self._protocol(module)
                proto.config["address"] = "AA:BB"
                proto.trans = mock.Mock()
                proto.trans.open_mt.return_value = False
                proto._connect()
                self.assertTrue(proto.error_condition)
                with open(filename) as f:
                    self.assertEqual(json.load(f), {"btle_iface": 1})


if __name__ == "__main__":
    unittest.main()
