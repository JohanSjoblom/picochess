"""Android-only Retro catalog; the native bridge owns folder grants and launching."""
import asyncio
from html import escape
import json
import logging
from pathlib import Path
import re

log = logging.getLogger(__name__)
MACHINE = re.compile(r"[a-z0-9_]{1,48}\Z")


def saved_machine(value):
    """Resolve the catalog identity, not an executable from a previous payload."""
    path = Path(str(value or ""))
    parts = path.parts
    if not parts or ".." in parts or not MACHINE.fullmatch(path.name):
        return None
    if len(parts) == 2 and parts[0] == "mame":
        return path.name
    if len(parts) >= 4 and parts[-4] == "engines" and parts[-2] == "mame":
        return path.name
    return None


class Retro:
    def __init__(self, launcher, engine_dir):
        from android_retro_profiles import PROFILES
        from android_retro_display import DISPLAY_NAMES
        self.launcher = launcher
        self.root = Path(engine_dir) / "mame"
        self.profiles = PROFILES
        self.display_names = DISPLAY_NAMES
        self.status = {"installed": False, "configured": False, "available": []}
        self.menu = None
        self.lock = None
        self.active_ids = set()
        from android_launch import ReadOnlyDiscovery
        self.discovery=ReadOnlyDiscovery(self.scan)

    def scan(self):
        raw = json.loads(str(self.launcher.scanRetro()))
        if not isinstance(raw, dict):
            raise ValueError("Invalid native Retro status")
        items = raw.get("available", [])
        if not isinstance(items, list):
            raise ValueError("Invalid native Retro catalog")
        available = {x for x in items if isinstance(x, str) and MACHINE.fullmatch(x) and x in self.profiles}
        return dict(installed=bool(raw.get("installed")), configured=bool(raw.get("configured")),
                    status=str(raw.get("status") or ""), available=sorted(available),
                    needsRomFolder=bool(raw.get("needsRomFolder")),
                    hasArtworkFolder=bool(raw.get("hasArtworkFolder")),
                    detail=str(raw.get("detail") or "")[:160])

    def launch_id_for(self, file):
        p = Path(file)
        if p.parent == self.root and p.name in self.active_ids:
            return "retro:" + p.name
        return None

    def publish(self, status):
        from dgt.api import Dgt
        from uci.engine_provider import EngineProvider as provider
        previous = {}
        if self.menu is not None:
            for attr in ("menu_engine_index", "res_engine_index"):
                index = getattr(self.menu, attr, -1)
                if 0 <= index < len(provider.installed_engines):
                    previous[attr] = provider.installed_engines[index]["profile_id"]
        retro = []
        available = set(status["available"]) if status["installed"] and status["configured"] else set()
        for machine, data in self.profiles.items():
            if machine not in available:
                continue
            label, manufacturer, elo, lev = data
            file = self.root / machine
            names = self.display_names.get(machine, {})
            display = Dgt.DISPLAY_TEXT(web_text=escape(names.get("web") or label),
                                       large_text=names.get("large") or label[:11],
                                       medium_text=names.get("medium") or label[:8],
                                       small_text=names.get("small") or label[:6],
                                       wait=True, beep=False, maxtime=0, devs={"ser", "i2c", "web"})
            retro.append({"profile_id": "mame/"+machine, "file": str(file), "name": label,
                          "elo": elo, "manufacturer": manufacturer, "text": display,
                          "level_dict": {k: {"Analysis": "false", **v} for k, v in (lev or {"Default": {}}).items()}})
        if retro and len({entry["manufacturer"] for entry in retro}) > 1:
            for entry in retro:
                entry["manufacturer"] = entry["manufacturer"] or "Other"
        self.active_ids = available
        self.status = status
        provider.retro_engines = retro
        provider.installed_engines = provider.modern_engines + retro + provider.favorite_engines
        if previous:
            positions = {e["profile_id"]: index for index, e in enumerate(provider.installed_engines)}
            for attr, profile in previous.items():
                setattr(self.menu, attr, positions.get(profile, 0))
        provider._rebuild_profile_index()
        provider._refresh_starred_engines()

    def routes(self, app):
        from tornado import web
        retro = self
        class State(web.RequestHandler):
            def set_default_headers(self):
                self.set_header("Cache-Control", "no-store")
            async def get(self):
                if retro.lock is None:
                    retro.lock = asyncio.Lock()
                try:
                    async with retro.lock:
                        status = await retro.discovery.read_async(10)
                        if status != retro.status:
                            retro.publish(status)
                    self.write({"ok": True, **status, "count": len(retro.active_ids)})
                except Exception:
                    log.exception("Retro catalog discovery failed")
                    self.set_status(503)
                    self.write({"ok": False})
        app.add_handlers(r"127\.0\.0\.1", [(r"/android/retro", State)])


def install_artwork_lifecycle(MainLoop, retro):
    """Distinguish a registered Android profile, the user setting and real views."""
    def embedded(self, file):
        return bool(retro is not None and retro.launch_id_for(file))

    async def update(self, notify=False):
        if not embedded(self, self.state.engine_file):
            return
        engine = self.engine
        requested = self.state.dgtmenu.get_engine_rdisplay()
        self.state.artwork_in_use = bool(
            requested and engine.loaded_ok()
            and getattr(engine, "_android_retro_artwork_available", False)
        )
        if notify and requested and engine.loaded_ok() and not self.state.artwork_in_use:
            from dgt.api import Message
            from utilities import DisplayMsg
            await DisplayMsg.show(Message.SHOW_TEXT(text_string="NO_ARTWORK"))

    MainLoop.android_embedded_retro = embedded
    MainLoop.android_update_retro_artwork = update
    from android_retro_board import install as install_board_bridge
    install_board_bridge(MainLoop, retro)
