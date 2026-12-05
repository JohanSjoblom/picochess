"""Blocking network, subprocess and file work in event handlers runs off the shared asyncio loop."""

import os
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import mainloop
import pgn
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
        with patch.object(mainloop, "update_pico_engines", side_effect=self.record()):
            await self.controller.process_main_events(Event.UPDATE_ENGINES())
        self.assert_ran_off_loop()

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


class TestMailTimeouts(unittest.TestCase):
    def test_smtp_and_mailgun_have_timeouts(self):
        emailer = pgn.Emailer(email="a@b.c", mailgun_key="a2V5")
        emailer.set_smtp(sserver="smtp.example", sfrom="pico@example")
        with tempfile.NamedTemporaryFile("w", suffix=".txt") as attachment, patch.object(
            pgn, "SMTP"
        ) as smtp, patch.object(pgn.requests, "post", return_value=Mock()) as post:
            emailer.send("subject", "body", attachment.name)
        self.assertEqual(pgn.MAIL_TIMEOUT, smtp.call_args.kwargs["timeout"])
        self.assertEqual(pgn.MAIL_TIMEOUT, post.call_args.kwargs["timeout"])


if __name__ == "__main__":
    unittest.main()
