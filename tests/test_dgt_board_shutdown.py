import asyncio
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from serial import SerialTimeoutException

from dgt.api import Event, Message
from dgt.board import BOARD_WRITE_TIMEOUT, DgtBoard
from dgt.util import DgtClk, DgtCmd, DgtMsg


class TestDgtBoardShutdown(unittest.IsolatedAsyncioTestCase):
    async def test_stop_ends_reader_and_closes_serial_connection(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        serial = Mock()
        board.serial = serial
        board._read_serial = Mock(return_value=b"")

        board.run()
        await asyncio.sleep(0)
        await board.stop()

        self.assertTrue(board.stop_requested.is_set())
        self.assertTrue(board.incoming_board_task.done())
        self.assertIsNone(board.serial)
        serial.close.assert_called_once_with()

    async def test_run_clears_previous_stop_request(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.stop_requested.set()
        board._process_incoming_board_forever = Mock()

        board.run()
        await board.incoming_board_task

        self.assertFalse(board.stop_requested.is_set())
        board._process_incoming_board_forever.assert_called_once_with()

    async def test_status_check_does_not_probe_ports_before_board_is_started(self):
        # NOEBOARD mode creates the board but never runs it.
        board = DgtBoard(None, False, False, False, asyncio.get_running_loop())
        board.version_timer = Mock()
        board.version_timer.is_running.return_value = False

        self.assertFalse(board.is_connected())

        board.version_timer.start.assert_not_called()
        self.assertFalse(board.handshake_pending)

    async def test_status_check_keeps_reconnecting_a_started_board(self):
        board = DgtBoard(None, False, False, False, asyncio.get_running_loop())
        board.version_timer = Mock()
        board.version_timer.is_running.return_value = False
        board._process_incoming_board_forever = Mock()
        board.run()
        await board.incoming_board_task

        self.assertFalse(board.is_connected())

        board.version_timer.start.assert_called_once_with()
        self.assertTrue(board.handshake_pending)

    async def test_stop_tolerates_serial_connection_already_being_closed(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        serial = Mock()
        serial.close.side_effect = TypeError("descriptor already closed")
        board.serial = serial

        await board.stop()

        self.assertIsNone(board.serial)
        serial.close.assert_called_once_with()

    async def test_read_tolerates_descriptor_closed_by_shutdown(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.serial = Mock()
        board.serial.read.side_effect = TypeError("descriptor already closed")
        board.stop_requested.set()

        self.assertEqual(board._read_serial(), b"")

    async def test_read_tolerates_transient_type_error_during_reconnect(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.serial = Mock()
        board.serial.read.side_effect = TypeError("descriptor changed during reconnect")

        self.assertEqual(board._read_serial(), b"")

    async def test_stop_tolerates_reader_failing_during_serial_close(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)

        async def reader_failed():
            raise TypeError("descriptor already closed")

        board.incoming_board_task = asyncio.create_task(reader_failed())

        await board.stop()

        self.assertTrue(board.incoming_board_task.done())

    async def test_setup_does_not_open_connection_during_shutdown(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board._open_serial = Mock(return_value=True)
        board.stop_requested.set()

        self.assertFalse(board._setup_serial_port())
        board._open_serial.assert_not_called()

    @patch("dgt.board.DisplayMsg.show", new_callable=AsyncMock)
    @patch("dgt.board.Observable.fire", new_callable=AsyncMock)
    async def test_board_connection_events_fire_once_per_transition(self, observable_fire, display_show):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board.connected = True
        board.device = "/dev/rfcomm123"
        board.last_board_message = 100.0
        board._queue_display = Mock()
        board.write_command = Mock(return_value=True)
        board.ask_battery_status = Mock()
        board.startup_serial_clock = Mock()
        board.version_timer.start = Mock()
        board.version_timer.stop = Mock()
        board.watchdog_timer.start = Mock()

        board._on_disconnect()
        board._on_disconnect()
        await asyncio.sleep(0.01)
        self.assertEqual(1, observable_fire.await_count)
        self.assertIsInstance(observable_fire.await_args.args[0], Event.BOARD_CONNECTION_LOST)
        self.assertEqual(100.0, observable_fire.await_args.args[0].last_board_message)
        self.assertEqual(1, display_show.await_count)
        self.assertIsInstance(display_show.await_args.args[0], Message.DGT_NO_EBOARD_ERROR)

        board.serial = Mock()  # the reconnect opened a new serial port
        board._process_board_message(DgtMsg.DGT_MSG_VERSION, (3, 10), 2)
        await asyncio.sleep(0.01)
        self.assertEqual(2, observable_fire.await_count)
        self.assertIsInstance(observable_fire.await_args.args[0], Event.BOARD_CONNECTION_RESTORED)

    async def test_concurrent_setup_opens_serial_only_once(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        first_opening = threading.Event()
        finish_first = threading.Event()
        second_waiting = threading.Event()

        class ObservedLock:
            def __init__(self):
                self.lock = threading.Lock()
                self.entries = 0

            def __enter__(self):
                self.entries += 1
                if self.entries == 2:
                    second_waiting.set()
                self.lock.acquire()
                return self

            def __exit__(self, *_):
                self.lock.release()

        board.lock = ObservedLock()

        def open_serial(_device):
            first_opening.set()
            if not finish_first.wait(5):
                raise TimeoutError("first reconnect remained blocked")
            board.serial = Mock()
            return True

        board._open_serial = Mock(side_effect=open_serial)
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(board._setup_serial_port)
            self.assertTrue(await asyncio.to_thread(first_opening.wait, 5))
            second = executor.submit(board._setup_serial_port)
            try:
                self.assertTrue(await asyncio.to_thread(second_waiting.wait, 5))
            finally:
                finish_first.set()
            self.assertTrue(first.result(timeout=5))
            self.assertTrue(second.result(timeout=5))

        board._open_serial.assert_called_once_with("/dev/test")

    async def test_stop_closes_connection_reopened_by_reader(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        original_serial = Mock()
        reopened_serial = Mock()
        board.serial = original_serial

        async def reader_reopened_connection():
            board.serial = reopened_serial

        board.incoming_board_task = asyncio.create_task(reader_reopened_connection())

        await board.stop()

        original_serial.close.assert_called_once_with()
        reopened_serial.close.assert_called_once_with()
        self.assertIsNone(board.serial)

    async def test_handshake_retry_runs_blocking_work_off_event_loop(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board._retry_handshake_blocking = Mock()

        with patch("dgt.board.asyncio.to_thread") as to_thread:
            await board._retry_handshake()

        to_thread.assert_awaited_once_with(board._retry_handshake_blocking)

    async def test_watchdog_runs_blocking_work_off_event_loop(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board._watchdog_blocking = Mock()

        with patch("dgt.board.asyncio.to_thread") as to_thread:
            await board._watchdog()

        to_thread.assert_awaited_once_with(board._watchdog_blocking)

    async def test_field_timer_requests_board_off_event_loop(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.write_command = Mock()
        board.field_timer_running = True

        with patch("dgt.board.asyncio.to_thread") as to_thread:
            await board.expired_field_timer()

        self.assertFalse(board.field_timer_running)
        to_thread.assert_awaited_once_with(board.write_command, [DgtCmd.DGT_SEND_BRD])

    async def test_watchdog_does_not_write_during_shutdown(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.write_command = Mock()
        board.stop_requested.set()

        board._watchdog_blocking()

        board.write_command.assert_not_called()

    def _connected_board_for_watchdog(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board.connected = True
        board.serial = Mock()
        board.last_board_message = 100.0
        board.write_command = Mock(return_value=True)
        board.version_timer = Mock()
        board.version_timer.is_running.return_value = True
        return board

    async def test_watchdog_disconnects_after_missing_board_answers(self):
        board = self._connected_board_for_watchdog()
        serial = board.serial
        with patch("dgt.board.Observable.fire", new_callable=AsyncMock) as fire:
            with patch("dgt.board.time.monotonic", return_value=106.0):
                board._watchdog_blocking()
            self.assertTrue(board.connected)
            with patch("dgt.board.time.monotonic", return_value=112.0):
                board._watchdog_blocking()
            await asyncio.sleep(0.01)

        self.assertFalse(board.connected)
        self.assertIsNone(board.serial)
        serial.close.assert_called_once_with()
        self.assertEqual(1, fire.await_count)
        self.assertIsInstance(fire.await_args.args[0], Event.BOARD_CONNECTION_LOST)

    async def test_watchdog_waits_for_answer_after_delayed_tick(self):
        board = self._connected_board_for_watchdog()
        with patch("dgt.board.time.monotonic", return_value=200.0):
            board._watchdog_blocking()
        self.assertTrue(board.connected)
        self.assertEqual(200.0, board.keepalive_sent_at)
        board.last_board_message = 201.0
        with patch("dgt.board.time.monotonic", return_value=206.0):
            board._watchdog_blocking()
        self.assertTrue(board.connected)

    async def test_serial_clock_wait_does_not_block_event_loop(self):
        from dgt.api import Dgt
        from dgt.hw import DgtHw

        hw = DgtHw(Mock(), asyncio.get_running_loop())
        hw.display_time_on_clock = Mock(return_value=True)
        message = Dgt.DISPLAY_TIME(wait=False, force=False, devs={"ser"})
        with patch("dgt.iface.asyncio.to_thread", new_callable=AsyncMock, return_value=True) as to_thread:
            await hw._process_message(message)
        to_thread.assert_awaited_once_with(hw.display_time_on_clock, message)

    async def test_watchdog_keeps_recent_or_unfinished_connection(self):
        board = self._connected_board_for_watchdog()
        with patch("dgt.board.time.monotonic", return_value=104.0):
            board._watchdog_blocking()
        self.assertTrue(board.connected)

        board.handshake_pending = True
        with patch("dgt.board.time.monotonic", return_value=106.0):
            board._watchdog_blocking()
        self.assertTrue(board.connected)

        board.handshake_pending = False
        board.stop_requested.set()
        with patch("dgt.board.time.monotonic", return_value=106.0):
            board._watchdog_blocking()
        self.assertTrue(board.connected)

    async def test_valid_board_message_refreshes_silence_stamp(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board._read_serial = Mock(side_effect=[bytes([0, 5]), bytes([3]), bytes([10])])
        board._process_board_message = Mock()
        with patch("dgt.board.time.monotonic", return_value=250.0):
            board._read_board_message(bytes([DgtMsg.DGT_MSG_VERSION.value]))
        self.assertEqual(250.0, board.last_board_message)
        board._process_board_message.assert_called_once()

    async def test_ee_moves_read_refreshes_stamp_before_watchdog_resumes(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board.serial = Mock()
        board._read_serial = Mock(side_effect=[bytes([62, 3]), bytes(0x1F00)])
        board.watchdog_timer = Mock()
        with patch("dgt.board.time.monotonic", return_value=250.0):
            board._read_board_message(bytes([0x8F]))
        self.assertEqual(250.0, board.last_board_message)
        board.watchdog_timer.stop.assert_called_once_with()
        board.watchdog_timer.start.assert_called_once_with()

    async def test_reconnect_refreshes_battery_on_next_watchdog_tick(self):
        board = self._connected_board_for_watchdog()
        board.device = "/dev/rfcomm123"
        board.channel = "BT"
        board.last_battery_request = 99.0
        board._queue_display = Mock()
        board.startup_serial_clock = Mock()
        board.watchdog_timer = Mock()
        board.watchdog_timer.is_running.return_value = True
        with patch("dgt.board.time.monotonic", return_value=100.0):
            board._process_board_message(DgtMsg.DGT_MSG_VERSION, (3, 10), 2)
        self.assertEqual(0.0, board.last_battery_request)
        board.write_command.reset_mock()
        with patch("dgt.board.time.monotonic", return_value=101.0):
            board._watchdog_blocking()
        self.assertEqual(
            [call([DgtCmd.DGT_RETURN_SERIALNR]), call([DgtCmd.DGT_SEND_BATTERY_STATUS])],
            board.write_command.call_args_list,
        )

    async def test_blocked_serial_write_disconnects_promptly(self):
        board = self._connected_board_for_watchdog()
        del board.write_command
        serial = board.serial
        serial.write.side_effect = SerialTimeoutException("write timed out")
        with patch("dgt.board.Observable.fire", new_callable=AsyncMock) as fire:
            self.assertFalse(board.write_command([DgtCmd.DGT_SEND_BATTERY_STATUS]))
            await asyncio.sleep(0.01)
        self.assertFalse(board.connected)
        self.assertEqual(1, serial.write.call_count)
        serial.close.assert_called_once_with()
        self.assertEqual(1, fire.await_count)

    async def test_xl_text_sends_one_byte_per_display_position(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board.serial = Mock()

        self.assertTrue(board.set_text_xl("P.Ende", 0))

        sent = board.serial.write.call_args.args[0]
        self.assertEqual(13, len(sent))
        # display order is text[2], text[1], text[0], text[5], text[4], text[3]
        self.assertEqual(bytearray([0x7B, 0x00, 0x73, 0x7B, 0x5E, 0x54]), sent[4:10])

    async def test_serial_port_has_bounded_write(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        with patch("dgt.board.Serial") as serial_class:
            self.assertTrue(board._open_serial("/dev/test"))
        self.assertEqual(BOARD_WRITE_TIMEOUT, serial_class.call_args.kwargs["write_timeout"])

    async def test_watchdog_gives_up_after_three_clock_resends(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.serial = Mock()
        clock_command = [
            DgtCmd.DGT_CLOCK_MESSAGE,
            0x03,
            DgtClk.DGT_CMD_CLOCK_START_MESSAGE,
            DgtClk.DGT_CMD_CLOCK_VERSION,
            DgtClk.DGT_CMD_CLOCK_END_MESSAGE,
        ]

        with patch("dgt.board.time.time", return_value=100.0):
            board.write_command(clock_command)
        now = [100.0]
        with (
            patch("dgt.board.time.time", side_effect=lambda: now[0]),
            patch("dgt.board.logger.warning") as log_warning,
        ):
            for attempt in (1, 2, 3):
                now[0] += 3.0
                board._watchdog_blocking()
                self.assertEqual(attempt, board.clock_resend_attempts)
                self.assertEqual(now[0], board.clock_lock)
                self.assertEqual(clock_command, board.last_clock_command)
            log_warning.assert_not_called()
            now[0] += 3.0
            board._watchdog_blocking()

        self.assertEqual(0.0, board.clock_lock)
        self.assertEqual([], board.last_clock_command)
        self.assertEqual(0, board.clock_resend_attempts)
        log_warning.assert_called_once()

        writes_after_giveup = board.serial.write.call_count
        with patch("dgt.board.time.time", return_value=115.0):
            board._watchdog_blocking()
        self.assertEqual(writes_after_giveup + 1, board.serial.write.call_count)

    async def test_new_clock_command_gets_fresh_resend_budget(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.serial = Mock()
        board.clock_resend_attempts = 3
        clock_command = [
            DgtCmd.DGT_CLOCK_MESSAGE,
            0x03,
            DgtClk.DGT_CMD_CLOCK_START_MESSAGE,
            DgtClk.DGT_CMD_CLOCK_VERSION,
            DgtClk.DGT_CMD_CLOCK_END_MESSAGE,
        ]

        with patch("dgt.board.time.time", return_value=200.0):
            board.write_command(clock_command)

        self.assertEqual(0, board.clock_resend_attempts)
        self.assertEqual(200.0, board.clock_lock)
        self.assertEqual(clock_command, board.last_clock_command)

    async def test_clock_response_clears_resend_budget(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.clock_lock = 100.0
        board.clock_resend_attempts = 2
        board._queue_display = Mock()

        with patch("dgt.board.time.time", return_value=101.0):
            board._process_board_message(DgtMsg.DGT_MSG_BWTIME, (0, 0, 0, 0, 0, 0, 0), 7)

        self.assertEqual(0.0, board.clock_lock)
        self.assertEqual(0, board.clock_resend_attempts)

    async def test_watchdog_requests_bluetooth_battery_every_minute(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.connected = True
        board.channel = "BT"
        board.last_battery_request = 100.0
        board.write_command = Mock(return_value=True)

        with patch("dgt.board.time.monotonic", return_value=160.0):
            board._watchdog_blocking()

        self.assertEqual(
            [
                call([DgtCmd.DGT_RETURN_SERIALNR]),
                call([DgtCmd.DGT_SEND_BATTERY_STATUS]),
            ],
            board.write_command.call_args_list,
        )
        self.assertEqual(160.0, board.last_battery_request)

    async def test_watchdog_does_not_request_battery_for_usb_board(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.connected = True
        board.channel = "USB"
        board.last_battery_request = 100.0
        board.write_command = Mock(return_value=True)

        with patch("dgt.board.time.monotonic", return_value=400.0):
            board._watchdog_blocking()

        board.write_command.assert_called_once_with([DgtCmd.DGT_RETURN_SERIALNR])

    async def test_battery_request_is_marked_before_serial_write(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.connected = True
        board.channel = "BT"
        commands = []

        def write_command(command):
            commands.append(command)
            if command == [DgtCmd.DGT_SEND_BATTERY_STATUS]:
                board._watchdog_blocking()
            return True

        board.write_command = write_command
        with patch("dgt.board.time.monotonic", return_value=400.0):
            board.ask_battery_status()

        self.assertEqual(1, commands.count([DgtCmd.DGT_SEND_BATTERY_STATUS]))
        self.assertEqual(400.0, board.last_battery_request)

    async def test_write_tolerates_serial_closed_during_lock_acquisition(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.serial = Mock()

        class DisconnectingLock:
            def __enter__(self):
                board.serial = None

            def __exit__(self, exc_type, exc_value, traceback):
                return False

        board.lock = DisconnectingLock()

        self.assertFalse(board.write_command([DgtCmd.DGT_RETURN_SERIALNR]))

    async def test_incomplete_board_message_is_discarded_after_one_timeout(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board._read_serial = Mock(side_effect=[bytes([0, 5]), b""])
        board._process_board_message = Mock()

        message = board._read_board_message(bytes([DgtMsg.DGT_MSG_VERSION.value]))

        self.assertEqual(message, ())
        self.assertEqual(board._read_serial.call_count, 2)
        board._process_board_message.assert_not_called()

    async def test_overlapping_serial_startup_is_skipped(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.write_command = Mock()
        board.startup_lock.acquire()

        try:
            self.assertFalse(board._startup_serial_board())
        finally:
            board.startup_lock.release()

        board.write_command.assert_not_called()

    async def test_serial_startup_sends_one_complete_handshake(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("/dev/test", False, False, False, loop)
        board.write_command = Mock()

        self.assertTrue(board._startup_serial_board())

        self.assertEqual(board.write_command.call_count, 2)
        self.assertTrue(board.handshake_pending)

    async def test_rfcomm_failure_preserves_pairing_before_retry(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("", False, True, False, loop)
        board.btctl = Mock()
        board.bt_state = 7
        board.bt_current_device = 0
        board.bt_mac_list = ["00:06:66:64:C4:07"]
        board.bt_name_list = ["DGT_BT_21704"]
        board.bt_line = "stale output"
        board.bt_rfcomm = Mock()

        with patch("dgt.board.time.monotonic", return_value=100):
            board._defer_bluetooth_after_rfcomm_failure()

        board.btctl.stdin.write.assert_not_called()
        self.assertEqual(board.bt_state, 8)
        self.assertEqual(board.bt_retry_after, 102)
        self.assertEqual(board.bt_current_device, 0)
        self.assertEqual(board.bt_mac_list, ["00:06:66:64:C4:07"])
        self.assertEqual(board.bt_name_list, ["DGT_BT_21704"])
        self.assertEqual(board.bt_line, "stale output")
        self.assertIsNone(board.bt_rfcomm)

    async def test_rfcomm_retry_waits_then_tries_next_candidate(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("", False, True, False, loop)
        board.btctl = Mock()
        board.btctl.stdout.fileno.return_value = 42
        board.bt_state = 8
        board.bt_retry_after = 100
        board.bt_current_device = 0
        board.bt_mac_list = ["00:06:66:64:C4:07", "00:06:66:64:C4:08"]
        board.bt_name_list = ["DGT_BT_21704", "DGT_BT_21705"]

        with patch("dgt.board.time.monotonic", return_value=99):
            self.assertFalse(board._open_bluetooth())
        board.btctl.stdin.write.assert_not_called()

        with (
            patch("dgt.board.time.monotonic", return_value=101),
            patch("dgt.board.read", return_value=b""),
        ):
            self.assertFalse(board._open_bluetooth())

        board.btctl.stdin.write.assert_called_once_with("pair 00:06:66:64:C4:08\n")
        board.btctl.stdin.flush.assert_called_once_with()
        self.assertEqual(board.bt_current_device, 1)
        self.assertEqual(board.bt_state, 5)

    async def test_paired_board_is_trusted_before_rfcomm_connect(self):
        loop = asyncio.get_running_loop()
        board = DgtBoard("", False, True, False, loop)
        board.btctl = Mock()
        board.btctl.stdout.fileno.return_value = 42
        board.bt_state = 6
        board.bt_current_device = 0
        board.bt_mac_list = ["00:06:66:64:C4:07"]
        board.bt_name_list = ["DGT_BT_21704"]
        rfcomm = Mock()
        rfcomm.poll.return_value = None

        with (
            patch("dgt.board.read", return_value=b""),
            patch("dgt.board.path.exists", return_value=False),
            patch("dgt.board.subprocess.Popen", return_value=rfcomm) as popen,
        ):
            self.assertFalse(board._open_bluetooth())

        board.btctl.stdin.write.assert_called_once_with("trust 00:06:66:64:C4:07\n")
        board.btctl.stdin.flush.assert_called_once_with()
        popen.assert_called_once()
        self.assertIn("rfcomm connect 123 00:06:66:64:C4:07", popen.call_args.args[0])
        self.assertEqual(board.bt_state, 7)

    async def test_malformed_board_message_does_not_end_reader(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        # BWTIME with 2 instead of 7 data bytes: processing indexes past the end
        board._read_serial = Mock(side_effect=[bytes([0, 5]), bytes([0x0A]), bytes([0x10])])

        message = board._read_board_message(bytes([DgtMsg.DGT_MSG_BWTIME.value]))

        self.assertEqual((0x0A, 0x10), message)

    async def test_unknown_clock_ack_code_is_logged_without_error(self):
        board = DgtBoard("/dev/test", False, False, False, asyncio.get_running_loop())
        board._queue_display = Mock()

        board._process_board_message(DgtMsg.DGT_MSG_BWTIME, (0x0A, 0x10, 0x7F, 0, 0, 0, 0), 7)

    async def test_bluetooth_not_available_before_pairing_keeps_candidates(self):
        board = DgtBoard("", False, True, False, asyncio.get_running_loop())
        board.btctl = Mock()
        board.btctl.stdout.fileno.return_value = 42
        board.bt_state = 3
        board.bt_current_device = -1
        board.bt_mac_list = ["00:06:66:64:C4:07"]
        board.bt_name_list = ["DGT_BT_21704"]
        board.bt_line = "Device 11:22:33:44:55:66 not available\n"

        with patch("dgt.board.read", return_value=b""):
            self.assertFalse(board._open_bluetooth())

        self.assertEqual(["00:06:66:64:C4:07"], board.bt_mac_list)
        self.assertEqual(["DGT_BT_21704"], board.bt_name_list)
