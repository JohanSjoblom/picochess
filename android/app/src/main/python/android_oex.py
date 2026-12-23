"""Authenticated Android-only bridge into the original EngineProvider catalogs."""
from android_messages import message, web_language
import asyncio
import hashlib
from html import escape
import json
import logging
from pathlib import Path
import re
import tempfile
import unicodedata
from android_levels import levels
from android_engine_view import overlay_level_value, overlay_levels

log = logging.getLogger(__name__)
ID = re.compile(r"oex:[a-zA-Z0-9._]{1,255}:lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\.so\Z")
ALIAS_PREFIX = "android-oex-"
CATEGORIES = ("modern", "special")
MAX_IMPORTS = 256


def alias_for(id):
    return ALIAS_PREFIX + hashlib.sha256(id.encode("ascii")).hexdigest()[:32]


def _provider_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def _clean_name(value):
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c if unicodedata.category(c) not in ("Cc", "Cf") else " "
                            for c in value[:160]).split())


def engine_display_names(id, package_label, uci_name=None):
    """Use a real engine name, keeping the opaque OEX identity unchanged."""
    binary = id.rsplit(":", 1)[-1]
    label, uci = _clean_name(package_label), _clean_name(uci_name)

    def usable(value):
        return value and value.casefold() != binary.casefold() and not value.casefold().endswith(".so")

    if not usable(label):
        label = uci if usable(uci) else re.sub(r"[_-]+", " ", binary[3:-3]).strip()
    label = label or "OEX engine"
    web = uci if len(label)>35 and usable(uci) and len(uci)<len(label) else label
    return label, web


