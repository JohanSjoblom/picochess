#!/usr/bin/env python3

import contextlib
import importlib
import itertools
import unittest
from unittest import mock

import eboard.chesslink.chess_link as cl
import eboard.chesslink.chess_link_protocol as clp
import eboard.chesslink.chess_link_usb as chess_link_usb


class FakeSerial:
    """Serial port that replays a fixed reply, or chatters forever, one byte every `delay` seconds."""

    def __init__(self, reply=None, delay=0.01):
        self.reply = iter(reply) if reply is not None else itertools.repeat("U")
        self.delay = delay
        self.timeout = 2
        self.dtr = 1
        self.clock = None  # shared [seconds], set by fake_ports

    def read(self):
        # Like pyserial: wait up to `timeout` for the next byte, then give up with b"".
        if self.delay > self.timeout:
            self.clock[0] += self.timeout
            return b""
        self.clock[0] += self.delay
        return next(self.reply, "").encode()

    def write(self, data):
        pass

    def flush(self):
        pass

    def close(self):
        pass


@contextlib.contextmanager
def fake_ports(ports):
    """One fake device per serial port, and a clock that moves only while a device reads."""
    clock = [0.0]
    for device in ports.values():
        device.clock = clock
    devices = iter(ports.values())
    with mock.patch.object(
        chess_link_usb.serial.tools.list_ports,
        "comports",
        return_value=[mock.Mock(device=name) for name in ports],
    ), mock.patch.object(chess_link_usb.Transport, "usb_port_check", return_value=True), mock.patch.object(
        chess_link_usb.serial, "Serial", side_effect=lambda *args, **kwargs: next(devices)
    ), mock.patch.object(
        chess_link_usb.time, "monotonic", new=lambda: clock[0]
    ):
        yield clock


class TestChessLinkTransport(unittest.TestCase):

    def test_usb_transport_name_is_importable(self):
        tr = chess_link_usb.Transport(None)
        module = importlib.import_module(tr.get_name())
        self.assertIs(module.Transport, chess_link_usb.Transport)

    def test_search_board_finds_usb_board(self):
        link = cl.ChessLink.__new__(cl.ChessLink)
        link.mill_config = None
        link.trans = None
        link.trque = None
        with mock.patch.object(chess_link_usb.Transport, "is_init", return_value=True), mock.patch.object(
            chess_link_usb.Transport, "search_board", return_value="/dev/ttyUSB0"
        ), mock.patch.object(cl.tri, "Transport") as ble, mock.patch.object(cl.ChessLink, "write_configuration"):
            link._search_board()
        self.assertIsInstance(link.trans, chess_link_usb.Transport)
        self.assertEqual(link.mill_config["transport"], "eboard.chesslink.chess_link_usb")
        self.assertEqual(link.mill_config["address"], "/dev/ttyUSB0")
        ble.assert_not_called()

    def test_port_scan_moves_on_from_a_device_that_never_answers(self):
        version = clp.add_block_crc("v0110")
        with fake_ports({"/dev/ttyACM0": FakeSerial(), "/dev/ttyUSB0": FakeSerial(version)}):
            port = chess_link_usb.Transport(None).search_board()
        self.assertEqual(port, "/dev/ttyUSB0")

    def test_port_scan_moves_on_from_a_slow_version_reply(self):
        version = clp.add_block_crc("v0110")
        slow = FakeSerial(version, delay=1.9)
        with fake_ports({"/dev/ttyACM0": slow, "/dev/ttyUSB0": FakeSerial(version)}) as clock:
            port = chess_link_usb.Transport(None).search_board()
        self.assertEqual(port, "/dev/ttyUSB0")
        # The slow port gave up exactly at its 5 s deadline; the fast reply took 7 reads.
        self.assertAlmostEqual(clock[0], chess_link_usb.PROBE_TIMEOUT + 7 * 0.01)

    def test_search_falls_back_to_ble_when_usb_device_never_answers(self):
        link = cl.ChessLink.__new__(cl.ChessLink)
        link.mill_config = None
        link.trans = None
        link.trque = None
        ble = mock.Mock()
        ble.is_init.return_value = True
        ble.get_name.return_value = "eboard.chesslink.chess_link_bluepy"
        ble.search_board.return_value = "AA:BB:CC:DD:EE:FF"
        with fake_ports({"/dev/ttyACM0": FakeSerial()}), mock.patch.object(
            chess_link_usb.Transport, "is_init", return_value=True
        ), mock.patch.object(cl.tri, "Transport", return_value=ble), mock.patch.object(
            cl.ChessLink, "write_configuration"
        ):
            link._search_board()
        self.assertIs(link.trans, ble)
        self.assertEqual(link.mill_config["address"], "AA:BB:CC:DD:EE:FF")


if __name__ == '__main__':
    unittest.main()
