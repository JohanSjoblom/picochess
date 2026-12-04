import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import chess

from dgt.util import EBoard, Mode, ModeLoop, PlayMode, TimeMode
from mainloop import MainLoop, configured_interaction_mode
from move_policy import should_auto_takeback_mame_blunder
from relay.engine_match import EngineMatchClient
from relay.relay import RelayError
from tests.test_relay import FakeEndpoint, START_FEN, position_event


class TestEngineMatchClient(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.moves = []
        self.stops = []
        self.remote_info = []

    async def on_move(self, move, fen):
        self.moves.append((move, fen))

    async def on_stop(self, reason):
        self.stops.append(reason)

    async def on_remote_info(self, info):
        self.remote_info.append(info)

    def client(self, endpoint):
        return EngineMatchClient(
            "http://unused",
            self.on_move,
            self.on_stop,
            endpoint=endpoint,
            on_remote_info=self.on_remote_info,
        )

    async def test_arm_requires_identical_standard_position(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)

        armed_fen = await client.arm(START_FEN)

        self.assertEqual(START_FEN, armed_fen)
        self.assertTrue(client.armed)

    async def test_arm_assumes_start_position_for_silent_connected_peer(self):
        endpoint = FakeEndpoint("remote")
        endpoint.messages = asyncio.Queue()
        endpoint.messages.put_nowait({"event": "SystemInfo", "msg": {}})
        client = EngineMatchClient(
            "http://unused",
            self.on_move,
            self.on_stop,
            timeout=0.01,
            endpoint=endpoint,
        )

        with self.assertLogs("relay.engine_match", level="INFO") as captured:
            armed_fen = await client.arm(START_FEN)

        self.assertEqual(START_FEN, armed_fen)
        self.assertEqual(START_FEN, endpoint.board.fen(en_passant="fen"))
        self.assertTrue(client.armed)
        self.assertIn("assuming standard starting position", captured.output[0])

    async def test_remote_engine_metadata_is_captured_without_protocol_changes(self):
        endpoint = FakeEndpoint("remote")
        endpoint.messages = asyncio.Queue()
        endpoint.messages.put_nowait(
            {
                "event": "SystemInfo",
                "msg": {"engine_name": "Lc0 v0.32.0", "engine_elo": 2500},
            }
        )
        endpoint.messages.put_nowait(position_event())
        client = self.client(endpoint)

        await client.arm(START_FEN)

        expected = {
            "engine_name": "Lc0 v0.32.0",
            "engine_elo": 2500,
        }
        self.assertEqual(expected, client.remote_info)
        self.assertEqual([expected], self.remote_info)

    async def test_remote_engine_metadata_can_arrive_after_arming(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)
        await client.arm(START_FEN)

        result = await client._process_message(
            {
                "event": "SystemInfo",
                "msg": {"engine_name": "Lc0", "engine_elo": 2500},
            }
        )

        self.assertIsNone(result)
        self.assertEqual("Lc0", client.remote_info["engine_name"])
        self.assertEqual("Lc0", self.remote_info[-1]["engine_name"])

    async def test_silent_peer_is_not_assumed_for_nonstarting_position(self):
        endpoint = FakeEndpoint("remote")
        endpoint.messages = asyncio.Queue()
        client = EngineMatchClient(
            "http://unused",
            self.on_move,
            self.on_stop,
            timeout=0.01,
            endpoint=endpoint,
        )
        moved = chess.Board()
        moved.push_uci("e2e4")

        with self.assertRaisesRegex(RelayError, "timed out waiting for an initial position"):
            await client.arm(moved.fen(en_passant="fen"))

    async def test_local_move_waits_for_remote_acknowledgement(self):
        endpoint = FakeEndpoint("remote", acknowledge=False)
        client = self.client(endpoint)
        await client.arm(START_FEN)
        after = chess.Board()
        move = chess.Move.from_uci("e2e4")
        after.push(move)
        resulting_fen = after.fen(en_passant="fen")

        with self.assertLogs("relay.engine_match", level="DEBUG") as captured:
            await client.send_local_move(move, resulting_fen)
            self.assertEqual((move, resulting_fen), client.pending_local_move)
            await client._process_message(
                position_event(event="Fen", play="user", fen=resulting_fen, move="e2e4")
            )

        self.assertIsNone(client.pending_local_move)
        self.assertEqual(resulting_fen, endpoint.board.fen(en_passant="fen"))
        self.assertTrue(all(record.levelno < 20 for record in captured.records))

    async def test_remote_move_is_announced_then_waits_for_physical_confirmation(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)
        await client.arm(START_FEN)
        after = chess.Board()
        move = chess.Move.from_uci("e2e4")
        after.push(move)
        resulting_fen = after.fen(en_passant="fen")

        with self.assertLogs("relay.engine_match", level="DEBUG") as captured:
            await client._process_message(
                position_event(event="Fen", play="computer", fen=resulting_fen, move="e2e4")
            )
            self.assertEqual((move, resulting_fen), client.pending_remote_move)
            client.confirm_remote_move(move, resulting_fen)

        self.assertEqual([(move, resulting_fen)], self.moves)
        self.assertIsNone(client.pending_remote_move)
        self.assertTrue(all(record.levelno < 20 for record in captured.records))
        self.assertIn("waiting for eboard", captured.output[0])
        self.assertIn("confirmed peer move e2e4", captured.output[1])

    async def test_second_remote_move_is_rejected_before_eboard_confirmation(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)
        await client.arm(START_FEN)
        after = chess.Board()
        after.push_uci("e2e4")
        first_fen = after.fen(en_passant="fen")
        await client._process_message(
            position_event(event="Fen", play="computer", fen=first_fen, move="e2e4")
        )

        with self.assertRaisesRegex(RelayError, "previous move is still on the eboard"):
            await client._process_message(
                position_event(event="Fen", play="computer", fen=first_fen, move="e7e5")
            )

    async def test_new_game_request_waits_for_peer_confirmation(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)
        await client.arm(START_FEN)
        run_task = asyncio.create_task(client.run())

        confirmed_fen = await client.request_new_game()

        self.assertEqual(START_FEN, confirmed_fen)
        self.assertEqual(1, endpoint.new_games)
        self.assertTrue(client.armed)
        self.assertEqual([], self.stops)
        await client.close()
        run_task.cancel()
        await asyncio.gather(run_task, return_exceptions=True)

    async def test_game_end_completes_pending_local_mating_move(self):
        before_mate = chess.Board()
        for move in ("f2f3", "e7e5", "g2g4"):
            before_mate.push_uci(move)
        endpoint = FakeEndpoint("remote", before_mate.fen(en_passant="fen"), acknowledge=False)
        client = self.client(endpoint)
        await client.arm(before_mate.fen(en_passant="fen"))
        mate = chess.Move.from_uci("d8h4")
        after_mate = before_mate.copy()
        after_mate.push(mate)

        await client.send_local_move(mate, after_mate.fen(en_passant="fen"))
        result = await client._process_message({"event": "GameEnd", "result": "0-1"})

        self.assertIsNone(result)
        self.assertIsNone(client.pending_local_move)
        self.assertTrue(endpoint.board.is_checkmate())

    async def test_run_reports_connection_loss(self):
        endpoint = FakeEndpoint("remote")
        client = self.client(endpoint)
        await client.arm(START_FEN)
        endpoint.messages.put_nowait(None)

        await client.run()

        self.assertEqual(["remote connection closed"], self.stops)
        self.assertTrue(endpoint.closed)


class TestEngineMatchModeSelection(unittest.TestCase):
    def test_remote_without_peer_url_keeps_legacy_mode(self):
        self.assertEqual(Mode.REMOTE, configured_interaction_mode(Mode.REMOTE, ""))

    def test_remote_with_peer_url_selects_internal_engine_match(self):
        self.assertEqual(
            Mode.ENGINE_MATCH,
            configured_interaction_mode(Mode.REMOTE, " http://pico-remote:8080 "),
        )

    def test_engine_match_is_not_in_user_mode_cycle(self):
        self.assertNotIn(Mode.ENGINE_MATCH, Mode.menu_items())
        self.assertEqual(Mode.PONDER, ModeLoop.next(Mode.REMOTE))
        self.assertEqual(Mode.REMOTE, ModeLoop.prev(Mode.PONDER))

    def test_mode_cycle_steps_from_engine_match_as_remote(self):
        self.assertEqual(Mode.PONDER, ModeLoop.next(Mode.ENGINE_MATCH))
        self.assertEqual(Mode.OBSERVE, ModeLoop.prev(Mode.ENGINE_MATCH))

    def test_engine_match_does_not_auto_takeback_mame_blunder(self):
        self.assertFalse(
            should_auto_takeback_mame_blunder(
                Mode.ENGINE_MATCH,
                emulation_mode=True,
                evaluation="??",
                repeated_move=False,
            )
        )

    def test_normal_mode_keeps_mame_blunder_auto_takeback(self):
        self.assertTrue(
            should_auto_takeback_mame_blunder(
                Mode.NORMAL,
                emulation_mode=True,
                evaluation="??",
                repeated_move=False,
            )
        )


class TestEngineMatchArming(unittest.IsolatedAsyncioTestCase):
    async def test_clean_start_can_arm_when_game_started_flag_is_stale(self):
        controller = MainLoop.__new__(MainLoop)
        controller.engine_match_client = None
        controller.engine_match_task = None
        controller.engine_match_remote_move_pending = False
        controller.non_main_tasks = set()
        controller.args = SimpleNamespace(remote_picochess_url="http://pico-remote:8080")
        controller.board_type = EBoard.DGT
        controller.state = SimpleNamespace(
            variant="chess",
            game=chess.Board(),
            game_started=True,
            play_mode=PlayMode.USER_WHITE,
            time_control=SimpleNamespace(mode=TimeMode.FIXED),
        )
        controller._engine_match_remote_info = AsyncMock()
        controller._track_engine_match_task = Mock()

        client = Mock(armed=False)
        client.arm = AsyncMock()
        client.run = AsyncMock()

        with (
            patch("mainloop.DisplayMsg.show", new=AsyncMock()),
            patch("mainloop.EngineMatchClient", return_value=client),
        ):
            armed = await controller._arm_engine_match()
            await asyncio.sleep(0)

        self.assertTrue(armed)
        client.arm.assert_awaited_once_with(chess.STARTING_FEN)


if __name__ == "__main__":
    unittest.main()