class Imports:
    def __init__(self, base: Path, engine_dir: Path, launcher):
        self.filename = base / "oex-imported.json"
        self.caps_file = base / "oex-levels.json"
        self.view_book_file = base / "oex-ownbook.json"
        self.view_book_prefs = {}
        try:
            if self.view_book_file.stat().st_size <= 100_000:
                prefs = json.loads(self.view_book_file.read_text())
                if isinstance(prefs, dict):
                    self.view_book_prefs = {k:v for k,v in list(prefs.items())[:MAX_IMPORTS]
                                            if _provider_id(k) and type(v) is bool}
        except (OSError, ValueError):
            pass
        try:
            raw = json.loads(self.caps_file.read_text()) if self.caps_file.stat().st_size <= 100000 else {}
        except (OSError, ValueError):
            raw = {}
        self.caps = {k: v for k, v in raw.items() if isinstance(v, dict) and _provider_id(k)} if isinstance(raw, dict) else {}
        self.migration = None
        self.engine_dir = engine_dir
        self.launcher = launcher
        self.imports = self._load()
        self.discovered = {}
        self._viewer_levels = {}
        self.lock = None
        self.menu = None
        self.active_engine_file = lambda: ""
        self.engine_options = None
        self.retro = None

    def _load(self):
        try:
            if self.filename.stat().st_size > 100_000:
                raise ValueError("OEX import catalog too large")
            data = json.loads(self.filename.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("OEX catalog must be an object")
            return {k: v for k, v in list(data.items())[:MAX_IMPORTS]
                    if _provider_id(k) and v in CATEGORIES}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("OEX import list could not be read; ignoring it")
            return {}

    def _save(self, imports, target=None):
        target = self.filename if target is None else target
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.filename.parent,
                                        prefix=".oex-import-", delete=False) as f:
            saved = Path(f.name)
            try:
                json.dump(imports, f, ensure_ascii=True)
                f.write("\n")
                f.flush()
                saved.replace(target)
            except BaseException:
                saved.unlink(missing_ok=True)
                raise

    def scan(self):
        language = web_language.get()
        localized = getattr(self.launcher, "scanOexForLanguage", None)
        raw = json.loads(str(localized(language) if language is not None and localized else self.launcher.scanOex()))
        fresh = {}
        for record in raw if isinstance(raw, list) else ():
            if not isinstance(record, dict):
                continue
            id = record.get("id")
            if not _provider_id(id) or id in fresh:
                continue
            package = id.split(":", 2)[1]
            name = record.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            error = record.get("error")
            if error is not None and not isinstance(error, str):
                continue
            fresh[id] = {"id": id, "name": name[:90], "package": package,
                         "error": error, "category": self.imports.get(id, "")}
        # A package may have been uninstalled via Android Settings. Keep its
        # imported entry manageable until the user removes it from PicoChess.
        for id, category in self.imports.copy().items():
            if id not in fresh:
                label, _ = engine_display_names(id, "", self.caps.get(id, {}).get("uci_name"))
                fresh[id] = {"id": id, "name": label, "package": id.split(":", 2)[1],
                             "error": message(self.launcher, "Package no longer installed", "Paket nicht mehr installiert"),
                             "category": category, "missing": True}
        self.discovered = fresh
        return sorted(fresh.values(), key=lambda item: (item["error"] is not None,
                                                       item["name"].casefold(), item["id"]))

    def launch_id_for(self, path):
        # The path in original engine metadata is an opaque local profile alias,
        # not a guessed executable extracted to writable storage.
        path = Path(path)
        if path.parent != self.engine_dir or not path.name.startswith(ALIAS_PREFIX):
            return None
        return next((id for id in self.imports if alias_for(id) == path.name), None)

    def preferred_engine(self, config, stockfish_path):
        selected = Path(str(config.get("engine", ""))).name
        for id in self.imports:
            if alias_for(id) == selected:
                entry = self.discovered.get(id)
                if entry and not entry["error"]:
                    return self.engine_dir / selected
                log.warning("Previously selected OEX package is absent or not runnable; starting built-in Stockfish")
        return stockfish_path

    def overlay_for(self, id, level="Default"):
        if id not in self._viewer_levels:
            read_config = getattr(self.launcher, "viewerLevelConfig", None)
            self._viewer_levels[id] = overlay_levels(read_config(id)) if read_config else {}
        return overlay_level_value(self._viewer_levels[id], level)

    def effective_levels(self, id, caps):
        generated = levels(caps)
        for level, options in generated.items():
            value = self.overlay_for(id, level)
            if value is not None:
                options["Overlay"] = value
        return generated

    def entry(self, id):
        from dgt.api import Dgt
        found = self.discovered.get(id)
        if not found or found["error"]:
            return None
        caps = self.caps.get(id, {})
        label, web = engine_display_names(id, found["name"], caps.get("uci_name"))
        profile = alias_for(id)
        display = Dgt.DISPLAY_TEXT(web_text=escape(web), large_text=web[:11], medium_text=web[:8],
                                   small_text=web[:6], wait=True, beep=False, maxtime=0,
                                   devs={"ser", "i2c", "web"})
        return {"profile_id": profile, "file": str(self.engine_dir / profile), "name": label,
                "elo": "", "manufacturer": "", "level_dict": self.effective_levels(id, caps), "text": display}

    @staticmethod
    def _index_catalogs(provider):
        return {
            "menu_engine_index": provider.installed_engines,
            "res_engine_index": provider.installed_engines,
            "menu_modern_engine_index": provider.modern_engines,
            "menu_retro_engine_index": provider.retro_engines,
            "menu_fav_engine_index": provider.favorite_engines,
        }

    def _selection(self, provider):
        previous = {}
        if self.menu is not None:
            for attr, catalog in self._index_catalogs(provider).items():
                index = getattr(self.menu, attr, -1)
                if 0 <= index < len(catalog):
                    previous[attr] = catalog[index]["profile_id"]
        return previous

    def _reindex(self, provider, previous):
        from dgt.menu import MenuState
        provider.installed_engines = provider.modern_engines + provider.retro_engines + provider.favorite_engines
        provider._rebuild_profile_index()
        provider.set_starred_ids(provider.starred_profile_ids)
        if self.menu is None:
            return
        for attr, catalog in self._index_catalogs(provider).items():
            positions = {e["profile_id"]: index for index, e in enumerate(catalog)}
            profile = previous.get(attr)
            if profile is not None:
                setattr(self.menu, attr, positions.get(profile, 0))
            elif not catalog or not 0 <= getattr(self.menu, attr, 0) < len(catalog):
                setattr(self.menu, attr, 0)
        # Keep the physical clock's per-category cursors and manufacturer
        # indexes valid. Never select a different engine as a side effect.
        for category, prefix in (("modern", "MODERN"), ("retro", "RETRO"), ("fav", "FAV")):
            attr = "menu_" + category + "_engine_index"
            catalog = self._index_catalogs(provider)[attr]
            if previous.get(attr) not in {e["profile_id"] for e in catalog}:
                setattr(self.menu, "menu_" + category + "_engine_level", 0)
                states = tuple(getattr(MenuState, "ENG_" + prefix + suffix)
                               for suffix in ("_MANUFACTURER", "_NAME", "_NAME_LEVEL"))
                if self.menu.state in states:
                    self.menu.state = getattr(MenuState, "ENG_" + prefix)
            self.menu._sync_engine_group_selection(category)
        self.menu.sync_starred_engines()

    def publish(self, id):
        from uci.engine_provider import EngineProvider as provider
        entry = self.entry(id)
        if entry is None or entry["profile_id"] in provider.profiles_by_id:
            return
        previous = self._selection(provider)
        target = provider.modern_engines if self.imports[id] == "modern" else provider.favorite_engines
        target.append(entry)
        self._reindex(provider, previous)

    def _is_current(self, id):
        profile = alias_for(id)
        if Path(str(self.active_engine_file() or "")).name == profile:
            return True
        # A clock selection may already be committed but still be starting.
        if self.menu is not None:
            try:
                return self.menu.get_engine().get("profile_id") == profile
            except (IndexError, AttributeError):
                pass
        return False

    async def manage(self, id, action, category=None):
        """Move/remove only the PicoChess import, never the Android APK."""
        if not _provider_id(id) or action not in ("move", "remove") or (
                action == "move" and category not in CATEGORIES):
            raise ValueError(message(self.launcher, "Invalid OEX request", "Ungültige OEX-Anfrage."))
        if self.lock is None:
            self.lock = asyncio.Lock()
        async with self.lock:
            if id not in self.imports:
                raise ValueError(message(self.launcher, "OEX engine is not imported.", "OEX-Engine ist nicht importiert."))
            if action == "move" and self.imports[id] == category:
                return category
            from uci.engine_provider import EngineProvider as provider
            import server
            # Reuse the original favorites write lock, so removing an import
            # can't race a star/unstar operation in another web tab.
            async with server._favorite_save_lock:
                if action == "remove" and self._is_current(id):
                    raise ValueError(message(self.launcher, "Select another opponent before removing this engine.",
                                             "Wähle zuerst eine andere Gegner-Engine."))
                profile = alias_for(id)
                previous = self._selection(provider)
                entry = provider.profiles_by_id.get(profile)
                latest = dict(self.imports)
                if action == "move":
                    latest[id] = category
                else:
                    del latest[id]
                self._save(latest)
                if action == "remove":
                    try:
                        saved_stars = server._save_engine_favorite(profile, False)
                    except Exception:
                        self._save(self.imports)
                        raise
                    provider.starred_profile_ids = saved_stars
                self.imports = latest
                for catalog in (provider.modern_engines, provider.favorite_engines):
                    catalog[:] = [e for e in catalog if e["profile_id"] != profile]
                if action == "move":
                    if entry is None:
                        entry = self.entry(id)
                    if entry is not None:
                        target = provider.modern_engines if category == "modern" else provider.favorite_engines
                        target.append(entry)
                if id in self.discovered:
                    self.discovered[id]["category"] = latest.get(id, "")
                self._reindex(provider, previous)
                return latest.get(id, "")

    def install_provider(self):
        from uci.engine_provider import EngineProvider as provider
        from uci.read import read_engine_ini
        from dgt.menu import DgtMenu
        original = provider.init

        def guard(name, catalog, back):
            fn = getattr(DgtMenu, name)
            def checked(menu):
                if not getattr(provider, catalog):
                    getattr(menu, back)()
                    return menu.dgttranslate.text("B10_nofunction")
                return fn(menu)
            setattr(DgtMenu, name, checked)

        # The physical-clock-compatible virtual menu also reaches these methods
        # through browser clock button presses. Prevent entry into states whose
        # original level/navigation handlers assume the catalog has >= 1 row.
        for name in ("enter_eng_retro_name_menu", "enter_eng_retro_manufacturer_menu",
                     "enter_retro_eng_name_level_menu"):
            guard(name, "retro_engines", "enter_retro_eng_menu")
        for name in ("enter_eng_fav_name_menu", "enter_eng_fav_manufacturer_menu",
                     "enter_fav_eng_name_level_menu"):
            guard(name, "favorite_engines", "enter_fav_eng_menu")

        def init(cls, engine_menu_sort="file", engine_favorites=None):
            original(engine_menu_sort, engine_favorites)
            # Original provider uses Modern as fallback when no retro/special files
            # exist. For Android, don't let an OEX import appear through such aliases.
            cls.modern_engines = list(cls.modern_engines)
            cls.retro_engines = read_engine_ini(filename="retro.ini")
            cls.favorite_engines = read_engine_ini(filename="favorites.ini")
            cls.installed_engines = cls.modern_engines + cls.retro_engines + cls.favorite_engines
            cls._rebuild_profile_index()
            for id in self.imports:
                self.publish(id)
            if self.retro is not None:
                self.retro.publish(self.retro.status)
            cls.set_starred_ids(engine_favorites)

        provider.init = classmethod(init)

    async def scan_bounded(self):
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.scan), 5)
        except TimeoutError as exc:
            raise TimeoutError(message(self.launcher, 'Android did not return the installed OEX list within 5 seconds.', 'Android hat die Liste installierter OEX-Engines nicht innerhalb von 5 Sekunden geliefert.')) from exc

    async def add(self, id, category):
        if not _provider_id(id) or category not in CATEGORIES:
            raise ValueError(message(self.launcher, 'Invalid OEX package or engine category', 'Ungültiges OEX-Paket oder ungültige Engine-Kategorie.'))
        if self.lock is None:
            self.lock = asyncio.Lock()
        if self.lock.locked():
            raise ValueError(message(self.launcher, 'An OEX import is still running. Please try again in a moment.', 'Ein OEX-Import läuft bereits. Bitte versuche es gleich erneut.'))
        async with self.lock:
            if id in self.imports:
                return self.imports[id]
            if len(self.imports) >= MAX_IMPORTS:
                raise ValueError(message(self.launcher, 'OEX import limit reached', 'Die maximale Zahl importierter OEX-Engines ist erreicht.'))
            entry = self.discovered.get(id)
            if not entry or entry["error"]:
                raise ValueError(message(self.launcher, 'OEX package unavailable. Reopen the installed-engine list.', 'Das OEX-Paket ist nicht verfügbar. Öffne die Liste installierter Engines erneut.'))
            from android_uci import probe_oex
            self.record_caps(id, await probe_oex(self.launcher, id))
            latest = dict(self.imports)
            latest[id] = category
            self._save(latest)
            self.imports = latest
            self.publish(id)
            if self.engine_options is not None:
                self.engine_options.publish_saved()
            return category

    def record_caps(self, id, caps):
        latest = dict(self.caps)
        latest[id] = caps
        self._save(latest, self.caps_file)
        self.caps = latest
        from uci.engine_provider import EngineProvider
        existing = EngineProvider.profiles_by_id.get(alias_for(id))
        if existing is not None:
            generated = self.effective_levels(id, caps)
            if self.engine_options is not None:
                from android_custom_levels import MARKER
                for name, opts in existing["level_dict"].items():
                    if name not in generated and isinstance(opts, dict) and set(opts) == {MARKER}:
                        generated[name] = opts
            existing["level_dict"] = generated
            refreshed = self.entry(id)
            if refreshed is not None:
                existing["name"], existing["text"] = refreshed["name"], refreshed["text"]

    async def migrate(self):
        from android_uci import probe_oex
        for id in self.imports.copy():
            entry = self.discovered.get(id)
            if id in self.caps or not entry or entry["error"]:
                continue
            try:
                self.record_caps(id, await probe_oex(self.launcher, id))
            except Exception:
                log.warning("Existing OEX profile retained with Default level: %s", id)

    def start_migration(self):
        if self.migration is None:
            self.migration = asyncio.create_task(self.migrate())

    def routes(self, app):
        from tornado import web
        from android_uci import OexProbeError
        imports = self

        class OexHandler(web.RequestHandler):
            def prepare(self):
                lang = getattr(getattr(imports.menu, "dgttranslate", None), "language", "en")
                self.language_token = web_language.set("de" if lang == "de" else "en")
            def on_finish(self):
                if hasattr(self, "language_token"):
                    web_language.reset(self.language_token)
            def api_error(self, code, error):
                self.set_status(code)
                self.write({"ok": False, "error": error})
            def set_default_headers(self):
                self.set_header("Cache-Control", "no-store")
            async def get(self):
                try:
                    self.write({"ok": True, "engines": await imports.scan_bounded()})
                except TimeoutError as exc:
                    self.api_error(503, str(exc))
                except Exception:
                    log.exception("OEX discovery failed")
                    self.api_error(503, message(imports.launcher, 'Android OEX discovery unavailable', 'Installierte OEX-Engines konnten nicht ermittelt werden.'))
            async def post(self):
                content_type = self.request.headers.get("Content-Type", "").split(";", 1)[0].strip()
                if content_type != "application/json" or len(self.request.body) > 1024:
                    self.api_error(400, message(imports.launcher, 'Invalid OEX request', 'Ungültige OEX-Anfrage.'))
                    return
                try:
                    data = json.loads(self.request.body)
                    if not isinstance(data, dict):
                        raise ValueError(message(imports.launcher, 'Invalid OEX request', 'Ungültige OEX-Anfrage.'))
                    action = data.get("action", "add")
                    if action == "add":
                        category = await imports.add(data.get("id"), data.get("category"))
                    else:
                        category = await imports.manage(data.get("id"), action, data.get("category"))
                    self.write({"ok": True, "category": category})
                except (json.JSONDecodeError, UnicodeError):
                    self.api_error(400, message(imports.launcher, "Invalid OEX request.", "Ungültige OEX-Anfrage."))
                except ValueError as exc:
                    self.api_error(400, str(exc))
                except OexProbeError as exc:
                    log.exception("OEX import probe failed")
                    self.api_error(422, str(exc))
                except Exception:
                    log.exception("OEX import: UCI start/handshake or storage failed")
                    self.api_error(422, message(imports.launcher, 'Could not save the OEX engine list or start the engine.', 'Die OEX-Engine-Liste konnte nicht gespeichert oder die Engine nicht gestartet werden.'))
        app.add_handlers(r"127\.0\.0\.1", [(r"/android/oex", OexHandler)])
