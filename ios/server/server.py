#!/usr/bin/env python3
"""Private LAN static preview. No chess processing happens here."""

import http.server, ssl, hmac, json, functools, os, threading, subprocess, hashlib, stat, sys, ipaddress, shutil  # noqa: E401
from pathlib import Path
from urllib.parse import urlsplit, unquote
from http.cookies import SimpleCookie

BASE = Path(os.environ.get("PICO_IOS_DIST") or Path(__file__).resolve().parent.parent / "dist").resolve()


def optional(path, default):
    # Private libraries are optional; without them only the app itself is served.
    return json.loads(path.read_text()) if path.is_file() else default


WWW = BASE / "www"
from local_lan import configured, interface_network, allowed  # noqa: E402

LOCAL_MODE = configured(BASE) and (
    not os.environ.get("PICO_TEST_PORT") or os.environ.get("PICO_TEST_LOCAL_MODE") == "1"
)
LAN_MONITOR = None
# Other https addresses whose app may use this library, for example ["https://chess.example.org"]. Default: none.
_origins = BASE / "allowed-origins.json"
ORIGINS = frozenset(json.loads(_origins.read_text())) if _origins.is_file() else frozenset()
assert all(
    isinstance(o, str) and o.startswith("https://") and o.count("/") == 2 for o in ORIGINS
), "allowed-origins.json: https addresses without a path only"
sys.path.insert(0, str(BASE / "server-deps"))
PRIVATE = BASE.parent / "Private-MAME"
CERT = BASE / "zertifikate"
FILES = set(json.loads((BASE / "public-assets.json").read_text()))
PRIVATE_PREVIEW_ROOT = BASE / "Private-Preview"
PRIVATE_PREVIEW = optional((BASE / "private-preview-manifest.json"), {})
for rel, entry in PRIVATE_PREVIEW.items():
    assert not Path(rel).is_absolute() and ".." not in Path(rel).parts
    assert (PRIVATE_PREVIEW_ROOT / rel).resolve().is_relative_to(PRIVATE_PREVIEW_ROOT.resolve())
    assert rel not in FILES


def private_cookie(key):
    return hmac.new(key.encode(), b"picochess-private-preview-assets-v1", hashlib.sha256).hexdigest()


PRIVATE_PATHS = {}
# Owner-provided original DOS game ZIPs, not under WWW and never public.
DOS_ROOT = BASE.parent / "Server-Daten/DOS-Programme"
DOS_MANIFEST = optional((BASE / "private-dos-manifest.json"), {})
for dos_id, dos_entry in DOS_MANIFEST.items():
    assert dos_id.endswith("-dos-original") and Path(dos_id).name == dos_id
    filename = dos_entry["file"]
    assert filename.endswith(".zip") and Path(filename).name == filename
    assert (DOS_ROOT / filename).resolve().is_relative_to(DOS_ROOT.resolve())

# Candidate package is local-only, every private path remains authenticated.
artwork_catalog = optional(BASE / "browser-artwork-catalog.json", {"packs": {}})["packs"]
if (BASE / "retro-extra-artwork.json").is_file():
    artwork_catalog.update(json.loads((BASE / "retro-extra-artwork.json").read_text()))
for entry in json.loads((WWW / "engine-catalog.json").read_text()):
    if entry["kind"] != "retro":
        continue
    for filename in entry["romArchives"]:
        assert filename.endswith(".zip") and Path(filename).name == filename
        PRIVATE_PATHS["/private-mame/roms/" + filename] = PRIVATE / "Browser-ROMs" / filename
    filename = entry.get("artworkArchive")
    if filename:
        assert filename.endswith(".zip") and Path(filename).name == filename
        if Path(filename).stem not in artwork_catalog:
            continue
        target = PRIVATE / artwork_catalog[Path(filename).stem]["file"]
        assert target.resolve().is_relative_to(PRIVATE.resolve())
        PRIVATE_PATHS["/private-mame/artwork/" + filename] = target
