"""A board type change restarts the PicoChess service instead of rebooting (issue #573)."""

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import mainloop
from dgt.api import Event, Message


class TestRestartEvent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.controller = object.__new__(mainloop.MainLoop)
        self.controller.state = SimpleNamespace(
            position_checkpoint_restore_pending=False,
            time_control=Mock(),
            play_mode=None,
            game=Mock(),
            interaction_mode=None,
        )
        self.controller.args = SimpleNamespace(dgtpi=False, web_server_port=80)
        self.controller.uci_local_shell = Mock(get=Mock(return_value=None))
        self.controller.get_rid_of_engine_move = AsyncMock()
        self.controller.pre_exit_or_reboot_cleanups = AsyncMock()
        self.controller.final_exit_or_reboot_cleanups = AsyncMock()
        self.controller.game_end_event = Mock()
        for name, target, attribute, mock_class in (
            ("show", mainloop.DisplayMsg, "show", AsyncMock),
            ("sleep", mainloop.asyncio, "sleep", AsyncMock),
            ("restart", mainloop, "restart_picochess", Mock),
            ("reboot", mainloop, "reboot", Mock),
            ("kiosk", mainloop, "stop_legacy_kiosk", Mock),
        ):
            patcher = patch.object(target, attribute, new_callable=mock_class)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def shown(self, message_class):
        return [c.args[0] for c in self.show.await_args_list if isinstance(c.args[0], message_class)]

    async def test_restart_event_restarts_the_service(self):
        await self.controller.process_main_events(Event.RESTART(dev="web"))
        self.restart.assert_called_once_with(dev="web")
        self.kiosk.assert_called_once_with(web_port=80)
        self.reboot.assert_not_called()
        self.assertEqual([], self.shown(Message.SYSTEM_REBOOT))
        self.assertEqual(1, len(self.shown(Message.GAME_ENDS)))
        self.controller.pre_exit_or_reboot_cleanups.assert_awaited_once()
        self.controller.final_exit_or_reboot_cleanups.assert_awaited_once()

    async def test_restart_event_still_reboots_a_dgt_pi(self):
        self.controller.args.dgtpi = True
        await self.controller.process_main_events(Event.RESTART(dev="menu"))
        self.reboot.assert_called_once_with(True, dev="menu")
        self.restart.assert_not_called()
        self.assertEqual(1, len(self.shown(Message.SYSTEM_REBOOT)))

    async def test_reboot_event_still_reboots(self):
        await self.controller.process_main_events(Event.REBOOT(dev="menu"))
        self.reboot.assert_called_once_with(False, dev="menu")
        self.restart.assert_not_called()
        self.kiosk.assert_not_called()
        self.assertEqual(1, len(self.shown(Message.SYSTEM_REBOOT)))


if __name__ == "__main__":
    unittest.main()
