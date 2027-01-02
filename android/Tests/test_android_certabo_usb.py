"""Device-free Certabo USB tests with Johan's real calibration and protocol."""
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from android_certabo_board import Frames, Transport, enabled, install


def frame(pieces):
    return b":" + b" ".join(str(n).encode() for p in pieces for n in (p,0,0,0,0)) + b" L\r\n"


class FixturePort:
    def __init__(self,identity="certabo-test-serial"):
        self.serial=identity
        self.input=queue.Queue()
        self.output=queue.Queue()
        self.closed=False

    def readBytes(self):
        if self.closed:
            raise OSError("Unplugged")
        try:
            return self.input.get(timeout=.015)
        except queue.Empty:
            return b""

    def writeBytes(self,data):
        if self.closed:
            raise OSError("Unplugged")
        self.output.put(bytes(data))

    def close(self):
        self.closed=True

    def identity(self):
        return self.serial


class FixtureBackend:
    def __init__(self):
        self.port=FixturePort()
        self.name="approved-usb"
        self.opens=[]

    def approved(self):
        return self.name

    def open(self,name):
        self.opens.append(name)
        return self.port


def wait_item(q,predicate,timeout=4):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        item=q.get(timeout=max(.01,until-time.monotonic()))
        if predicate(item):
            return item
    raise AssertionError("Expected Certabo event not received")


class CertaboUsbTest(unittest.TestCase):
    def test_fragmented_frames_and_invalid_data(self):
        occupancy=b":255 255 0 0 0 0 255 255 D\r\n"
        parser=Frames()
        self.assertEqual(parser.feed(b"unrelated serial:1 2\r\n"+occupancy[:12]),[])
        self.assertEqual(parser.feed(occupancy[12:]+occupancy),[occupancy,occupancy])
        self.assertEqual(parser.feed(b":"+b"7"*3000+b"\n"+occupancy),[occupancy])
        self.assertFalse(Frames.valid(b":256 1 1 1 1 1 1 1\r\n"))

    def test_non_certabo_adapters_never_get_a_write(self):
        hw=FixtureBackend()
        hw.port.input.put(b":1 2 3\r\n")
        transport=Transport(queue.Queue(),hw,handshake_timeout=.03)
        self.assertFalse(transport.open_mt("unapproved"))
        self.assertFalse(transport.open_mt(hw.name))
        self.assertTrue(hw.port.closed)
        self.assertTrue(hw.port.output.empty())
        self.assertEqual(hw.opens,["approved-usb"])

    def test_only_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)/"pico-core"
            bridge=Path(d)/"certabo-bridge"
            bridge.mkdir()
            state=bridge/"board.json"
            self.assertFalse(enabled(base))
            state.write_text('{"enabled":false,"device":"old-usb"}')
            self.assertFalse(enabled(base))
            state.write_text('{"enabled":true,"device":"usb"}')
            self.assertTrue(enabled(base))

    def test_real_upstream_calibration_move_and_led(self):
        from eboard.certabo import certabo_agent, protocol
        from eboard.certabo.board import CertaboBoard
        app=SimpleNamespace(CertaboBoard=CertaboBoard)
        hw=FixtureBackend()
        start=[i+1 if i<16 or i>=48 else 0 for i in range(64)]
        for _ in range(20):
            hw.port.input.put(frame(start))
        messages=queue.Queue()
        constructed=queue.Queue()
        with tempfile.TemporaryDirectory() as d, patch.object(protocol,"Transport",protocol.Transport), \
                patch.object(certabo_agent,"Protocol",certabo_agent.Protocol):
            cwd=os.getcwd()
            os.chdir(d)
            try:
                install(app,Path(d)/"pico-core",backend=hw)
                self.assertTrue(issubclass(app.CertaboBoard,CertaboBoard))
                threading.Thread(target=lambda: constructed.put(certabo_agent.CertaboAgent(messages)),
                                 daemon=True).start()
                agent=constructed.get(timeout=5)
                try:
                    self.assertTrue(agent.init_position)
                    self.assertEqual(wait_item(messages,lambda x:x.get("state")=="online")["cmd"],"agent_state")
                    self.assertEqual(wait_item(messages,lambda x:x.get("cmd")=="raw_board_position")["fen"].split()[0],
                                     "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")
                    next_pos=start.copy()
                    next_pos[36],next_pos[52]=next_pos[52],0
                    for _ in range(5):
                        hw.port.input.put(frame(next_pos))
                    self.assertEqual(wait_item(messages,lambda x:x.get("cmd")=="raw_board_position")["fen"].split()[0],
                                     "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR")
                    pos=[[0]*8 for _ in range(8)]
                    pos[1][4]=pos[3][4]=1
                    agent.set_led(pos)
                    self.assertEqual(wait_item(hw.port.output,lambda x:x==b"\x00\x00\x00\x00\x10\x00\x10\x00"),
                                     b"\x00\x00\x00\x00\x10\x00\x10\x00")
                    hw.name=None
                    self.assertEqual(wait_item(messages,lambda x:x.get("state")=="offline")["cmd"],"agent_state")
                    hw.port=FixturePort()  # same hardware; new Android USB device name
                    hw.name="newly-approved-usb"
                    black_reply=next_pos.copy()
                    black_reply[28],black_reply[12]=black_reply[12],0 # e7-e5
                    for _ in range(5):
                        hw.port.input.put(frame(black_reply))
                    self.assertEqual(wait_item(messages,lambda x:x.get("state")=="online")["cmd"],"agent_state")
                    self.assertEqual(wait_item(messages,lambda x:x.get("cmd")=="raw_board_position")["fen"].split()[0],
                                     "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR")
                    hw.name=None
                    wait_item(messages,lambda x:x.get("state")=="offline")
                    hw.port=FixturePort("different-certabo")
                    hw.name="other-approved-usb"
                    for _ in range(16):
                        hw.port.input.put(frame(start))
                    wait_item(messages,lambda x:x.get("state")=="online")
                    self.assertEqual(wait_item(messages,lambda x:x.get("cmd")=="raw_board_position")["fen"].split()[0],
                                     "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")
                    self.assertTrue(agent.brd.initial_position_received)
                finally:
                    agent.quit()
            finally:
                os.chdir(cwd)


if __name__=="__main__":
    unittest.main()
