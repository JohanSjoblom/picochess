"""Private physical LAN listener lifecycle. No wildcard or VPN listeners."""

import ipaddress
import threading
from local_lan import RFC1918


def validated_network(pair):
    try:
        ip, net = pair
        if (
            type(ip) is ipaddress.IPv4Address
            and type(net) is ipaddress.IPv4Network
            and ip in net
            and ip not in (net.network_address, net.broadcast_address)
            and net.prefixlen >= 16
            and any(net.subnet_of(n) for n in RFC1918)
        ):
            return ip, net
    except (ValueError, TypeError):
        pass
    return None, None


class PrivateLanMonitor:
    """Keep loopback independent; replace only the validated private LAN pair.

    state is a single immutable tuple, published only after both listeners start.
    Requests on a retired socket fail authorization immediately on revocation.
    A failed bind is retried at the next poll; never leave a partial listener pair.
    """

    def __init__(self, source, create_pair, report=lambda s: None, period=2.0):
        self.source = source
        self.create_pair = create_pair
        self.report = report
        self.period = period
        self.state = (None, None)
        self.listeners = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.thread = None

    def _retire(self):
        self.state = (None, None)
        old, self.listeners = self.listeners, []
        for server, thread in old:
            server.shutdown()
            server.server_close()
            thread.join(timeout=1)

    def refresh(self):
        with self._lock:
            if self._stop.is_set():
                return
            try:
                desired = validated_network(self.source())
            except Exception:
                desired = (None, None)
            if desired == self.state:
                return
            self._retire()
            if desired[0] is None:
                return
            created = []
            try:
                # Bind both sockets before starting either serving loop.
                created = self.create_pair(str(desired[0]))
                if len(created) != 2:
                    raise RuntimeError("Expected exactly two LAN listeners")
                for server in created:
                    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
                    thread.start()
                    self.listeners.append((server, thread))
                self.state = desired
                self.report("Private LAN listener ready: " + str(desired[0]))
            except (OSError, RuntimeError) as exc:
                started = {server for server, _ in self.listeners}
                self._retire()
                for server in created:
                    if server not in started:
                        server.server_close()
                self.report("Private LAN listener unavailable; retry scheduled: " + str(type(exc).__name__))

    def start(self):
        self.refresh()

        def run():
            while not self._stop.wait(self.period):
                self.refresh()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def close(self):
        self._stop.set()
        with self._lock:
            self._retire()
        if self.thread:
            self.thread.join(timeout=self.period + 1)
