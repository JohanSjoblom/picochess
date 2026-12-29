import unittest, ipaddress  # noqa: E401
from types import SimpleNamespace
from unittest.mock import patch
from local_lan import allowed, board_target_allowed

ip = ipaddress.ip_address("192.168.2.51")
network = ipaddress.ip_network("192.168.2.0/24")


def make(peer="192.168.2.23", dest="192.168.2.51", host="192.168.2.51:8453", **headers):
    return SimpleNamespace(
        headers={"Host": host, **headers},
        client_address=(peer, 99),
        connection=SimpleNamespace(getsockname=lambda: (dest, 8453)),
        server=SimpleNamespace(server_port=8453),
    )


@patch.dict("os.environ", PICO_IOS_HOST="my-mac.local")
class Test(unittest.TestCase):
    def test_lan_and_loop(self):
        self.assertTrue(allowed(make(), ip, network))
        self.assertTrue(allowed(make(peer="127.0.0.1", dest="127.0.0.1", host="localhost:8453"), ip, network))
        self.assertTrue(allowed(make(host="my-mac.local:8453"), ip, network))

    def test_system_hostname_without_override(self):
        with patch.dict("os.environ", PICO_IOS_HOST=""), patch(
            "local_lan.socket.gethostname", return_value="home.local"
        ):
            self.assertTrue(allowed(make(host="home.local:8453"), ip, network))
            self.assertFalse(allowed(make(host="my-mac.local:8453"), ip, network))

    def test_nonlocal(self):
        for peer in ("8.8.8.8", "192.168.1.23", "10.0.0.2", "100.64.0.2", "169.254.1.1", "::1"):
            self.assertFalse(allowed(make(peer=peer), ip, network))

    def test_destination(self):
        self.assertFalse(allowed(make(dest="192.168.1.23"), ip, network))
        self.assertFalse(allowed(make(dest="127.0.0.1"), ip, network))

    def test_foreign_host_origin(self):
        for h in ("attacker.test:8453", "192.168.2.51:99", "username@192.168.2.51:8453"):
            self.assertFalse(allowed(make(host=h), ip, network))
        self.assertFalse(allowed(make(Origin="https://attacker.test"), ip, network))
        self.assertFalse(allowed(make(Referer="https://attacker.test"), ip, network))
        self.assertFalse(allowed(make(**{"Sec-Fetch-Site": "cross-site"}), ip, network))
        self.assertFalse(allowed(make(**{"Sec-Fetch-Site": "same-site"}), ip, network))

    def test_forwarded(self):
        for k in ("Forwarded", "X-Forwarded-For", "X-Real-IP", "X-Forwarded-Host", "X-Forwarded-Proto"):
            self.assertFalse(allowed(make(**{k: "192.168.2.2"}), ip, network))

    def test_board_targets(self):
        self.assertTrue(board_target_allowed("192.168.2.23", ip, network))
        for host in (
            "8.8.8.8",
            "192.168.1.22",
            "192.168.2.0",
            "192.168.2.255",
            "192.168.2.51",
            "127.0.0.1",
            "169.254.1.1",
            "localhost",
            "192.168.2.23:8080",
            "http://192.168.2.23",
            "192.168.00.23",
        ):
            self.assertFalse(board_target_allowed(host, ip, network), host)
        self.assertFalse(board_target_allowed("192.168.2.23", None, None))

    def test_post(self):
        self.assertFalse(allowed(make(), ip, network, post=True))
        self.assertTrue(allowed(make(Origin="https://192.168.2.51:8453"), ip, network, post=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
