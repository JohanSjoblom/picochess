"""Private Home Server convenience mode. No credential is minted or exposed."""

import ipaddress, json, os, re, socket, subprocess  # noqa: E401
from pathlib import Path
from urllib.parse import urlsplit

RFC1918 = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
LOOP = ipaddress.ip_network("127.0.0.0/8")


def local_name():
    # Must match the name in the TLS certificate, for example my-mac.local.
    return (os.environ.get("PICO_IOS_HOST") or socket.gethostname()).lower()


def configured(base):
    try:
        return json.loads((Path(base) / "private-lan-mode.json").read_text()) == {"enabled": True, "interface": "en0"}
    except (OSError, ValueError):
        return False


def interface_network():
    # Physical Wi-Fi interface only; never trust forwarded addresses, VPNs or DNS.
    try:
        out = subprocess.check_output(["/sbin/ifconfig", "en0"], text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None, None
    for addr, mask in re.findall(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\s+netmask\s+(0x[0-9a-fA-F]+)", out):
        ip = ipaddress.ip_address(addr)
        bits = int(mask, 16)
        net = ipaddress.ip_network(f"{addr}/{ipaddress.IPv4Address(bits)}", strict=False)
        if any(net.subnet_of(n) for n in RFC1918) and ip in net and net.prefixlen >= 16:
            return ip, net
    return None, None


def allowed(handler, lan_ip, lan_net, post=False, origins=()):
    try:
        # Kernel peer AND destination. Local direct requests only. Proxy headers
        # are rejected outright even if a reverse proxy itself is on the LAN.
        h = handler.headers
        if any(
            h.get(k) is not None
            for k in ("Forwarded", "X-Forwarded-For", "X-Real-IP", "X-Forwarded-Host", "X-Forwarded-Proto")
        ):
            return False
        peer = ipaddress.ip_address(handler.client_address[0])
        dest = ipaddress.ip_address(handler.connection.getsockname()[0])
        if peer.version != 4 or dest.version != 4:
            return False
        port = handler.server.server_port
        if peer in LOOP and dest in LOOP:
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        elif lan_ip is not None and lan_net is not None and dest == lan_ip and peer in lan_net:
            hosts = {f"{lan_ip}:{port}"}
        else:
            return False
        host = h.get("Host", "")
        # Certificate-bound local name; exact, no untrusted Host or DNS inference.
        hosts.add(f"{local_name()}:{port}")
        if host.lower() not in hosts:
            return False
        expected = "https://" + host
        origin = h.get("Origin")
        # An app from another address, listed by the owner in allowed-origins.json.
        if origin in origins:
            return True
        if (post and origin != expected) or (origin is not None and origin != expected):
            return False
        if h.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return False
        referer = h.get("Referer")
        if referer:
            u = urlsplit(referer)
            if u.scheme != "https" or u.netloc != host or u.username or u.password:
                return False
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def board_target_allowed(host, lan_ip, lan_net):
    """Only numeric unicast board addresses on the current physical LAN.
    Fixed Evo protocol/port is checked independently in evo_bridge.endpoint.
    """
    try:
        if type(host) is not str or lan_ip is None or lan_net is None:
            return False
        addr = ipaddress.IPv4Address(host)
        if str(addr) != host:
            return False
        return (
            any(addr in n for n in RFC1918)
            and addr in lan_net
            and addr not in (lan_ip, lan_net.network_address, lan_net.broadcast_address)
        )
    except (ValueError, TypeError):
        return False
