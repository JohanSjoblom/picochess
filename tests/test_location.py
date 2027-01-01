import io
import json
import unittest
from unittest.mock import MagicMock, patch

import utilities


class TestLocation(unittest.TestCase):
    def _socket(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.getsockname.return_value = ("192.168.0.10", 40000)
        return sock

    def test_internal_ip_does_not_need_the_ip_command(self):
        with patch("utilities.socket.socket", return_value=self._socket()), patch(
            "utilities.subprocess.run", side_effect=PermissionError
        ):
            self.assertEqual("192.168.0.10", utilities.get_internal_ip())

    def _reply(self):
        reply = {"city": "Hamburg", "country": "Germany", "country_code": "DE", "ip": "203.0.113.5"}
        return io.BytesIO(json.dumps(reply).encode())

    def _get_location(self, responses):
        with patch("utilities.socket.socket", return_value=self._socket()), patch(
            "utilities.subprocess.run", side_effect=PermissionError
        ), patch("utilities.urllib.request.urlopen", side_effect=responses) as urlopen:
            return utilities.get_location(), urlopen.call_count

    def test_location_is_found_without_the_ip_command(self):
        result, requests = self._get_location([self._reply()])
        self.assertEqual(("Hamburg, Germany DE", "203.0.113.5", "192.168.0.10"), result)
        self.assertEqual(1, requests)

    def test_failed_request_is_logged_and_repeated_once(self):
        with self.assertLogs(level="WARNING") as logs:
            result, requests = self._get_location([TimeoutError("timed out"), self._reply()])
        self.assertEqual("Hamburg, Germany DE", result[0])
        self.assertEqual(2, requests)
        self.assertEqual(1, len(logs.output))
        self.assertIn("timed out", logs.output[0])

    def test_unknown_location_after_two_failed_requests(self):
        with self.assertLogs(level="WARNING") as logs:
            result, requests = self._get_location([TimeoutError("timed out")] * 3)
        self.assertEqual(("?", None, None), result)
        self.assertEqual(2, requests)
        self.assertEqual(2, len(logs.output))

    def test_no_request_without_a_network(self):
        sock = self._socket()
        sock.connect.side_effect = OSError("Network is unreachable")
        with patch("utilities.socket.socket", return_value=sock), patch(
            "utilities.urllib.request.urlopen"
        ) as urlopen:
            self.assertEqual(("?", None, None), utilities.get_location())
        urlopen.assert_not_called()
