import unittest
from unittest.mock import AsyncMock, patch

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

    async def test_remote_load_waits_for_fresh_reload_even_at_same_position(self):
        previous = {"play": "reload", "history_scope": {"gameid": "old"}}
        loaded = {"play": "reload", "history_scope": {"gameid": "new"}}
        with patch.multiple(
            mcp,
            _GAMES_DIR="/missing-picochess-games",
            _last_move_message=AsyncMock(side_effect=[previous, previous, dict(loaded, play="newgame"), loaded]),
            _post_channel_action=AsyncMock(),
            get_game=AsyncMock(return_value={"status": "playing"}),
            POLL_INTERVAL_SECONDS=0,
        ):
            await mcp.load_game("1")
            self.assertEqual(4, mcp._last_move_message.await_count)
