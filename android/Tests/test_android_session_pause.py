"""Test the Android pause adapter against the original PicoChess state/clock."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

import chess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from android_session_pause import SessionPause, PauseError
from dgt.util import TimeMode
from picostate import PicochessState
from timecontrol import TimeControl
from utilities import DisplayMsg


class AppPauseTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = PicochessState(asyncio.get_running_loop(), Mock(), Mock())
        self.state.time_control = TimeControl(mode=TimeMode.BLITZ, blitz=5)
        self.state.game_started = True
        self.core = Mock()
        self.core.state = self.state
        self.core.engine.is_thinking.return_value = False
        self.core.engine.is_waiting.return_value = True
        self.core.emulation_mode.return_value = False
        self.core.online_mode.return_value = False
        self.core.pgn_mode.return_value = False
        self.core.eng_plays.return_value = True
        self.core.stop_search = AsyncMock(return_value=True)
        self.core.think = AsyncMock()
        self.core._start_or_stop_analysis_as_needed = AsyncMock()
        self.core.non_main_tasks = set()
        self.state.picotutor = Mock()
        self.state.picotutor._should_run_tutor.return_value = True
        self.state.picotutor.stop = AsyncMock()
        self.state.picotutor.start = AsyncMock()
        self.show = patch.object(DisplayMsg,"show",AsyncMock())
        self.show.start()
        self.addCleanup(self.show.stop)
        self.pause = SessionPause(self.core)

    async def asyncTearDown(self):
        self.state.time_control.stop_internal(log=False)
        await asyncio.gather(*self.core.non_main_tasks, return_exceptions=True)

    async def test_real_clock_and_game_preserved(self):
        self.state.game.push_uci("e2e4")
        self.state.game.push_uci("e7e5")
        await self.state.start_clock(settle=False)
        await asyncio.sleep(.04)
        fen = self.state.get_fen()
        moves = tuple(self.state.game.move_stack)
        cp = await self.pause.pause()
        self.assertTrue(cp.clock_running)
        self.assertFalse(cp.restart_search)
        self.assertFalse(self.state.time_control.internal_running())
        stopped = dict(self.state.time_control.internal_time)
        await asyncio.sleep(.07)
        self.assertEqual(stopped,self.state.time_control.internal_time)
        self.assertIs(cp, await self.pause.pause())
        self.assertTrue(await self.pause.resume())
        self.assertEqual(fen,self.state.get_fen())
        self.assertEqual(moves,tuple(self.state.game.move_stack))
        self.assertIs(cp.clock,self.state.time_control)
        self.assertTrue(self.state.time_control.internal_running())
        self.assertFalse(await self.pause.resume())
        self.state.picotutor.stop.assert_awaited_once()
        self.state.picotutor.start.assert_awaited_once()
        self.core.think.assert_not_awaited()

    async def test_engine_search_invalidated_then_restarted_once(self):
        self.state.game.push_uci("e2e4")
        self.core.engine.is_thinking.return_value = True
        before = self.state.engine_search_revision
        cp = await self.pause.pause()
        self.assertTrue(cp.restart_search)
        self.assertEqual(before+1,self.state.engine_search_revision)
        self.core.stop_search.assert_awaited_once()
        self.assertTrue(await self.pause.resume())
        await asyncio.sleep(0)
        self.core.think.assert_awaited_once_with(None)
        self.assertEqual(["e2e4"],[m.uci() for m in self.state.game.move_stack])

    async def test_pending_engine_move_not_recomputed(self):
        self.state.game.push_uci("e2e4")
        self.state.done_computer_fen = "pending"
        cp = await self.pause.pause()
        self.assertFalse(cp.restart_search)
        await self.pause.resume()
        self.core.think.assert_not_awaited()
        self.assertEqual("pending",self.state.done_computer_fen)
        self.assertFalse(self.state.time_control.internal_running())

    async def test_originally_paused_clock_not_started(self):
        await self.pause.pause()
        await self.pause.resume()
        self.assertFalse(self.state.time_control.internal_running())

    async def test_reject_stale_position(self):
        await self.pause.pause()
        self.state.game.push_uci("e2e4")
        with self.assertRaises(PauseError):
            await self.pause.resume()
        self.core.think.assert_not_awaited()
        self.assertTrue(self.pause.paused)

    async def test_stop_failure_does_not_resume(self):
        self.core.stop_search.return_value = False
        with self.assertRaises(PauseError):
            await self.pause.pause()
        with self.assertRaises(PauseError):
            await self.pause.resume()
        self.core.think.assert_not_awaited()

    async def test_retry_failed_stop_retains_checkpoint_and_search_revision(self):
        self.core.stop_search.return_value=False
        with self.assertRaises(PauseError):
            await self.pause.pause()
        checkpoint=self.pause.checkpoint
        revision=self.state.engine_search_revision
        self.core.stop_search.return_value=True
        self.assertIs(await self.pause.pause(),checkpoint)
        self.assertEqual(self.state.engine_search_revision,revision)
        self.assertTrue(await self.pause.resume())

    async def test_mame_not_sent_unsafe_uci_stop(self):
        self.core.emulation_mode.return_value = True
        with self.assertRaises(PauseError):
            await self.pause.pause()
        self.core.stop_search.assert_not_awaited()
        self.assertFalse(self.pause.paused)

    async def test_native_mame_pause_keeps_search_revision_and_pending_result(self):
        self.core.emulation_mode.return_value = True
        self.core.engine.is_thinking.return_value = True
        self.core.engine.is_waiting.return_value = False
        self.state.game.push_uci("e2e4")
        before=self.state.engine_search_revision
        cp=await self.pause.pause(allow_retro=True)
        self.assertTrue(cp.retro)
        self.assertFalse(cp.restart_search)
        self.core.stop_search.assert_not_awaited()
        self.assertEqual(before,self.state.engine_search_revision)
        await self.pause.resume()
        self.core.think.assert_not_awaited()
        self.assertEqual(before,self.state.engine_search_revision)

    async def test_real_uci_process_survives_search_pause(self):
        from uci.engine import UciEngine, UciShell
        from move_policy import engine_move_event_matches_state
        exe = Path.home()/"PicoChess Mac Test/engines/mac_x86_64/a-stockf"
        if not exe.is_file():
            self.skipTest("Native Stockfish fixture not present")
        engine = UciEngine(str(exe), UciShell(), "", asyncio.get_running_loop())
        await engine.open_engine()
        try:
            self.assertTrue(engine.loaded_ok())
            self.assertTrue(await engine.startup({"Threads":"1","Hash":"16"}))
            engine.set_mode(ponder=False)
            self.core.engine = engine
            self.state.picotutor = None
            self.state.game.push_uci("e2e4")
            initial = self.state.get_fen()
            prevrev = self.state.engine_search_revision
            original_transport = engine.transport
            pid = original_transport.get_pid()
            first = asyncio.Queue()
            self.assertTrue(await engine.go({"movetime":"10000"},self.state.game,first,None))
            for _ in range(100):
                if engine.is_thinking():
                    break
                await asyncio.sleep(.01)
            self.assertTrue(engine.is_thinking())

            async def stop():
                return await engine.stop() and await engine.wait_until_idle(5)
            self.core.stop_search = stop
            results = asyncio.Queue()
            async def think(_):
                self.state.engine_search_revision += 1
                self.assertTrue(await engine.go({"depth":"8"},self.state.game,results,None))
            self.core.think = think

            cp = await self.pause.pause()
            self.assertTrue(cp.restart_search)
            self.assertTrue(engine.is_waiting())
            self.assertEqual(pid,engine.transport.get_pid())
            self.assertFalse(engine_move_event_matches_state(initial,initial,prevrev,
                             self.state.engine_search_revision,None))
            self.assertEqual(initial,self.state.get_fen())
            await asyncio.sleep(.08)
            self.assertTrue(engine.is_waiting())
            await self.pause.resume()
            result = await asyncio.wait_for(results.get(),8)
            self.assertIn(result.move,self.state.game.legal_moves)
            self.assertEqual(initial,self.state.get_fen())
            self.assertEqual(pid,engine.transport.get_pid())
        finally:
            await engine.quit()

if __name__ == "__main__":
    unittest.main()
