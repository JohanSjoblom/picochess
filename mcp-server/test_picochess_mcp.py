import unittest
from unittest.mock import AsyncMock, Mock, patch

import picochess_mcp as mcp


class TestCommandCompletion(unittest.IsolatedAsyncioTestCase):
    async def test_full_strength_waits_for_reselection_without_catalog_elo(self):
        engine = {"name": "Stockfish 16", "file": "a-stockf", "elo": "3541"}
        info = {"engine_name": engine["name"], "engine_elo": 3190, "engine_ready_revision": 1}
        ready = dict(info, engine_ready_revision=2)
        with patch.multiple(
            mcp,
            _engine_catalog=AsyncMock(return_value=[engine]),
            _current_settings=AsyncMock(return_value={"engine_file": engine["file"]}),
            _system_info=AsyncMock(side_effect=[info, info, ready, ready]),
            _post_channel_action=AsyncMock(),
            ENGINE_SETTLE_SECONDS=0,
            POLL_INTERVAL_SECONDS=0,
        ):
            result = await mcp.set_engine(engine["name"])
            self.assertEqual(4, mcp._system_info.await_count)
            self.assertEqual(3190, result["engine_elo"])

    async def test_load_uses_server_slot_and_checks_returned_game(self):
        message = {"play": "reload", "history_scope": {"gameid": "loaded"}}
        with patch.multiple(
            mcp,
            _read_slot=Mock(side_effect=AssertionError("local slots are unrelated")),
            _request_json=Mock(return_value={"gameid": "loaded"}),
            _last_move_message=AsyncMock(return_value=message),
            _system_info=AsyncMock(return_value={}),
            _current_settings=AsyncMock(return_value={}),
        ):
            result = await mcp.load_game("1")
            self.assertIn("loaded slot 1", result["status"])
            self.assertEqual({"action": "load_game", "slot": "1", "wait": "1"}, mcp._request_json.call_args.args[1])
            message.update(history_scope={"gameid": "other"}, game_result=True)
            with self.assertRaisesRegex(mcp.ToolError, "no longer matches"):
                await mcp.load_game("1")

    async def test_missing_acknowledgement_or_failed_load_cannot_report_success(self):
        for response, error in (({}, "did not confirm"), ({"error": "empty slot"}, "empty slot")):
            with patch.object(mcp, "_request_json", return_value=response):
                with self.assertRaisesRegex(mcp.ToolError, error):
                    await mcp.load_game("last game")
