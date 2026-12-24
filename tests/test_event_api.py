"""Public observer protocol checks using the PicoChess web server."""

import asyncio
import json
from unittest.mock import Mock, patch

import chess
from tornado.testing import AsyncHTTPTestCase, gen_test
from tornado.websocket import websocket_connect

from dgt.api import Message
from event_api import EventFeed
from examples.event_api.commentator import describe_move
from server import EventHandler, WebDisplay, WebServer


class TestEventAPI(AsyncHTTPTestCase):
    def get_app(self):
        self.observers = []
        self.feed = EventFeed()
        self.board = chess.Board()
        self.feed.publish(Message.STARTUP_INFO(info={"game": self.board}), None)
        return WebServer().make_app("", "", "", {"event_api": self.feed})

    async def connect_observer(self):
        ws = await websocket_connect(self.get_url("/api/v1/events").replace("http:", "ws:"))
        self.observers.append(ws)
        return ws

    def tearDown(self):
        for ws in self.observers:
            ws.close()
        super().tearDown()

    @gen_test
    async def test_commentator_recognises_mate_from_confirmed_moves(self):
        ws = await self.connect_observer()
        await ws.read_message()
        comments = []
        for san in ("f3", "e5", "g4", "Qh4#"):
            move = self.board.push_san(san)
            self.feed.publish(Message.USER_MOVE_DONE(game=self.board.copy(), move=move), None)
            event = json.loads(await ws.read_message())
            comments.append(describe_move(event["data"]))
        self.assertEqual(comments[-1], "Checkmate!")
        self.assertNotIn("Checkmate!", comments[:-1])

    @gen_test
    async def test_move_and_reconnect(self):
        ws = await self.connect_observer()
        snapshot = json.loads(await ws.read_message())
        self.assertEqual(snapshot["event"], "state.snapshot")
        self.assertEqual(snapshot["data"]["fen"], chess.STARTING_FEN)
        move = self.board.push_san("e4")
        tutor = Mock()
        tutor.get_eval_moves.return_value = {(1, move, chess.BLACK): {"nag": 1, "CPL": 0}}
        self.feed.publish(Message.USER_MOVE_DONE(game=self.board.copy(), move=move), tutor)
        played = json.loads(await ws.read_message())
        self.assertEqual(played["event"], "game.move")
        self.assertEqual(played["data"]["san"], "e4")
        self.assertEqual(played["sequence"], snapshot["sequence"] + 1)
        verdict = json.loads(await ws.read_message())
        self.assertEqual(verdict["event"], "tutor.evaluation")
        self.assertEqual(verdict["data"]["centipawn_loss"], 0)
        self.assertEqual(verdict["position_id"], played["position_id"])
        self.assertFalse(EventHandler.clients.intersection(self.feed.clients))

        self.announce("e7e5")
        self.assertEqual(json.loads(await ws.read_message())["event"], "game.move_announced")
        second = await self.connect_observer()
        state = json.loads(await second.read_message())["data"]
        self.assertEqual(state["moves"], ["e2e4"])
        self.assertEqual(state["pending_move"], "e7e5")
        self.announce("c7c5")
        self.feed.publish(Message.COMPUTER_MOVE_DONE(), None)
        for client in (ws, second):
            self.assertEqual(json.loads(await client.read_message())["event"], "game.move_cancelled")
            self.assertEqual(json.loads(await client.read_message())["event"], "game.move_announced")
            self.assertEqual(json.loads(await client.read_message())["data"]["san"], "c5")
        self.feed.publish(Message.TAKE_BACK(game=self.board.copy()), None)
        restored = json.loads(await ws.read_message())
        self.assertEqual(restored["event"], "game.takeback")
        self.assertEqual(restored["data"]["fen"], self.board.fen())
        self.assertGreater(restored["position_id"], played["position_id"])

    def announce(self, uci):
        message = Message.COMPUTER_MOVE(game=self.board, move=chess.Move.from_uci(uci), is_user_move=False)
        self.feed.publish(message, None)

    @gen_test
    async def test_display_consumer_delivers_move(self):
        ws = await self.connect_observer()
        await ws.read_message()
        shared = {"event_api": self.feed, "headers": {}}
        with patch("utilities.msgdisplay_devices", []):
            display = WebDisplay(shared, asyncio.get_running_loop())
        before = self.board.fen()
        move = self.board.push_san("d4")
        message = Message.USER_MOVE_DONE(game=self.board.copy(), move=move, fen=before, turn=chess.WHITE)
        display.msg_queue.put_nowait(message)
        consumer = asyncio.create_task(display.message_consumer())
        try:
            event = json.loads(await ws.read_message())
            self.assertEqual(event["data"]["uci"], "d2d4")
        finally:
            consumer.cancel()
            await asyncio.gather(consumer, return_exceptions=True)

    @gen_test
    async def test_slow_observer_is_disconnected(self):
        ws = await self.connect_observer()
        await ws.read_message()
        # Publish in one loop turn so the writer cannot drain its queue.
        for _ in range(33):
            self.feed.publish(Message.WEB_ANALYSIS(analysis=None), None)
        self.assertFalse(self.feed.clients)
        self.assertIsNone(await ws.read_message())
        self.assertEqual(ws.close_code, 1013)

    @gen_test
    async def test_subscription_and_commands(self):
        ws = await self.connect_observer()
        await ws.read_message()
        await ws.write_message({"action": "subscribe", "topics": ["analysis.*"]})
        second = await self.connect_observer()
        await second.read_message()
        await ws.read_message()
        self.announce("e2e4")
        self.feed.publish(Message.WEB_ANALYSIS(analysis={
            "source": "tutor", "fen": self.feed.pending.fen(), "score": 12, "pv": ["e5"],
        }), None)
        analysis = json.loads(await ws.read_message())
        self.assertEqual(analysis["event"], "analysis.updated")
        self.assertEqual(analysis["data"]["lines"][0]["score_cp"], 12)
        self.assertEqual(json.loads(await second.read_message())["event"], "game.move_announced")
        await ws.write_message({"action": "move", "uci": "e2e4"})
        self.assertIsNone(await ws.read_message())
        self.assertEqual(ws.close_code, 1008)
