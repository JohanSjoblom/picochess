"""Owner-paired, read-only download catalogue for the private LAN Home Server.
No directories are exposed, only the explicitly pinned local collection entries.
"""

from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import quote
import hashlib, hmac, ipaddress, json, os, stat  # noqa: E401

BASE = Path(os.environ.get("PICO_IOS_DIST") or Path(__file__).resolve().parent.parent / "dist").resolve()
ROOT = BASE.parent / "Server-Daten/Engine-Pakete"
PREFIX = "/private-preview/engine-packs/"
_index = BASE / "private-engine-packs.json"
META = json.loads(_index.read_text()) if _index.is_file() else []
BY_ID = {e["id"]: e for e in META}
assert len(BY_ID) == len(META)
for e in META:
    rel = Path(e["path"])
    assert not rel.is_absolute() and ".." not in rel.parts
    assert rel.parts[0] in (
        "02 - Android OEX",
        "03 - iOS WASM",
        "04 - Raspberry Pi Legacy Windows and DOS (private)",
        "05 - Source and build packages",
    )
    assert (ROOT / rel).resolve().is_relative_to(ROOT.resolve())
    assert len(e["sha256"]) == 64 and e["size"] > 0
    assert e["name"] == rel.name and rel.suffix.lower() in (".apk", ".zip", ".md", ".html")


def authorized(handler, key, cookie_digest):
    # The server already rejects non-LAN peers/foreign origins before dispatch.
    if getattr(handler, "local_access", lambda: False)():
        return True
    try:
        peer = ipaddress.ip_address(handler.client_address[0])
        if (
            not (peer.is_private or peer.is_loopback)
            or handler.headers.get("Sec-Fetch-Site") == "cross-site"
            or not key
        ):
            return False
        if hmac.compare_digest(handler.headers.get("Authorization", ""), "Bearer " + key):
            return True
        cookie = SimpleCookie(handler.headers.get("Cookie", "")).get("pico_preview")
        return bool(cookie and hmac.compare_digest(cookie.value, cookie_digest(key)))
    except (ValueError, TypeError):
        return False


def serve(handler, path, head, key, cookie_digest):
    if not authorized(handler, key, cookie_digest):
        handler.send_error(403)
        return
    rel = path.removeprefix(PREFIX)
    if rel == "index.json":
        public = [{k: v for k, v in e.items() if k != "path"} for e in META]
        body = json.dumps({"scope": "owner-private", "files": public}, ensure_ascii=False).encode()
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Vary", "Cookie, Authorization")
        handler.send_header("Cache-Control", "private, no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.end_headers()
        if not head:
            handler.wfile.write(body)
        return
    e = BY_ID.get(rel)
    if not e:
        handler.send_error(404)
        return
    fpath = ROOT / e["path"]
    try:
        if fpath.is_symlink() or not fpath.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError("Unsafe file")
        stream = fpath.open("rb")
        with stream:
            import os

            st = os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size != e["size"]:
                raise ValueError("Package changed")
            if hashlib.file_digest(stream, "sha256").hexdigest() != e["sha256"]:
                raise ValueError("Package changed")
            after = os.fstat(stream.fileno())
            if (after.st_mtime_ns, after.st_size) != (st.st_mtime_ns, st.st_size):
                raise ValueError("Package changed")
            stream.seek(0)
            mime = {
                ".apk": "application/vnd.android.package-archive",
                ".zip": "application/zip",
                ".md": "text/markdown; charset=utf-8",
                ".html": "text/html; charset=utf-8",
            }[fpath.suffix.lower()]
            handler.send_response(200)
            handler.send_header("Content-Type", mime)
            handler.send_header("Content-Length", str(st.st_size))
            handler.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(e["name"], safe=""))
            handler.send_header("Vary", "Cookie, Authorization")
            handler.send_header("Cache-Control", "private, no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.end_headers()
            if not head:
                try:
                    handler.copyfile(stream, handler.wfile)
                except (BrokenPipeError, ConnectionResetError):
                    pass
    except (OSError, ValueError):
        handler.send_error(404, "Pinned local package unavailable or changed")
