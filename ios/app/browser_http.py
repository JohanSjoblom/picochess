"""Local-only virtual HTTP endpoint transport for unchanged upstream Tornado routes.
No external network endpoint, host system commands or credential substitution.
The worker is the owner of the virtual app and filesystem.
"""

import asyncio, json  # noqa: E401
import browser_ini
import browser_host
from urllib.parse import urlsplit, parse_qs
from tornado.httputil import HTTPServerRequest, HTTPHeaders

app = None
shared = None
GET_PATHS = frozenset({"/", "/clock", "/dgt", "/info", "/book", "/help", "/settings", "/settings/data"})
POST_ACTIONS = frozenset(
    {
        "move",
        "promotion",
        "clockbutton",
        "new_game",
        "take_back",
        "pause_resume",
        "set_position",
        "new_engine",
        "new_engine_book",
        "new_book",
        "new_time",
        "picotutor",
        "tutor_watch",
        "set_mode",
        "lang",
        "beep",
        "set_voice",
        "set_player",
        "voice_speed",
        "voice_volume",
        "phone_speaker",
        "audio_backend",
        "show_artwork",
        "rview",
        "rsound",
        "rspeed",
        "rdisplay",
        "set_book_index",
        "set_engine_favorite",
        "engine_menu_sort",
        "altmove",
        "save_game",
        "load_game",
        "resign_game",
        "pgn_replay",
        "display",
        "contlast",
        "game_end",
        "restore_position_checkpoint",
        "set_position_side",
    }
)


def configure(application, state):
    global app, shared
    app, shared = application, state


class LocalConnection:
    def __init__(self):
        self.done = asyncio.get_running_loop().create_future()
        self.status = 500
        self.headers = {}
        self.chunks = []

    def set_close_callback(self, callback):
        pass

    def _fulfilled(self):
        f = asyncio.get_running_loop().create_future()
        f.set_result(None)
        return f

    def write_headers(self, start_line, headers, chunk=None):
        self.status = start_line.code
        self.headers = dict(headers)
        if chunk:
            self.chunks.append(chunk)
        return self._fulfilled()

    def write(self, chunk):
        self.chunks.append(chunk)
        return self._fulfilled()

    def finish(self):
        if not self.done.done():
            self.done.set_result(None)


async def request(method, uri, body=""):
    parsed = urlsplit(uri)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/") or uri.startswith("//"):
        return json.dumps({"status": 400, "body": "Invalid local path", "headers": {}})
    method = method.upper()
    allowed = method == "GET" and parsed.path in GET_PATHS
    if method == "POST" and parsed.path == "/channel":
        action = parse_qs(body).get("action", [])
        allowed = len(action) == 1 and action[0] in POST_ACTIONS and "action" not in parse_qs(parsed.query)
        if allowed and action[0] == "set_voice":
            speaker = parse_qs(body).get("speaker", [""])[0]
            if speaker and speaker != "mute":
                lang = getattr(shared.get("dgttranslate"), "language", "en") if shared else "en"
                if not await browser_host.ensure_voice(lang + ":" + speaker):
                    return json.dumps({"status": 503, "body": "Private voice is unavailable.", "headers": {}})

    if method == "POST" and parsed.path == "/settings/save":
        if not browser_ini.validate_entries(body):
            return json.dumps(
                {"status": 400, "body": "Only browser-compatible preferences are supported", "headers": {}}
            )
        for entry in json.loads(body).get("entries", []):
            if entry["key"] == "narrator-voice" and entry.get("enabled", True):
                if not await browser_host.ensure_narrator(str(entry["value"]).lower()):
                    return json.dumps({"status": 503, "body": "Private Narrator bank unavailable.", "headers": {}})
        allowed = True
    if not allowed:
        return json.dumps({"status": 501, "body": "Not available in the local browser runtime", "headers": {}})
    if app is None:
        raise RuntimeError("PicoChess web application is not initialized")
    conn = LocalConnection()
    req = HTTPServerRequest(
        method=method,
        uri=uri,
        version="HTTP/1.1",
        headers=HTTPHeaders(
            {
                "Host": "picochess.local",
                "Content-Type": (
                    "application/json" if parsed.path == "/settings/save" else "application/x-www-form-urlencoded"
                ),
            }
        ),
        body=body.encode(),
        connection=conn,
    )
    req.remote_ip = "127.0.0.1"
    req.protocol = "https"
    app(req)
    await asyncio.wait_for(conn.done, 30)
    if (
        method == "POST"
        and parsed.path == "/settings/save"
        and conn.status == 200
        and any(e.get("key") in ("narrator-output", "narrator-voice") for e in json.loads(body).get("entries", []))
    ):
        browser_host.web_event(json.dumps({"event": "BrowserNarratorClear"}))
    response_body = b"".join(conn.chunks).decode("utf-8", "replace")
    if method == "GET" and parsed.path in ("/", "/clock") and conn.status == 200:
        # Attach upstream's stable menu value to rendered buttons. No translated
        # labels or DOM ordering are used by the local PGN file picker.
        import re
        # Tornado compresses whitespace in rendered JavaScript; match the
        # exact semantic render function structure regardless of line breaks.
        response_body, matches = re.subn(
            r"(btn\.className\s*=\s*'pico-sub-tile';)\s*(if\s*\(item\.disabled\))",
            r"\1 btn.dataset.picoMenuValue = String(item.value || ''); \2", response_body, count=1)
        if matches != 1:
            print("Browser PGN semantic menu marker unavailable in current template")
    return json.dumps(
        {"status": conn.status, "body": response_body, "headers": conn.headers},
        default=str,
    )


async def websocket_snapshot():
    """Use exactly the original WebSocket's connection-time state projection."""
    import server
    from types import SimpleNamespace

    class Capture:
        def __init__(self):
            self.shared = shared
            self.request = SimpleNamespace(remote_ip="browser")
            self.messages = []

        def real_ip(self):
            return "browser"

        def write_message(self, msg):
            self.messages.append(msg)

    cap = Capture()
    try:
        server.EventHandler.open(cap)
    finally:
        server.EventHandler.clients.discard(cap)
        if "browser" in server.client_ips:
            server.client_ips.remove("browser")
    return json.dumps(cap.messages, default=str)
