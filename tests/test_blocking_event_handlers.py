"""Blocking network, subprocess and file work in event handlers runs off the shared asyncio loop."""

import os
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import mainloop
from dgt.api import Event


class TestBlockingWorkOffLoop(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.controller = object.__new__(mainloop.MainLoop)
        self.controller.state = SimpleNamespace(position_checkpoint_restore_pending=False, set_location="auto")
        self.controller.args = SimpleNamespace(
            email="a@b.c",
            mailgun_key=None,
            smtp_server="smtp.example",
            smtp_user=None,
            smtp_pass=None,
            smtp_encryption=False,
            smtp_starttls=False,
            smtp_port=25,
            smtp_from="pico@example",
            log_file="picochess.log",
        )
        show = patch.object(mainloop.DisplayMsg, "show", new_callable=AsyncMock)
        show.start()
        self.addCleanup(show.stop)
        self.threads = []

    def record(self, result=None):
        def blocking(*_args, **_kwargs):
            self.threads.append(threading.get_ident())
            return result

        return blocking

    def assert_ran_off_loop(self):
        self.assertEqual(1, len(self.threads))
        self.assertNotEqual(threading.get_ident(), self.threads[0])

    async def test_email_log(self):
        with patch.object(mainloop.Emailer, "send", side_effect=self.record()):
            await self.controller.process_main_events(Event.EMAIL_LOG())
        self.assert_ran_off_loop()

    async def test_update_pico_tag(self):
        with patch.object(mainloop, "checkout_tag", side_effect=self.record()):
            await self.controller.process_main_events(Event.UPDATE_PICO(tag="v4.0"))
        self.assert_ran_off_loop()

    async def test_update_engines(self):
        for dev in ("web", "menu"):
            for scheduled in (False, True):
                self.threads.clear()
                with patch.object(mainloop, "update_pico_engines", side_effect=self.record(scheduled)), \
                        patch.object(mainloop.Observable, "fire", new_callable=AsyncMock) as fire:
                    await self.controller.process_main_events(Event.UPDATE_ENGINES(dev=dev))
                self.assert_ran_off_loop()
                if scheduled:
                    fire.assert_awaited_once()
                    event = fire.await_args.args[0]
                    self.assertIsInstance(event, Event.REBOOT)
                    self.assertEqual(dev, event.dev)
                else:
                    fire.assert_not_awaited()

    async def run_exit_event(self, event, blocking_name):
        order = []
        controller = self.controller
        controller.args.dgtpi = True
        controller.args.web_server_port = 0
        controller.state.time_control = SimpleNamespace(get_parameters=lambda: {})
        controller.state.play_mode = controller.state.interaction_mode = None
        controller.state.game = SimpleNamespace(copy=lambda: None)
        controller.get_rid_of_engine_move = AsyncMock()
        controller.pre_exit_or_reboot_cleanups = AsyncMock()
        controller.game_end_event = lambda: None
        controller.final_exit_or_reboot_cleanups = AsyncMock(side_effect=lambda: order.append("final cleanup"))

        def blocking(*_args, **_kwargs):
            self.threads.append(threading.get_ident())
            order.append(blocking_name)

        with patch.object(mainloop, blocking_name, autospec=True, side_effect=blocking) as called, patch.object(
            mainloop, "stop_legacy_kiosk"
        ), patch.object(mainloop.asyncio, "sleep", new_callable=AsyncMock):
            await controller.process_main_events(event)
        self.assert_ran_off_loop()
        self.assertEqual([blocking_name, "final cleanup"], order)
        called.assert_called_once_with(True, dev="web")

    async def test_shutdown(self):
        await self.run_exit_event(Event.SHUTDOWN(dev="web"), "shutdown")

    async def test_exit(self):
        await self.run_exit_event(Event.EXIT(dev="web"), "exit_pico")

    async def test_ip_info(self):
        with patch.object(mainloop, "get_location", side_effect=self.record(("?", None, None))):
            await self.controller.display_ip_info()
        self.assert_ran_off_loop()

    async def test_pgn_engine_file(self):
        self.controller.state.pgn_engine_games = []
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "games.pgn")
            with open(path, "w", encoding="utf-8") as f:
                f.write('[Result "1-0"]\n\n1. e4 e5 2. Qh5 1-0\n\n[Result "*"]\n\n1. d4 *\n')
            read = mainloop._read_pgn_engine_games

            def read_recorded(pgn_file):
                self.threads.append(threading.get_ident())
                return read(pgn_file)

            with patch.object(mainloop, "_read_pgn_engine_games", side_effect=read_recorded):
                await self.controller._load_pgn_engine_games(path)
        self.assert_ran_off_loop()
        self.assertEqual([3, 1], [g["total_halfmoves"] for g in self.controller.state.pgn_engine_games])
        self.assertEqual(-1, self.controller.state.pgn_engine_game_index)


if __name__ == "__main__":
    unittest.main()