# Exact prior immutable artwork paths remain available to old installed app pages.
legacy_art = BASE / "retro-legacy-artwork-0211.json"
if legacy_art.is_file():
    for filename, rec in json.loads(legacy_art.read_text()).items():
        assert filename.endswith(".zip") and Path(filename).name == filename
        target = PRIVATE / rec["file"]
        assert (
            target.resolve().is_relative_to(PRIVATE.resolve())
            and len(rec["sha256"]) == 64
            and all(c in "0123456789abcdef" for c in rec["sha256"])
        )
        PRIVATE_PATHS.setdefault("/private-mame/artwork/" + filename, target)
for filename in optional((BASE / "private-historic.json"), []):
    assert filename.endswith(".py") and Path(filename).name == filename
    PRIVATE_PATHS["/private-historic/" + filename] = BASE.parent / "Private-Historic" / filename
for entry in json.loads((WWW / "private-books.json").read_text()).values():
    filename = entry["name"]
    assert Path(filename).name == filename and (filename.endswith(".bin") or filename == "opening.data")
    PRIVATE_PATHS["/private-books/" + filename] = BASE.parent / "Private-Books" / filename
for entry in json.loads((WWW / "private-voices.json").read_text()).values():
    filename = entry["name"]
    assert Path(filename).name == filename and filename.endswith(".zip")
    PRIVATE_PATHS["/private-voices/" + filename] = BASE.parent / "Private-Voices" / filename
# Old exact 0.20.18 voices stay reachable while an installed PWA accepts its update.
legacy_voices = BASE / "private-voice-legacy-0218.json"
if legacy_voices.is_file():
    for filename, entry in json.loads(legacy_voices.read_text()).items():
        assert Path(filename).name == filename and filename.endswith("_moves.zip")
        target = BASE.parent / "Private-Voices" / filename
        assert (
            target.is_file()
            and not target.is_symlink()
            and target.stat().st_size == entry["size"]
            and hashlib.sha256(target.read_bytes()).hexdigest() == entry["sha256"]
        )
        PRIVATE_PATHS.setdefault("/private-voices/" + filename, target)
# Optional: user-owned PGNs/audio are served exclusively through the existing authenticated private route.
PGN_CACHE = BASE.parent / "Private-PGN-Compat"
PGN_ROOT = BASE.parent / "Server-Daten/PGN-Engine"
pgn_assets = json.loads((WWW / "pgn-catalog.json").read_text())
for group, sub in (("games", "pgn_games"), ("audio", "pgn_audio")):
    for name in pgn_assets[group]:
        assert Path(name).name == name
        PRIVATE_PATHS["/private-pgn/" + group + "/" + name] = PGN_ROOT / sub / name
# Original local Battle Chess PCM effects only; no voices, no public cache.
BATTLE_ROOT = BASE.parent / "Server-Daten/Battle-Chess-Toene"
BATTLE_FILES = optional((BASE / "private-battle-samples.json"), {})
for filename in BATTLE_FILES:
    assert Path(filename).name == filename and (filename == "index.json" or filename.endswith(".wav"))
    PRIVATE_PATHS["/private-battle/samples/" + filename] = BATTLE_ROOT / filename
MEDIA_MANIFEST = BASE / "private-media-manifest.json"


def compatible_pgn_cache(target):
    # This directory is deliberately outside WWW/public allowlist. Cache bytes
    # can only be served after private original path authentication above.
    try:
        if PGN_CACHE.is_symlink() or not PGN_CACHE.is_dir():
            return None
        st = PGN_CACHE.stat()
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            return None
        with target.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        cached = PGN_CACHE / f"{digest}-q5.mp3"
        if cached.is_symlink() or not cached.is_file():
            return None
        st = cached.stat()
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600 or st.st_size < 128:
            return None
        with cached.open("rb") as f:
            header = f.read(3)
        if header != b"ID3" and header[:2] not in (b"\xff\xfb", b"\xff\xf3"):
            return None
        return cached
    except OSError:
        return None


