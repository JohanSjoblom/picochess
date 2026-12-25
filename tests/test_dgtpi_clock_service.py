import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from dgt import pi_clock_service as service


REPO_ROOT = Path(__file__).resolve().parents[1]


class FakeCom:
    """Records calls like DirectDgtPiCom without a clock."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name, args))
            return 0

        return call

    def get_button_message(self):
        self.calls.append(("get_button_message", ()))
        return 1, -0x40, 3

    def get_time(self):
        self.calls.append(("get_time", ()))
        return [0, 5, 0, 0, 4, 59]


if hasattr(socket, "AF_UNIX"):

    class TrackingClockServer(service.ClockServer):
        """Keeps the accepted connections so a test can end them like a process exit."""

        def process_request(self, request, client_address):
            self.__dict__.setdefault("connections", []).append(request)
            super().process_request(request, client_address)


def request(op, *args):
    return json.dumps({"op": op, "args": list(args)}).encode()


class TestHandleRequest(unittest.TestCase):
    def test_runs_each_allowed_call(self):
        com = FakeCom()
        self.assertEqual({"res": 0}, service.handle_request(com, request("set_text", "  e4", 3, 16, 0)))
        self.assertEqual({"res": 0}, service.handle_request(com, request("set_and_run", 1, 0, 5, 0, 0, 0, 4, 59)))
        self.assertEqual({"res": 1, "out": [-0x40, 3]}, service.handle_request(com, request("get_button_message")))
        self.assertEqual({"res": 0, "out": [0, 5, 0, 0, 4, 59]}, service.handle_request(com, request("get_time")))
        self.assertIn(("set_text", ("  e4", 3, 16, 0)), com.calls)

    def test_rejects_anything_else_without_calling_the_library(self):
        bad = [
            b"not json",
            b"[]",
            request("dgtpicom_init"),
            request("__init__"),
            request("set_text", "x" * (service.MAX_TEXT + 1), 0, 0, 0),
            request("set_text", "a\0b", 0, 0, 0),
            request("set_text", b"x".hex(), 256, 0, 0),
            request("run", 2, 0),
            request("run", True, False),
            request("off", -1),
            request("configure", 1),
            json.dumps({"op": "run", "args": "11"}).encode(),
        ]
        for line in bad:
            with self.subTest(line=line):
                com = FakeCom()
                self.assertEqual(-1, service.handle_request(com, line)["res"])
                self.assertEqual([], com.calls)


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "the clock service needs Unix sockets")
class TestClientAndServer(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = os.path.join(directory.name, "clock.sock")

    def start_server(self, com):
        listen = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listen.bind(self.path)
        listen.listen()
        server = TrackingClockServer(com, listen)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def stop_server(self, server):
        """End the service process: its connections and its socket go away."""
        for connection in getattr(server, "connections", []):
            connection.shutdown(socket.SHUT_RDWR)
        server.shutdown()
        server.server_close()
        os.unlink(self.path)

    def test_client_calls_reach_the_library_through_the_socket(self):
        com = FakeCom()
        self.start_server(com)
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)

        self.assertEqual(0, client.init())
        self.assertEqual(0, client.set_text("  e4", 3, 16, 0))
        self.assertEqual((1, -0x40, 3), client.get_button_message())
        self.assertEqual([0, 5, 0, 0, 4, 59], client.get_time())
        self.assertEqual(0, client.stop())
        # init without configure: the service configures the clock before the first other call
        self.assertEqual(
            ["init", "configure", "set_text", "get_button_message", "get_time", "stop"], [c[0] for c in com.calls]
        )

    def test_two_clients_are_served_at_once(self):
        # A reconnect can arrive while an earlier connection is still open.
        self.start_server(FakeCom())
        first, second = service.DgtPiComClient(self.path), service.DgtPiComClient(self.path)
        self.addCleanup(first.close_locked)
        self.addCleanup(second.close_locked)
        self.assertEqual(0, first.init())
        self.assertEqual(0, second.off(1))
        self.assertEqual(0, first.configure())

    def test_request_waits_for_a_slow_clock_call_to_finish(self):
        self.assertLess(service.BUSY_WAIT, service.CLIENT_TIMEOUT)
        com = FakeCom()
        entered = threading.Event()
        release = threading.Event()

        def slow_init():
            entered.set()
            release.wait()
            com.calls.append(("init", ()))
            return 0

        com.init = slow_init
        self.start_server(com)
        self.addCleanup(release.set)
        slow = service.DgtPiComClient(self.path, timeout=0.2)
        self.addCleanup(slow.close_locked)
        self.assertEqual(-1, slow.init())
        self.assertTrue(entered.is_set())

        # Like the off call at shutdown: sent while the library is busy, it still runs.
        timer = threading.Timer(0.2, release.set)
        timer.start()
        self.addCleanup(timer.join)
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)
        self.assertEqual(0, client.off(1))
        self.assertEqual(["init", "configure", "off"], [c[0] for c in com.calls])

    @mock.patch.object(service, "BUSY_WAIT", 0.05)  # below the short client timeout used here
    def test_hung_clock_call_does_not_queue_later_requests(self):
        com = FakeCom()
        entered = threading.Event()
        release = threading.Event()

        def blocked_init():
            com.calls.append(("init", ()))
            entered.set()
            release.wait()
            return 0

        com.init = blocked_init
        server = self.start_server(com)
        self.addCleanup(release.set)
        client = service.DgtPiComClient(self.path, timeout=0.2)
        self.addCleanup(client.close_locked)
        self.assertEqual(-1, client.init())
        self.assertTrue(entered.is_set())

        probe = service.DgtPiComClient(self.path)
        self.addCleanup(probe.close_locked)
        self.assertEqual({"res": -1, "error": "clock busy"}, probe._call("get_time"))

        # Repeated reconnects while the library is stuck must not leave calls behind.
        for _ in range(20):
            self.assertEqual(-1, client.set_text("stale", 0, 0, 0))
            client.close_locked()
        self.assertEqual([("init", ())], com.calls)

        release.set()
        self.assertTrue(server.com_lock.acquire(timeout=1))
        server.com_lock.release()
        self.assertEqual(0, probe.configure())
        self.assertEqual([("init", ()), ("configure", ())], com.calls)

    def test_connection_limit_rejects_excess_clients(self):
        com = FakeCom()
        self.start_server(com)
        for _ in range(service.MAX_CONNECTIONS):
            client = service.DgtPiComClient(self.path)
            self.addCleanup(client.close_locked)
            self.assertEqual(0, client.init())

        excess = service.DgtPiComClient(self.path)
        self.addCleanup(excess.close_locked)
        self.assertEqual(-1, excess.init())
        self.assertEqual(service.MAX_CONNECTIONS, len(com.calls))

    def test_idle_connection_releases_its_slot(self):
        with mock.patch.object(service, "MAX_CONNECTIONS", 1):
            server = self.start_server(FakeCom())
        idle = service.DgtPiComClient(self.path)
        self.addCleanup(idle.close_locked)
        with mock.patch.object(service._Handler, "timeout", 0.1):
            self.assertEqual(0, idle.init())
            self.assertEqual(b"", idle.sock.recv(1))

        # The peer sees EOF just before the handler releases the slot.
        self.assertTrue(server.connection_slots.acquire(timeout=1))
        server.connection_slots.release()
        replacement = service.DgtPiComClient(self.path)
        self.addCleanup(replacement.close_locked)
        self.assertEqual(0, replacement.configure())

    def test_bad_arguments_return_an_error_and_keep_the_connection(self):
        self.start_server(FakeCom())
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)
        self.assertEqual(-1, client.run(5, 0))
        self.assertEqual(0, client.run(1, 0))

    def test_without_service_calls_fail_like_a_clock_error(self):
        with mock.patch.object(service, "_shared_com", None):
            with mock.patch.object(service, "_has_clock_rights", return_value=False):
                client = service.open_dgtpicom(socket_path=self.path)
        self.addCleanup(client.close_locked)
        self.assertEqual(-1, client.init())
        self.assertEqual((-1, 0, 0), client.get_button_message())
        self.assertIsNone(client.get_time())

        com = FakeCom()
        self.start_server(com)
        self.assertEqual(0, client.configure())  # reconnects once the service is back

    def test_a_restarted_service_sets_up_the_clock_before_polling_resumes(self):
        old = self.start_server(FakeCom())
        client = service.DgtPiComClient(self.path, timeout=0.5)
        self.addCleanup(client.close_locked)
        self.assertEqual(0, client.init())
        self.assertEqual(0, client.configure())

        self.stop_server(old)
        restarted = FakeCom()
        self.start_server(restarted)
        self.assertEqual(-1, client.get_button_message()[0])  # the poll that finds the old connection gone
        self.assertEqual((1, -0x40, 3), client.get_button_message())
        self.assertEqual([0, 5, 0, 0, 4, 59], client.get_time())
        self.assertEqual(["init", "configure", "get_button_message", "get_time"], [c[0] for c in restarted.calls])

    def test_a_reconnect_to_the_running_service_does_not_set_it_up_again(self):
        com = FakeCom()
        self.start_server(com)
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)
        self.assertEqual(0, client.init())
        self.assertEqual(0, client.configure())
        client.close_locked()
        self.assertEqual([0, 5, 0, 0, 4, 59], client.get_time())
        self.assertEqual(["init", "configure", "get_time"], [c[0] for c in com.calls])

    def test_a_too_long_request_gets_one_reply(self):
        self.start_server(FakeCom())
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)
        self.assertEqual(0, client.init())
        self.assertEqual(-1, client.set_text("x" * (2 * service.MAX_REQUEST), 0, 0, 0))
        self.assertEqual([0, 5, 0, 0, 4, 59], client.get_time())
        self.assertEqual((1, -0x40, 3), client.get_button_message())

    def test_a_missing_service_is_logged_once_and_its_return(self):
        client = service.DgtPiComClient(self.path, timeout=0.5)
        self.addCleanup(client.close_locked)
        with self.assertLogs("dgt.pi_clock_service", "INFO") as logs:
            for _ in range(3):
                self.assertEqual(-1, client.get_time() or -1)
            self.start_server(FakeCom())
            self.assertEqual(0, client.init())
        warnings = [line for line in logs.output if line.startswith("WARNING")]
        self.assertEqual(1, len(warnings))
        self.assertIn(self.path, warnings[0])
        self.assertIn("answers again", logs.output[-1])

    def test_a_fresh_service_reports_a_clock_that_cannot_be_set_up(self):
        com = FakeCom()
        com.init = lambda: com.calls.append(("init", ())) or -1
        self.start_server(com)
        client = service.DgtPiComClient(self.path)
        self.addCleanup(client.close_locked)
        self.assertIsNone(client.get_time())
        self.assertEqual(["init"], [c[0] for c in com.calls])


class TestOpenDgtpicom(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(service, "_shared_com", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_uses_the_service_when_its_socket_exists(self):
        with tempfile.NamedTemporaryFile() as fake_socket:
            with self.assertLogs("dgt.pi_clock_service", "INFO") as logs:
                com = service.open_dgtpicom(socket_path=fake_socket.name)
        self.assertIsInstance(com, service.DgtPiComClient)
        self.assertIn("service socket", logs.output[0])
        self.assertIs(com, service.open_dgtpicom())

    def test_loads_the_library_directly_without_the_service(self):
        with mock.patch.object(service, "_has_clock_rights", return_value=True):
            with mock.patch.object(service, "DirectDgtPiCom") as direct:
                with self.assertLogs("dgt.pi_clock_service", "INFO") as logs:
                    com = service.open_dgtpicom("lib.so", socket_path="/nonexistent/picochess-dgtpi.sock")
        direct.assert_called_once_with("lib.so")
        self.assertIs(com, direct.return_value)
        self.assertIn("direct library", logs.output[0])

    def test_without_clock_rights_uses_service_even_if_socket_is_missing(self):
        with mock.patch.object(service, "_has_clock_rights", return_value=False):
            with mock.patch.object(service, "DirectDgtPiCom") as direct:
                with self.assertLogs("dgt.pi_clock_service", "INFO") as logs:
                    com = service.open_dgtpicom(socket_path="/nonexistent/picochess-dgtpi.sock")
        direct.assert_not_called()
        self.assertIsInstance(com, service.DgtPiComClient)
        self.assertIn("service socket", logs.output[0])
        self.assertIn("missing", logs.output[1])
        self.assertIs(com, service.open_dgtpicom())

    def test_clock_rights_require_root_or_both_effective_capabilities(self):
        with mock.patch.object(service.os, "geteuid", return_value=0, create=True):
            self.assertTrue(service._has_clock_rights())

        with mock.patch.object(service.os, "geteuid", return_value=1000, create=True):
            for caps, expected in [
                ("0000000000020002", True),
                ("0000000000020402", True),  # also CAP_NET_BIND_SERVICE
                ("0000000000020000", False),
                ("0000000000000002", False),
                ("0000000000000000", False),
                ("invalid", False),
            ]:
                status = mock.mock_open(read_data=f"CapPrm:\t0000000000020002\nCapEff:\t{caps}\n")
                with self.subTest(caps=caps), mock.patch("builtins.open", status):
                    self.assertEqual(expected, service._has_clock_rights())
            with mock.patch("builtins.open", side_effect=OSError):
                self.assertFalse(service._has_clock_rights())


class TestServiceStart(unittest.TestCase):
    def test_refuses_to_run_outside_socket_activation(self):
        result = subprocess.run(
            [sys.executable, "-I", str(REPO_ROOT / "dgt" / "pi_clock_service.py"), "/nonexistent/dgtpicom.so"],
            capture_output=True, text=True, check=False, env={"PATH": os.environ.get("PATH", "")},
        )
        self.assertEqual(2, result.returncode)
        self.assertIn("picochess-dgtpi.socket", result.stderr)

    def test_service_runs_root_owned_copies_with_only_the_clock_rights(self):
        unit = (REPO_ROOT / "etc" / "picochess-dgtpi.service").read_text(encoding="utf-8")
        self.assertIn("ExecStart=/usr/bin/python3 -I /usr/local/libexec/picochess/dgtpi-clock-service.py", unit)
        self.assertIn("CapabilityBoundingSet=CAP_SYS_RAWIO CAP_DAC_OVERRIDE", unit)
        settings = [line for line in unit.splitlines() if not line.startswith("#")]
        self.assertFalse([line for line in settings if "/opt/picochess" in line])
        for path in ("etc/picochess.service", "install-picochess.sh"):
            self.assertNotIn("CAP_SYS_RAWIO", (REPO_ROOT / path).read_text(encoding="utf-8"), path)


class TestShutdownDgtpi(unittest.TestCase):
    def shutdown(self, com):
        import utilities

        self.addCleanup(service.CLOCK_STOPPED.clear)
        with mock.patch.object(utilities, "open_dgtpicom", return_value=com):
            with mock.patch.object(utilities.time, "sleep"):
                utilities.shutdown_dgtpi()

    def test_holds_the_clock_lock_so_polling_cannot_interleave(self):
        held = []
        com = mock.Mock()
        com.init.side_effect = lambda: held.append(service.CLOCK_LOCK.locked()) or 0
        com.configure.return_value = com.off.return_value = 0
        self.shutdown(com)
        self.assertEqual([True], held)
        self.assertFalse(service.CLOCK_LOCK.locked())
        com.off.assert_called_once_with(1)
        com.stop.assert_called_once_with()
        self.assertTrue(service.CLOCK_STOPPED.is_set())

    def test_retries_switching_the_clock_off(self):
        com = mock.Mock()
        com.init.return_value = com.configure.return_value = 0
        com.off.side_effect = [-1, -1, 0]
        self.shutdown(com)
        self.assertEqual(3, com.off.call_count)
        com.stop.assert_called_once_with()


class TestServiceState(unittest.TestCase):
    def run_ops(self, com, state, *ops):
        return [service.handle_request(com, request(op), state)["res"] for op in ops]

    def test_a_clock_that_will_not_configure_is_not_initialized_again(self):
        com = FakeCom()
        com.configure = lambda: com.calls.append(("configure", ())) or -1
        state = service.new_state()
        self.assertEqual([-1, -1, -1], self.run_ops(com, state, "get_button_message", "get_time", "get_time"))
        self.assertEqual(["init", "configure"], [c[0] for c in com.calls])  # later retries wait SETUP_RETRY
        state["retry_at"] = 0
        self.run_ops(com, state, "get_time")
        self.assertEqual(["init", "configure", "configure"], [c[0] for c in com.calls])

    def test_after_stop_only_init_reaches_the_library(self):
        com = FakeCom()
        state = service.new_state()
        self.assertEqual([0, 0, 0], self.run_ops(com, state, "init", "configure", "stop"))
        com.calls.clear()
        self.assertEqual([-1, -1, -1], self.run_ops(com, state, "get_button_message", "get_time", "configure"))
        self.assertEqual([], com.calls)
        self.assertEqual([0, 0], self.run_ops(com, state, "init", "configure"))
        self.assertEqual(0, self.run_ops(com, state, "get_time")[0])


class TestDirectDgtPiCom(unittest.TestCase):
    def test_wraps_the_library_calls(self):
        lib = mock.Mock()
        lib.dgtpicom_set_text.return_value = 0

        def get_button_message(button, button_time):
            button.contents.value, button_time.contents.value = -0x40, 3
            return 1

        def get_time(buffer):
            ctypes.memmove(buffer, bytes([0, 5, 0, 0, 4, 59]), 6)

        lib.dgtpicom_get_button_message.side_effect = get_button_message
        lib.dgtpicom_get_time.side_effect = get_time
        with mock.patch.object(service.ctypes.cdll, "LoadLibrary", return_value=lib):
            com = service.DirectDgtPiCom("dgtpicom.so")
        self.assertEqual((1, -0x40, 3), com.get_button_message())
        self.assertEqual([0, 5, 0, 0, 4, 59], com.get_time())
        self.assertEqual(0, com.set_text("e4", 3, 16, 0))
        lib.dgtpicom_set_text.assert_called_once_with(b"e4", 3, 16, 0)
        self.assertEqual(0, com.stop())
        # Replies go to the client as JSON.
        self.assertEqual({"res": 0, "out": [0, 5, 0, 0, 4, 59]}, service.handle_request(com, request("get_time")))


class TestImportWithoutUnixSockets(unittest.TestCase):
    def test_picochess_startup_imports_work_on_python_without_af_unix(self):
        # Windows Python has no AF_UNIX, so socketserver has no UnixStreamServer.
        # Remove it elsewhere to take the same path; it is already absent there.
        code = (
            "import socket\n"
            "if hasattr(socket, 'AF_UNIX'): del socket.AF_UNIX\n"
            "import utilities, dgt.pi\n"
            "from dgt import pi_clock_service\n"
            "assert not hasattr(pi_clock_service, 'ClockServer')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False
        )
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
