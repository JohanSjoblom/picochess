#!/usr/bin/env python3

import importlib
import unittest
from unittest import mock

import eboard.chesslink.chess_link as cl
import eboard.chesslink.chess_link_usb as chess_link_usb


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


if __name__ == '__main__':
    unittest.main()
