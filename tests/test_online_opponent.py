import asyncio
import json
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import chess

from tornado.testing import AsyncHTTPTestCase, gen_test
from tornado.web import Application
from tornado.websocket import websocket_connect

from dgt.api import Event, Message
from dgt.util import EBoard, Mode, PlayMode
from opponent.session import Session
from opponent.socket import OpponentSocket


def registration(session):
    return dict(id="test", token=session.tokens["test"], menu=[dict(id="fast", label="5+0")])


def snapshot(session, moves, revision=1):
    return dict(game_id="one", request=session.saved["request"], revision=revision,
                status="playing", result=None, user_color="white", white="Alice", black="Bob",
                initial_fen="startpos", moves=moves, time_control=dict(initial_ms=300000, increment_ms=0),
                clock=dict(white_ms=300000, black_ms=300000, running="black" if len(moves) % 2 else "white"))


class TestSession(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        session = self.session = Session(["test"], directory.name)
        session.register(Mock(), registration(session))
        session.active = True
        await session.action("select", dict(id="test", selection="fast"))
        await session.action("search", {})
        await session.receive("test", "game_state", snapshot(session, []))

    async def test_clock_navigation_and_cancellation(self):
        from opponent.menu import ClockMenu
        s = self.session
        end = dict(snapshot(s, [], 2), status="finished", result="*")
        end["clock"]["running"] = None
        await s.receive("test", "game_state", end)
        handler = Mock(session=s, text=AsyncMock(), control=s.action)
        menu = ClockMenu(handler)
        s.update_menu("test", dict(menu=[dict(id="rated", label="Rated", items=[
            dict(id="slow", label="15+10")])]))
        for _ in range(5):
            await menu.button(4)
        self.assertEqual(s.saved["selection"], "slow")
        self.assertFalse(s.busy)
        for key in (4, 3, 4):
            await menu.button(key)
        self.assertEqual(s.phase, "searching")
        for key in (4, 4):
            await menu.button(key)
        self.assertTrue(s.busy)
        await s.receive("test", "cancelled", dict(request=s.saved["request"]))
        self.assertEqual(s.phase, "ready")

    async def test_only_first_snapshot_establishes_turn(self):
        s = self.session
        end = dict(snapshot(s, ["e2e4"], 2), status="finished", result="*")
        end["clock"]["running"] = None
        await s.receive("test", "game_state", end)
        await s.action("search", {})
        self.assertIsNone(s.snapshot)
        with self.assertRaises(ValueError):
            await s.action("move", dict(uci="e7e5"))
        data = dict(snapshot(s, ["d2d4"]), user_color="black")
        await s.receive("test", "game_state", data)
        await s.action("move", dict(uci="d7d5"))
        self.assertEqual(s.pending.uci(), "d7d5")

    async def test_confirmation(self):
        s = self.session
        await s.action("move", dict(uci="e2e4"))
        with self.assertRaises(ValueError):
            await s.action("move", dict(uci="e2e3"))
        self.assertEqual(s.board.ply(), 0)
        data = snapshot(s, ["e2e4", "e7e5"], 2)
        self.assertEqual(await s.receive("test", "game_state", data), "position")
        self.assertIsNone(s.pending)
        self.assertEqual(s.board.ply(), 2)
        self.assertIsNone(await s.receive("test", "game_state", data))

    async def test_recovery(self):
        s = self.session
        await s.action("move", dict(uci="e2e4"))
        restored = Session(["test"], s.directory)
        self.assertTrue(restored.syncing)
        self.assertEqual(restored.tokens, s.tokens)
        await restored.receive("test", "game_state", snapshot(s, ["e2e4"], 2))
        self.assertTrue(restored.playing)
        self.assertEqual(restored.board.ply(), 1)
        self.assertIsNone(restored.pending)

    async def test_invalid(self):
        s = self.session
        for changes in [dict(game_id="two"), dict(request="expired")]:
            self.assertIsNone(await s.receive("test", "game_state", dict(snapshot(s, [], 2), **changes)))
        for changes in [dict(moves=["0000"]), dict(moves=["e7e6"])]:
            with self.assertRaises(ValueError):
                await s.receive("test", "game_state", dict(snapshot(s, [], 2), **changes))
        self.assertEqual(s.saved["revision"], 1)

    async def test_draw(self):
        s = self.session
        await s.action("draw_offer", {})
        with self.assertRaises(ValueError):
            await s.action("draw_accept", {})
        await s.receive("test", "game_state", dict(snapshot(s, [], 2), draw_offer="black"))
        await s.action("draw_decline", {})
        await s.action("draw_accept", {})
        end = dict(snapshot(s, [], 3), result="1/2-1/2", status="finished")
        end["clock"]["running"] = None
        await s.receive("test", "game_state", end)
        self.assertFalse(s.busy)


class TestSocket(AsyncHTTPTestCase):
    def get_app(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.session = Session(["test"], directory.name)
        self.session.handler = Mock(update=AsyncMock())
        return Application([(r"/api/v1/opponent", OpponentSocket, dict(session=self.session))])

    @gen_test
    async def test_registration(self):
        url = self.get_url("/api/v1/opponent").replace("http:", "ws:")
        for valid in (False, True, True):
            socket = await websocket_connect(url)
            data = registration(self.session)
            if not valid:
                data["token"] = "wrong"
            duplicate = bool(self.session.clients)
            await socket.write_message(dict(version=1, event="opponent.register", data=data))
            reply = await socket.read_message()
            if valid and not duplicate:
                self.assertEqual(json.loads(reply)["event"], "opponent.registered")
                accepted = socket
            else:
                self.assertIsNone(reply)
                socket.close()
        accepted.close()

    @gen_test
    async def test_simulator_both_colours_and_reconnect(self):
        from examples.event_api.opponent import Simulator

        session = self.session
        session.active = True
        session.tokens["simulator"] = "x" * 40
        peer = Simulator(session.tokens["simulator"], reject_first=True)
        url = self.get_url("/api/v1/opponent").replace("http:", "ws:")
        task = asyncio.create_task(peer.run(url))

        async def until(predicate):
            async with asyncio.timeout(4):
                while not predicate():
                    await asyncio.sleep(.01)

        try:
            await until(lambda: "simulator" in session.clients)
            for color in ("white", "black"):
                async with session.lock:
                    await session.action("select", dict(id="simulator", selection=color))
                    await session.action("search", {})
                await until(lambda: session.playing)
                self.assertEqual(session.board.ply(), int(color == "black"))
                if color == "white":
                    await session.action("move", dict(uci="e2e4"))
                    self.assertEqual(session.clock()["running"], "black")
                    await until(lambda: session.pending is None)
                    self.assertEqual(session.board.ply(), 0)
                    await session.action("move", dict(uci="e2e4"))
                    await until(lambda: session.board.ply() == 2)
                    peer.socket.close()
                    await until(lambda: session.syncing)
                    await until(lambda: session.playing)
                    self.assertEqual(session.board.ply(), 2)
                await session.action("resign", {})
                await until(lambda: session.phase == "finished")
            self.assertEqual(len(list(session.directory.glob("*.pgn"))), 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            peer.socket.close()


class TestLocalReturn(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from mainloop import MainLoop
        from opponent.core import ExternalOpponent
        from picostate import PicochessState

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        session = Session(["test"], directory.name)
        main = self.main = object.__new__(MainLoop)
        main.state = self.state = PicochessState(asyncio.get_running_loop(), Mock(), Mock())
        main.board_type = EBoard.DGT
        main.shared = {"event_api": Mock(), "external_changed": Mock()}
        main.args = Mock(remote_picochess_url="")
        main.stop_search_with_outcome = AsyncMock()
        main.think = AsyncMock()
        main.online_mode = Mock(return_value=False)
        main.emulation_mode = Mock(return_value=False)
        main.artwork_shown = Mock(return_value=False)
        main.picotutor_mode = Mock(return_value=True)
        main.pgn_mode = Mock(return_value=False)
        self.state.stop_clock = AsyncMock()
        self.state.picotutor = AsyncMock()
        self.state.picotutor.board = self.state.game.copy()
        main.external = self.handler = ExternalOpponent(session, main, AsyncMock())
        self.handler.display._reset_moves_and_score = Mock()
        self.handler.text = AsyncMock()

    async def test_cancelled_engine_turn_goes_to_user(self):
        for moves, old, new in [
            (["e2e4"], PlayMode.USER_WHITE, PlayMode.USER_BLACK),
            (["e2e4", "e7e5"], PlayMode.USER_BLACK, PlayMode.USER_WHITE),
        ]:
            with self.subTest(moves=moves):
                state = self.state
                state.game.reset()
                for move in moves:
                    state.game.push_uci(move)
                state.play_mode = old
                state.game_started = True
                before = state.game.copy()
                revision = state.engine_search_revision
                await self.handler.control("enter", {})
                self.assertGreater(state.engine_search_revision, revision)
                await self.handler.control("leave", {})
                self.assertEqual(state.interaction_mode, Mode.NORMAL)
                self.assertEqual(state.game.fen(), before.fen())
                self.assertEqual(state.game.move_stack, before.move_stack)
                self.assertTrue(state.is_user_turn())
                self.assertEqual(state.play_mode, new)
                state.picotutor.set_user_color.assert_awaited_with(before.turn, False)
                state.picotutor.set_analysis_enabled.assert_awaited_with(True)
                self.main.think.assert_not_awaited()

    async def test_next_move_after_interrupted_search(self):
        from board_position import compute_legal_fens

        self.main.user_move = AsyncMock(return_value=True)
        self.main.start_fen_timer = Mock()
        for board_type, moves, reply in [
            (EBoard.DGT, ["e2e4"], "e7e5"),
            (EBoard.NOEBOARD, ["e2e4", "e7e5"], "g1f3"),
        ]:
            with self.subTest(board_type=board_type):
                self.main.board_type = board_type
                self.handler.physical = board_type != EBoard.NOEBOARD
                state = self.state
                state.game.reset()
                for move in moves[:-1]:
                    state.game.push_uci(move)
                state.play_mode = PlayMode.USER_WHITE if state.game.turn else PlayMode.USER_BLACK
                previous = compute_legal_fens(state.game)
                state.game.push_uci(moves[-1])
                state.game_started = True
                self.main._publish_user_move_legal_fens(previous)
                state.picotutor.board = state.game.copy()
                await self.handler.control("enter", {})
                await self.handler.control("leave", {})
                board = state.game.copy()
                move = board.push_uci(reply)
                self.main.user_move.reset_mock()
                await self.main.process_main_events(Event.FEN(fen=board.board_fen()))
                self.main.user_move.assert_awaited_once_with(
                    move, sliding=False, legal_fens_before_move=compute_legal_fens(state.game)
                )
                self.assertEqual(state.last_legal_fens, [])
                self.main.start_fen_timer.assert_not_called()
                state.picotutor.set_position.assert_not_awaited()

    async def test_physical_return_waits_for_local_board_before_accepting_moves(self):
        from dgt.display import DgtDisplay
        from tests.test_dgt_display import DummyMenu, DummyTranslate
        from timecontrol import TimeControl
        from utilities import msgdisplay_devices

        menu = DummyMenu()
        menu.opponents = self.handler.session
        display = DgtDisplay(DummyTranslate(), menu, TimeControl(), asyncio.get_running_loop())
        self.addCleanup(msgdisplay_devices.remove, display)
        display.play_mode = PlayMode.USER_WHITE
        self.handler.menu.get_dgt_fen.side_effect = menu.get_dgt_fen
        self.handler.menu.set_dgt_fen.side_effect = menu.set_dgt_fen
        game = self.state.game
        game.push_uci("e2e4")
        previous = game.board_fen()
        game.push_uci("e7e5")
        self.state.picotutor.board = game.copy()
        online = game.copy()
        online.push_uci("g1f3")

        async def scan(fen):
            await display._process_fen(Message.DGT_FEN(fen=fen, raw=True))

        with patch("dgt.display.Observable.fire", new_callable=AsyncMock) as fire:
            await self.handler.control("enter", {})
            await scan(online.board_fen())
            await self.handler.control("leave", {})
            self.handler.text.assert_awaited_with("Set pieces")
            fire.reset_mock()
            for fen in (online.board_fen(), previous, chess.STARTING_BOARD_FEN, game.board_fen()):
                await scan(fen)
            fire.assert_not_awaited()
            self.handler.text.assert_awaited_with("Normal")
            self.assertEqual(menu.get_dgt_fen(), game.board_fen())
            await scan(online.board_fen())
            fire.assert_awaited_once()
            self.assertEqual(fire.await_args.args[0].fen, online.board_fen())

            await self.handler.control("enter", {})
            await scan(game.board_fen())
            await self.handler.control("leave", {})
            fire.reset_mock()
            await scan(online.board_fen())
            fire.assert_awaited_once()

    async def test_switch_sides_guards_setup_but_allows_external_during_search(self):
        from timecontrol import TimeControl

        self.state.time_control = TimeControl()
        self.main.engine = Mock()
        self.main.engine.is_waiting.return_value = True

        async def during_setup():
            with self.assertRaises(ValueError):
                await self.handler.control("enter", {})

        async def during_search(msg):
            self.assertEqual(self.state.play_mode, PlayMode.USER_BLACK)
            await self.handler.control("enter", {})

        self.main.get_rid_of_engine_move = during_setup
        self.main.think.side_effect = during_search
        await self.main.process_main_events(Event.SWITCH_SIDES())
        self.assertTrue(self.handler.session.active)
        self.assertEqual(self.handler.local_transitions, 0)
        await self.handler.control("leave", {})
        self.assertEqual(self.state.play_mode, PlayMode.USER_WHITE)

    async def test_takeback_blocks_external_until_tutor_has_popped(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def stop():
            started.set()
            await resume.wait()

        self.main.stop_search_and_clock = stop
        self.main.engine = Mock()
        self.main.engine.is_thinking.return_value = False
        state = self.state
        state.game.push_uci("e2e4")
        state.game_started = True
        state.picotutor.pop_last_move.side_effect = lambda game: state.picotutor.board.pop()
        for event in (Event.TAKE_BACK(take_back="TAKEBACK"), Event.FEN(fen=state.game.board_fen())):
            with self.subTest(event=type(event).__name__):
                started.clear()
                resume.clear()
                state.game.push_uci("e7e5")
                state.picotutor.board = state.game.copy()
                task = asyncio.create_task(self.main.process_main_events(event))
                try:
                    await asyncio.wait_for(started.wait(), 2)
                    with self.assertRaises(ValueError):
                        await self.handler.control("enter", {})
                    self.assertFalse(self.handler.session.active)
                finally:
                    resume.set()
                    await task
                self.assertEqual(state.game.ply(), 1)
                self.assertEqual(state.picotutor.board.move_stack, state.game.move_stack)
                await self.handler.control("enter", {})
                await self.handler.control("leave", {})
                state.picotutor.set_position.assert_not_awaited()

    async def test_return_repairs_tutor_history_before_enabling_analysis(self):
        from picotutor import PicoTutor

        state = self.state
        state.game.push_uci("e2e4")
        state.play_mode = PlayMode.USER_BLACK
        tutor = state.picotutor = PicoTutor(Mock(), i_player_color=state.game.turn)
        tutor.watcher_on = True
        tutor.board = state.game.copy(stack=False)

        async def check_at_start():
            self.assertEqual(tutor.board.fen(), state.game.fen())
            self.assertEqual(tutor.board.move_stack, state.game.move_stack)
            self.assertIsNot(tutor.board, state.game)

        tutor.start = AsyncMock(side_effect=check_at_start)
        await self.handler.control("enter", {})
        await self.handler.control("leave", {})
        tutor.start.assert_awaited_once()

    async def test_finished_pgn_keeps_tutor_disabled(self):
        self.state.game.push_uci("e2e4")
        self.state.loaded_pgn_finished = True
        await self.handler.control("enter", {})
        await self.handler.control("leave", {})
        self.state.picotutor.set_analysis_enabled.assert_awaited_with(False)
        self.state.picotutor.set_user_color.assert_not_awaited()

    async def test_local_switch_blocks_external_entry(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def stop():
            started.set()
            await resume.wait()

        self.main.get_rid_of_engine_move = AsyncMock()
        self.main.stop_search_and_clock = stop
        self.main.engine_mode = AsyncMock()
        self.main.set_wait_state = AsyncMock()
        event = Event.SET_INTERACTION_MODE(mode=Mode.KIBITZ, mode_text="Kibitz", show_ok=True)
        task = asyncio.create_task(self.main.process_main_events(event))
        try:
            await asyncio.wait_for(started.wait(), 2)
            with self.assertRaises(ValueError):
                await self.handler.control("enter", {})
            await self.main.process_main_events(
                Event.SET_INTERACTION_MODE(mode=Mode.EXTERNAL, mode_text="External", show_ok=True)
            )
        finally:
            resume.set()
            await task
        self.assertFalse(self.handler.session.active)
        self.assertEqual(self.state.interaction_mode, Mode.KIBITZ)
        self.state.dgtmenu.set_mode.assert_called_with(Mode.KIBITZ)
        self.main.shared["event_api"].suspend.assert_not_called()

    async def test_external_blocks_local_switch(self):
        await self.handler.control("enter", {})
        event = Event.SET_INTERACTION_MODE(mode=Mode.KIBITZ, mode_text="Kibitz", show_ok=True)
        await self.main.process_main_events(event)
        self.assertEqual(self.state.interaction_mode, Mode.EXTERNAL)
        self.assertTrue(self.handler.session.active)


class TestBoard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from opponent.core import ExternalOpponent
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        session = self.session = Session(["test"], directory.name)
        session.register(Mock(), registration(session))
        main = Mock(board_type=EBoard.DGT, pico_talker=None)
        main.state.interaction_mode = Mode.NORMAL
        main.state.variant = "chess"
        main.state.done_computer_fen = None
        main.state.position_checkpoint_restore_pending = False
        main.state.user_move_revision = 0
        main.state.stop_clock = AsyncMock()
        main.state.picotutor.set_analysis_enabled = AsyncMock()
        main.stop_search_with_outcome = AsyncMock()
        main.shared = {"event_api": Mock(), "external_changed": Mock()}
        self.handler = ExternalOpponent(session, main, AsyncMock())
        self.handler.display._reset_moves_and_score = Mock()
        self.handler.text = AsyncMock()
        await self.handler.control("enter", {})
        await self.handler.control("select", dict(id="test", selection="fast"))
        await self.handler.control("search", {})
        self.handler.menu.get_dgt_fen.return_value = session.board.board_fen()
        await session.receive("test", "game_state", snapshot(session, []))
        await self.handler.update("position")

    async def test_physical_confirmation_and_reset(self):
        s = self.session
        board = s.board.copy()
        board.push_uci("e2e4")
        await self.handler.scan(board.board_fen())
        self.assertEqual(s.pending.uci(), "e2e4")
        self.assertEqual(s.board.ply(), 0)
        board.push_uci("e7e5")
        await self.handler.update(await s.receive("test", "game_state", snapshot(s, ["e2e4", "e7e5"], 2)))
        self.handler.display._process_computer_move.assert_awaited_once()
        ticks = self.handler.display._set_clock.await_count
        await self.handler.scan(board.board_fen())
        self.assertFalse(s.correct)
        self.assertEqual(ticks, self.handler.display._set_clock.await_count)
        await self.handler.scan(board.root().board_fen())
        self.assertEqual(s.board.ply(), 2)
        with self.assertRaises(ValueError):
            await self.handler.control("leave", {})

    async def test_slide_and_rejection(self):
        s = self.session
        board = s.board.copy()
        board.push_uci("e2e3")
        self.handler.menu.get_dgt_fen.return_value = board.board_fen()
        await self.handler.scan(board.board_fen())
        board = s.board.copy()
        board.push_uci("e2e4")
        await self.handler.scan(board.board_fen())
        self.assertEqual(s.pending.uci(), "e2e3")
        await self.handler.update(await s.receive("test", "game_state", dict(snapshot(s, [], 2), rejected=True)))
        self.assertTrue(s.correct)
        self.assertIsNone(s.pending)
        await self.handler.scan(s.board.board_fen())
        self.assertFalse(s.correct)


class TestWebControls(AsyncHTTPTestCase):
    def get_app(self):
        from server import WebServer
        from event_api import EventFeed
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.session = Session(["test"], directory.name)
        self.session.handler = Mock(physical=False, control=AsyncMock())
        self.feed = EventFeed()
        return WebServer().make_app("", "", "", {"event_api": self.feed, "opponents": self.session})

    @gen_test
    async def test_external_restrictions(self):
        from tornado.httpclient import HTTPClientError
        observer = self.get_url("/api/v1/events").replace("http:", "ws:")
        socket = await websocket_connect(observer)
        await socket.read_message()
        self.session.active = True
        self.feed.suspend()
        self.assertIsNone(await socket.read_message())
        socket.close()
        with self.assertRaises(HTTPClientError):
            await self.http_client.fetch(self.get_url("/api/v1/events"))
        for path, body in [("/book", None), ("/channel", "action=new_game"),
                           ("/channel", "action=picotutor&tutor=coach")]:
            with self.assertRaises(HTTPClientError) as error:
                await self.http_client.fetch(self.get_url(path), method="POST" if body else "GET", body=body)
            self.assertIn(error.exception.code, (403, 409))
        page = await self.http_client.fetch(self.get_url("/"))
        self.assertIn(b"External opponent", page.body)
        self.assertNotIn(b"stockfish", page.body)
        response = await self.http_client.fetch(self.get_url("/opponent"))
        self.assertNotIn(self.session.tokens["test"].encode(), response.body)
        status = json.loads(response.body)
        self.assertTrue(status["active"])
        self.assertIsNone(status["turn"])
        self.assertIsNone(status["board"])