class Handler(http.server.SimpleHTTPRequestHandler):
    def listed(self):
        return self.headers.get("Origin") in ORIGINS and urlsplit(self.path).path.startswith("/private-")

    def do_OPTIONS(self):
        if not self.listed():
            self.send_error(403)
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        if self.headers.get("Access-Control-Request-Private-Network") == "true":
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Length", "0")
        self.end_headers()

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".wasm": "application/wasm",
        ".webmanifest": "application/manifest+json",
    }

    def end_headers(self):
        if getattr(self, "headers", None) is not None and self.listed():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Vary", "Origin")
        for key, value in [
            ("Cross-Origin-Opener-Policy", "same-origin"),
            ("Cross-Origin-Embedder-Policy", "require-corp"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Cache-Control", "no-store"),
        ]:
            self.send_header(key, value)
        super().end_headers()

    def log_message(self, format, *args):
        # No query parameters or bearer credentials in logs.
        pass

    def local_access(self, post=False):
        lan_ip, lan_net = LAN_MONITOR.state if LAN_MONITOR is not None else (None, None)
        return LOCAL_MODE and allowed(self, lan_ip, lan_net, post=post, origins=ORIGINS if self.listed() else ())

    def private_status(self, head=False):
        body = json.dumps({"local": bool(self.local_access())}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def preview_pair(self):
        if LOCAL_MODE:
            if not self.local_access(post=True):
                self.send_error(403)
                return
            self.send_response(204)
            self.end_headers()
            return
        # Same-origin, explicitly paired browser. Never return the bearer as a
        # credential or include it in a query URL. Cookie is limited to preview assets.
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin", "")
        key = (PRIVATE / ".access-key").read_text().strip()
        try:
            u = urlsplit("https://" + host)
            valid = (
                u.hostname
                and not u.username
                and not u.password
                and not u.path
                and not u.query
                and not u.fragment
                and u.port == self.server.server_port
            )
        except ValueError:
            valid = False
        if (
            not valid
            or not self.listed()
            and (origin != "https://" + host or self.headers.get("Sec-Fetch-Site") == "cross-site")
            or not key
            or not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key)
        ):
            self.send_error(403)
            return
        self.send_response(204)
        self.send_header(
            "Set-Cookie",
            "pico_preview=" + private_cookie(key) + "; Path=/private-preview/; Secure; HttpOnly; SameSite=Strict",
        )
        self.send_header("Vary", "Authorization")
        self.end_headers()

    def library_pair_code(self):
        if LOCAL_MODE:
            self.send_error(410, "Local library pairing is disabled")
            return
        # A local owner creates a single-use 8-digit code in a mode-0600 file.
        # The private HTTPS client must know that code; no LAN-wide bypass.
        try:
            client = ipaddress.ip_address(self.client_address[0])
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin", "")
            u = urlsplit("https://" + host)
            if (
                not (client.is_private or client.is_loopback)
                or not u.hostname
                or u.username
                or u.password
                or u.path
                or u.query
                or u.fragment
                or u.port != self.server.server_port
                or not self.listed()
                and (origin != "https://" + host or self.headers.get("Sec-Fetch-Site") == "cross-site")
            ):
                raise PermissionError("Origin not allowed")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("JSON required")
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 128:
                raise ValueError("Invalid length")
            self.connection.settimeout(8)
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict) or set(data) != {"code"}:
                raise ValueError("Invalid request")
            from private_pairing import redeem

            key = (PRIVATE / ".access-key").read_text().strip()
            if not redeem(PRIVATE, key, data["code"], os.environ.get("PICO_TEST_PORT")):
                raise PermissionError("Invalid or expired pairing code")
            body = json.dumps({"key": key}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Set-Cookie",
                "pico_preview=" + private_cookie(key) + "; Path=/private-preview/; Secure; HttpOnly; SameSite=Strict",
            )
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
        except PermissionError:
            self.send_error(403, "Private pairing rejected")
        except (ValueError, TypeError, KeyError, UnicodeError):
            self.send_error(400, "Invalid pairing request")
        except (OSError, ImportError):
            self.send_error(503, "Private pairing unavailable")

    def preview_asset(self, path, head):
        rel = path.removeprefix("/private-preview/")
        entry = PRIVATE_PREVIEW.get(rel)
        if not entry:
            self.send_error(404)
            return
        key = "" if LOCAL_MODE else (PRIVATE / ".access-key").read_text().strip()
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            value = cookie.get("pico_preview")
            allowed = bool(key and value and hmac.compare_digest(value.value, private_cookie(key)))
        except Exception:
            allowed = False
        if not (
            self.local_access()
            if LOCAL_MODE
            else (allowed or (key and hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key)))
        ):
            self.send_error(403)
            return
        target = PRIVATE_PREVIEW_ROOT / rel
        try:
            if target.is_symlink() or not target.resolve().is_relative_to(PRIVATE_PREVIEW_ROOT.resolve()):
                raise ValueError("Unsafe asset")
            body = target.read_bytes()
            if len(body) != entry["size"] or hashlib.sha256(body).hexdigest() != entry["sha256"]:
                raise ValueError("Asset changed")
        except (OSError, ValueError):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", self.guess_type(str(target)) if target.suffix != ".mjs" else "text/javascript")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Vary", "Cookie, Authorization")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-store")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def serve(self, head=False):
        path = unquote(urlsplit(self.path).path)
        if LOCAL_MODE and not self.local_access():
            self.send_error(403)
            return
        if path == "/private-library/status":
            self.private_status(head)
            return
        if path == "/private-media/manifest.json":
            try:
                key = "" if LOCAL_MODE else (PRIVATE / ".access-key").read_text().strip()
            except OSError:
                key = ""
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if (
                not self.listed()
                and (
                    (origin is not None and origin != "https://" + host)
                    or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
                )
                or not (
                    self.local_access()
                    if LOCAL_MODE
                    else (key and hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key))
                )
            ):
                self.send_error(403)
                return
            try:
                if MEDIA_MANIFEST.is_symlink() or not MEDIA_MANIFEST.is_file():
                    raise ValueError("Unsafe media manifest")
                body = MEDIA_MANIFEST.read_bytes()
                if not 0 < len(body) <= 100000:
                    raise ValueError("Invalid media manifest size")
                schema = urlsplit(self.path).query
                if schema != "schema=3":
                    legacy = json.loads(body)
                    legacy.get("pgn_audio", {}).pop("hoerspiel_nwz-English.ogg", None)
                    if schema == "schema=2":
                        if "pgn_indexes" in legacy:
                            legacy["pgn_indexes"] = {
                                k: v for k, v in legacy["pgn_indexes"].items() if k == "hoerspiel_nwz.json"
                            }
                    else:
                        legacy.pop("pgn_indexes", None)
                    body = json.dumps(legacy, ensure_ascii=False).encode()
            except (OSError, ValueError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Vary", "Authorization")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if path.startswith("/private-preview/engine-packs/"):
            from engine_pack_service import serve

            serve(self, path, head, "" if LOCAL_MODE else (PRIVATE / ".access-key").read_text().strip(), private_cookie)
            return
        if path.startswith("/private-preview/"):
            self.preview_asset(path, head)
            return
        if path.startswith("/private-dos/"):
            # Exact route; no arbitrary filename or directory lookup.
            dos_id = path.removeprefix("/private-dos/").removesuffix(".zip")
            entry = DOS_MANIFEST.get(dos_id)
            if not entry or path != "/private-dos/" + dos_id + ".zip":
                self.send_error(404)
                return
            try:
                key = "" if LOCAL_MODE else (PRIVATE / ".access-key").read_text().strip()
            except OSError:
                key = ""
            if not (
                self.local_access()
                if LOCAL_MODE
                else (key and hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key))
            ):
                self.send_error(403)
                return
            target = DOS_ROOT / entry["file"]
            try:
                if target.is_symlink() or target.resolve().parent != DOS_ROOT.resolve():
                    raise ValueError("Unsafe DOS asset")
                body = target.read_bytes()
                if len(body) != entry["size"] or hashlib.sha256(body).hexdigest() != entry["sha256"]:
                    raise ValueError("Changed DOS asset")
            except (OSError, ValueError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-type", "application/zip")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Vary", "Authorization")
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if path.startswith("/private-pgn/indexes/"):
            try:
                key = "" if LOCAL_MODE else (PRIVATE / ".access-key").read_text().strip()
            except OSError:
                key = ""
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if (
                not self.listed()
                and (
                    (origin is not None and origin != "https://" + host)
                    or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
                )
                or not (
                    self.local_access()
                    if LOCAL_MODE
                    else (key and hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key))
                )
            ):
                self.send_error(403)
                return
            name = path.removeprefix("/private-pgn/indexes/")
            if Path(name).name != name:
                self.send_error(404)
                return
            target = BASE / "Private-PGN-Indexes" / name
            try:
                entry = json.loads(MEDIA_MANIFEST.read_text())["pgn_indexes"][target.name]
                if target.is_symlink() or target.resolve().parent != (BASE / "Private-PGN-Indexes").resolve():
                    raise ValueError("Unsafe index")
                body = target.read_bytes()
                if len(body) != entry["size"] or hashlib.sha256(body).hexdigest() != entry["sha256"]:
                    raise ValueError("Changed index")
            except (OSError, ValueError, KeyError):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Vary", "Authorization")
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if path in PRIVATE_PATHS:
            if not (
                self.local_access()
                if LOCAL_MODE
                else hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + (PRIVATE / ".access-key").read_text().strip()
                )
            ):
                self.send_error(403)
                return
            target = PRIVATE_PATHS[path]
            if not target.is_file() or target.is_symlink():
                self.send_error(404)
                return
            # The owner-only source-hashed cache avoids start-up transcode latency.
            # Missing/invalid cache falls back to original private in-memory MP3 conversion.
            if path.startswith("/private-battle/samples/"):
                filename = target.name
                expected = BATTLE_FILES[filename]
                try:
                    if (
                        target.resolve() != BATTLE_ROOT.resolve() / filename
                        or target.parent.resolve() != BATTLE_ROOT.resolve()
                    ):
                        raise ValueError("Unsafe path")
                    body = target.read_bytes()
                    if len(body) != expected["size"] or hashlib.sha256(body).hexdigest() != expected["sha256"]:
                        raise ValueError("Changed source")
                except (OSError, ValueError):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav" if filename.endswith(".wav") else "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Vary", "Authorization")
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers()
                if not head:
                    self.wfile.write(body)
                return
            if path.startswith("/private-pgn/audio/"):
                cached = compatible_pgn_cache(target)
                if cached is not None:
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(cached.stat().st_size))
                    self.send_header("Vary", "Authorization")
                    self.send_header("Cache-Control", "private, no-store")
                    self.end_headers()
                    if not head:
                        with cached.open("rb") as f:
                            self.copyfile(f, self.wfile)
                    return
                try:
                    result = subprocess.run(
                        [
                            shutil.which("ffmpeg") or "ffmpeg",
                            "-nostdin",
                            "-v",
                            "error",
                            "-i",
                            str(target),
                            "-vn",
                            "-codec:a",
                            "libmp3lame",
                            "-q:a",
                            "5",
                            "-f",
                            "mp3",
                            "pipe:1",
                        ],
                        capture_output=True,
                        timeout=120,
                        check=True,
                    )
                    audio = result.stdout
                    if not audio:
                        raise ValueError("Empty compatible audio")
                except (OSError, ValueError, subprocess.SubprocessError):
                    self.send_error(503, "Private compatible PGN audio unavailable")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(audio)))
                self.send_header("Vary", "Authorization")
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers()
                if not head:
                    self.wfile.write(audio)
                return
            self.send_response(200)
            self.send_header("Content-type", "application/zip" if path.endswith(".zip") else "application/octet-stream")
            self.send_header("Content-Length", str(target.stat().st_size))
            self.send_header("Vary", "Authorization")
            self.send_header("Cache-Control", "private, no-store")
            self.end_headers()
            if not head:
                with target.open("rb") as f:
                    self.copyfile(f, self.wfile)
            return
        if path == "/":
            path = "/index.html"
        if path[1:] not in FILES or not (WWW / path[1:]).resolve().is_relative_to(WWW):
            self.send_error(404)
            return
        self.path = path
        if head:
            super().do_HEAD()
        else:
            super().do_GET()

    def do_POST(self):
        if LOCAL_MODE and not self.local_access(post=True):
            self.send_error(403)
            return
        path = urlsplit(self.path).path
        if path == "/private-preview/pair":
            self.preview_pair()
            return
        if path == "/private-library/pair-code":
            self.library_pair_code()
            return
        if path.startswith("/board-evo/"):
            self.send_error(404)
            return  # Direct WSS only; no Home Server relay.
        # The test fixture is never present on a production/LAN serving process.
        path = urlsplit(self.path).path
        if not (
            os.environ.get("PICO_TEST_PORT")
            and os.environ.get("PICO_BOARD_FIXTURE") == "1"
            and path.startswith("/board-test/")
        ):
            self.send_error(404)
            return
        if not hmac.compare_digest(
            self.headers.get("Authorization", ""), "Bearer " + (PRIVATE / ".access-key").read_text().strip()
        ):
            self.send_error(403)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 8192:
                raise ValueError("Invalid request length")
            data = json.loads(self.rfile.read(n))
            from board_fixture import fixture

            result = fixture.call(path.split("/")[-1], data)
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ValueError, TypeError, KeyError):
            self.send_error(400)

    def do_GET(self):
        self.serve()

    def do_HEAD(self):
        self.serve(True)

    def list_directory(self, path):
        self.send_error(404)
        return None


class InstallationHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if LOCAL_MODE:
            lan_ip, lan_net = LAN_MONITOR.state if LAN_MONITOR is not None else (None, None)
            # Plain HTTP installation page has no private payload; still restrict
            # its peer and destination to loopback or the currently validated LAN.
            peer = ipaddress.ip_address(self.client_address[0])
            dest = ipaddress.ip_address(self.connection.getsockname()[0])
            if not (
                (peer.is_loopback and dest.is_loopback) or (dest == lan_ip and lan_net is not None and peer in lan_net)
            ):
                self.send_error(403)
                return
        if self.path not in ("/", "/installation.html"):
            self.send_error(404)
            return
        data = (Path(__file__).resolve().parent / "installation.html").read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT / "server.crt", CERT / "server.key")
    test_port = os.environ.get("PICO_TEST_PORT")
    port = int(test_port or 8453)
    from contextlib import ExitStack
    from lan_listener import PrivateLanMonitor

    def create_pair(address, installation=True):
        servers = []
        try:
            server = http.server.ThreadingHTTPServer((address, port), functools.partial(Handler, directory=str(WWW)))
            servers.append(server)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            if installation:
                servers.append(http.server.ThreadingHTTPServer((address, 8090), InstallationHandler))
            return servers
        except BaseException:
            for server in servers:
                server.server_close()
            raise

    # Fail closed to loopback if the explicit private-LAN configuration is missing.
    # Never bind wildcard/public interfaces in this private Home Server candidate.
    address = "127.0.0.1"
    with ExitStack() as stack:
        servers = create_pair(address, not test_port)
        for server in servers:
            stack.callback(server.server_close)
        if LOCAL_MODE and not test_port:
            LAN_MONITOR = PrivateLanMonitor(interface_network, create_pair, lambda s: print(s, flush=True))
            LAN_MONITOR.start()
            stack.callback(LAN_MONITOR.close)
        print(f"PicoChess private: {address}:{port}; local library={LOCAL_MODE}", flush=True)
        for server in servers[1:]:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        servers[0].serve_forever()
