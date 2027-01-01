"""Authenticated Android-only bridge into the original EngineProvider catalogs."""
from android_messages import message, web_language
import asyncio
import hashlib
from html import escape
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from android_levels import levels
from android_engine_view import overlay_level_value, overlay_levels, artwork_levels, explicit_graphics, ARTWORK_MARKER

log = logging.getLogger(__name__)
ID = re.compile(r"oex:[a-zA-Z0-9._]{1,255}:lib[A-Za-z0-9_][A-Za-z0-9_.+-]{0,117}\.so\Z")
ALIAS_PREFIX = "android-oex-"
CATEGORIES = ("modern", "special")
MAX_IMPORTS = 256
MAX_CAP_BYTES = 16 * 1024 * 1024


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
    # Cosmetic legacy display labels. No trust, execution, or identity change.
    from provider_presets import legacy_display_label
    label = legacy_display_label(binary,label)

    def usable(value):
        return value and value.casefold() != binary.casefold() and not value.casefold().endswith(".so")

    if not usable(label):
        label = uci if usable(uci) else re.sub(r"[_-]+", " ", binary[3:-3]).strip()
    label = label or "OEX engine"
    web = uci if len(label)>35 and usable(uci) and len(uci)<len(label) else label
    return label, web


class Imports:
    def __init__(self, base: Path, engine_dir: Path, launcher):
        from android_custom_levels import CustomLevels
        self.provider_custom_store = CustomLevels(base)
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
            raw = json.loads(self.caps_file.read_text()) if self.caps_file.stat().st_size <= MAX_CAP_BYTES else {}
        except (OSError, ValueError):
            raw = {}
        self.caps = {k: v for k, v in raw.items() if isinstance(v, dict) and _provider_id(k)} if isinstance(raw, dict) else {}
        self.migration = None
        self.engine_dir = engine_dir
        self.launcher = launcher
        self.imports = self._load()
        self.caps={key:value for key,value in self.caps.items() if key in self.imports}
        from android_launch import ReadOnlyDiscovery
        self.discovery=ReadOnlyDiscovery(self.read_scan)
        self.viewer_discovery=ReadOnlyDiscovery(self.read_viewer_configs)
        self.viewer_refresh_discovery=ReadOnlyDiscovery()
        self.catalog_revision_discovery=ReadOnlyDiscovery()
        self.board_shortcuts = {}
        self._normalize_historical_categories(base)
        self._canonicalize_auto_board_shortcuts(base)
        self.discovered = {}
        self._viewer_levels = {}
        self._viewer_artwork_levels = {}
        self.lock = None
        self.menu = None
        self.active_engine_file = lambda: ""
        self.engine_options = None
        self.retro = None
        self.dos = None
        self.pgn = None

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
                os.fsync(f.fileno())
                saved.replace(target)
                directory=os.open(str(target.parent),os.O_RDONLY)
                try:os.fsync(directory)
                finally:os.close(directory)
            except BaseException:
                saved.unlink(missing_ok=True)
                raise

    def _normalize_historical_categories(self, base):
        """One verified migration; preserve the pre-existing physical A–H
        identities if the old Giraffe row occupied one of these slots."""
        marker=base / "oex-group-hierarchy-v2.json"
        from provider_presets import _GIRAFFE_RECLASS, legacy_giraffe_reclassification
        ident,_=_GIRAFFE_RECLASS
        try:
            if marker.exists():
                saved=json.loads(marker.read_text())
                raw=saved.get("board_shortcuts",{})
                if isinstance(raw,dict):
                    self.board_shortcuts={int(k):v for k,v in raw.items() if isinstance(k,str) and k in "01234567" and len(k)==1 and isinstance(v,str) and 0<len(v)<=256}
                if not saved.get("pending",False):return
            if self.imports.get(ident)=="modern":
                from android_launch import bounded_discovery
                verified=bounded_discovery(lambda:legacy_giraffe_reclassification(self.launcher,self.imports))
                if verified is None:return
                if not self.board_shortcuts:
                    import configparser
                    cfg=configparser.ConfigParser(interpolation=None);cfg.read(self.engine_dir/"engines.ini",encoding="utf-8")
                    previous=list(cfg.sections())+[alias_for(k) for k,v in self.imports.items() if v=="modern"]
                    gid=alias_for(verified)
                    if gid in previous[:8]:self.board_shortcuts={i:pid for i,pid in enumerate(previous[:8])}
                # Journal the identities before changing the import category.
                self._save({"schema":2,"board_shortcuts":self.board_shortcuts,"pending":True},marker)
                latest=dict(self.imports);latest[verified]="special"
                self._save(latest);self.imports=latest
            self._save({"schema":2,"board_shortcuts":self.board_shortcuts},marker)
        except Exception:
            log.warning("OEX historical group migration deferred")

    def _canonicalize_auto_board_shortcuts(self, base):
        """Retire only a provable automatic v2 Giraffe migration, no user edits.
        Keep old journal byte-for-byte; v3 is a reversible activation marker.
        Do not switch until all new canonical OEX identities are imported and
        their current same-signer metadata hashes independently match.
        """
        if not self.board_shortcuts:return
        from provider_presets import STANDARD_ENGINES, _STANDARD_TRUSTED, _GIRAFFE_RECLASS, signed_manifest, legacy_slot_fallback
        legacy=base / "oex-group-hierarchy-v2.json"
        marker=base / "oex-standard-shortcuts-v3.json"
        try:
            raw=legacy.read_bytes()
            saved=json.loads(raw)
            if saved.get("schema")!=2 or saved.get("pending",False):return
            old={str(i):pid for i,pid in self.board_shortcuts.items()}
            if saved.get("board_shortcuts")!=old or len(old)!=8:return
            digest=hashlib.sha256(raw).hexdigest()
            # Exact original v2 implementation had only the two built-in
            # Stockfish rows, then insertion-order modern imports; it moved
            # Giraffe to Special but intentionally kept its insertion order.
            historical=["a-stockf","a-stockf16c"]+[alias_for(k) for k,v in self.imports.items() if v=="modern" or k==_GIRAFFE_RECLASS[0]]
            canonical={str(i):ident if not ident.startswith("oex:") else alias_for(ident) for i,ident in enumerate(STANDARD_ENGINES.values())}
            recorded_marker={"schema":3,"legacy_sha256":digest,"previous":old,"canonical":canonical}
            if marker.exists():
                # Accept the exact prior automatic C=Patricia marker as well.
                # The saved original v2 journal, previous map and digest must match.
                prior_canonical=dict(canonical)
                for slot in prior_canonical:
                    rule=legacy_slot_fallback(slot)
                    if rule:prior_canonical[slot]=alias_for(rule["fallback"])
                prior={**recorded_marker, "canonical":prior_canonical}
                if json.loads(marker.read_text()) in (recorded_marker,prior):
                    self.board_shortcuts={}
                return
            if old!={str(i):pid for i,pid in enumerate(historical[:8])}:return
            if alias_for(_GIRAFFE_RECLASS[0]) not in old.values():return
            from android_launch import bounded_discovery
            def verified_current_slots():
                for ident in STANDARD_ENGINES.values():
                    if not ident.startswith("oex:"):continue
                    if self.imports.get(ident)!="modern":return False
                    manifest=signed_manifest(self.launcher,ident)
                    if manifest is None or (ident,hashlib.sha256(manifest.encode("utf-8")).hexdigest()) not in _STANDARD_TRUSTED:return False
                return True
            if not bounded_discovery(verified_current_slots):return
            self._save(recorded_marker,marker)
            self.board_shortcuts={}
        except (OSError,ValueError,TypeError,AttributeError,TimeoutError):
            log.warning("Canonical A–H migration deferred; saved shortcuts retained")

    def read_scan(self):
        language = web_language.get()
        localized = getattr(self.launcher, "scanOexForLanguage", None)
        return json.loads(str(localized(language) if language is not None and localized else self.launcher.scanOex()))

    def scan(self):
        return self.apply_scan(self.read_scan())

    def apply_scan(self,raw):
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
            display_name, _ = engine_display_names(id, name, self.caps.get(id, {}).get("uci_name"))
            fresh[id] = {"id": id, "name": display_name[:90], "package": package,
                         "error": error, "category": self.imports.get(id, ""),
                         "presetErrors": self.caps.get(id,{}).get("provider_errors",{})}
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

    def _read_viewer_config(self,id):
        read=getattr(self.launcher,"viewerLevelConfig",None)
        try:
            raw=read(id) if read else None
            return overlay_levels(raw),artwork_levels(raw)
        except Exception:
            return {},{}

    def read_viewer_configs(self):
        return {ident:self._read_viewer_config(ident) for ident,row in self.discovered.copy().items()
                if not row.get("error") and ident in self.imports}

    def apply_viewer_configs(self,configs):
        for ident,(overlay,artwork) in configs.items():
            self._viewer_levels[ident]=overlay
            self._viewer_artwork_levels[ident]=artwork

    async def refresh_viewer_config(self,id):
        try:
            result=await self.viewer_refresh_discovery.read_async(5,key=id,call=lambda:self._read_viewer_config(id))
            if id in self.imports or id in self.discovered:self.apply_viewer_configs({id:result})
        except TimeoutError:log.warning("Optional viewer metadata unavailable for %s",id)

    def overlay_for(self, id, level="Default"):
        return overlay_level_value(self._viewer_levels.get(id,{}), level)

    def artwork_for(self, id, level="Default"):
        options=overlay_level_value(self._viewer_artwork_levels.get(id,{}),level) or {}
        return explicit_graphics(options)

    def effective_levels(self, id, caps):
        generated = levels(caps)
        from provider_presets import PROVIDER_MARKER, MAX_PROVIDER_LEVELS, replace_generated_levels
        from android_custom_levels import _namekey, _canonical_name
        try:
            reserved = self.provider_custom_store.reserved_custom_names(alias_for(id))
            taken = {_namekey(n) for n in reserved} | {"default"}
            raw = caps.get("provider_levels", ())
            if replace_generated_levels(id,caps):
                generated={}
            for name in raw[:MAX_PROVIDER_LEVELS] if isinstance(raw, (tuple,list)) else ():
                if isinstance(name,str) and _canonical_name(name) == name and _namekey(name) not in taken:
                    # Exact provider presets supersede only generic generated alternatives.
                    for old_name in tuple(generated):
                        if _namekey(old_name) == _namekey(name):
                            generated.pop(old_name)
                    generated[name] = {PROVIDER_MARKER: name}
                    taken.add(_namekey(name))
        except Exception:
            log.info("Provider preset catalogue unavailable")
        for level, options in generated.items():
            if PROVIDER_MARKER in options:
                continue

            value = self.overlay_for(id, level)
            if value is not None:
                options["Overlay"] = value
            graphics = self.artwork_for(id, level)
            if graphics is not None:
                options[ARTWORK_MARKER] = "true" if graphics else "false"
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
        from provider_presets import group_for_catalog
        group = group_for_catalog(self.imports.get(id), id, caps)
        return {"profile_id": profile, "file": str(self.engine_dir / profile), "name": label,
                "elo": "", "manufacturer": group, "level_dict": self.effective_levels(id, caps), "text": display}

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
        # Keep the actual catalog indexes: the original A–H board shortcuts
        # map through installed_engines, not the presentation order.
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
                    if id in self.caps:
                        remaining = {key:value for key,value in self.caps.items() if key != id}
                        try:
                            self._save(remaining,self.caps_file)
                            self.caps=remaining
                        except OSError:
                            log.exception("Removed OEX capability cache could not be pruned")
                self.imports = latest
                for catalog in (provider.modern_engines, provider.favorite_engines):
                    catalog[:] = [e for e in catalog if e["profile_id"] != profile]
                if action == "move":
                    refreshed = self.entry(id)
                    if entry is None:
                        entry = refreshed
                    elif refreshed is not None:
                        entry["manufacturer"] = refreshed["manufacturer"]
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
        original_groups = provider.get_engine_groups

        def presentation_groups(cls, catalog):
            # Original core already uses these index lists in both DGT and
            # web menus. Never reorder the underlying catalog rows.
            groups = original_groups(catalog)
            if cls.engine_menu_sort == "manufacturer":
                return groups  # explicit user request, original alphabetical mode
            from provider_presets import GROUP_ORDER, MODERN_GROUP_ORDER, STANDARD_ENGINES, canonical_group
            order = (MODERN_GROUP_ORDER if catalog is cls.modern_engines else
                     GROUP_ORDER if catalog is cls.favorite_engines else None)
            if order is not None:
                # Special display alias maps back to its stable canonical order.
                def order_key(g):
                    value=canonical_group(g["manufacturer"]) if catalog is cls.favorite_engines else g["manufacturer"]
                    return order.index(value) if value in order else len(order)
                groups.sort(key=order_key)
                if catalog is cls.modern_engines:
                    exact=[ident if not ident.startswith("oex:") else alias_for(ident) for ident in STANDARD_ENGINES.values()]
                    for g in groups:
                        if g["manufacturer"] == MODERN_GROUP_ORDER[0]:
                            g["engine_indexes"].sort(key=lambda i: exact.index(catalog[i]["profile_id"]) if catalog[i]["profile_id"] in exact else len(exact))
            elif catalog is cls.retro_engines:
                groups.sort(key=lambda g: g["manufacturer"].casefold())
                for g in groups:
                    g["engine_indexes"].sort(key=lambda i: (str(catalog[i].get("name","")).casefold(), i))
            return groups

        provider.get_engine_groups = classmethod(presentation_groups)

        # Only existing installations with a sanctioned migration need this
        # board shortcut alias. The ordinary GUI/engine-ready setter must
        # continue to take the real current catalog index unchanged.
        from provider_presets import STANDARD_ENGINES, legacy_slot_fallback, _STANDARD_TRUSTED
        canonical_shortcuts={i:ident if not ident.startswith("oex:") else alias_for(ident) for i,ident in enumerate(STANDARD_ENGINES.values())}
        # Never overwrite pre-existing shortcut journal: existing installations explicitly retain their prior map.
        if self.board_shortcuts or canonical_shortcuts:
            from contextvars import ContextVar
            from dgt.display import DgtDisplay
            from dgt.util import flip_board_fen
            mapping=tuple("rnbqkbnr/pppppppp/"+(str(i) if i else "")+"q"+(str(7-i) if i<7 else "")+"/8/8/8/PPPPPPPP/RNBQKBNR" for i in range(8))
            slot_context=ContextVar("android_board_shortcut_slot",default=None)
            original_fen=DgtDisplay._process_fen
            original_index=DgtMenu.set_engine_index
            async def process_fen(display, message):
                fen=message.fen
                if message.raw and display.dgtmenu.get_flip_board():fen=flip_board_fen(fen)
                slot=mapping.index(fen) if fen in mapping else None
                token=slot_context.set(slot)
                try:return await original_fen(display,message)
                finally:slot_context.reset(token)
            def set_engine_index(menu,index):
                slot=slot_context.get()
                if slot is not None and index==slot:
                    slot_context.set(None)  # consume only this exact queen gesture
                    pid=(self.board_shortcuts or canonical_shortcuts).get(slot)
                    fallback=legacy_slot_fallback(slot)
                    if not self.board_shortcuts and fallback:
                        required=fallback["provider"]
                        if (self.imports.get(required)!="modern" or
                                (fallback.get("require_standard_hash") and (required,self.caps.get(required,{}).get("provider_hash")) not in _STANDARD_TRUSTED) or
                                not any(e.get("profile_id")==pid for e in provider.installed_engines)):
                            pid=alias_for(fallback["fallback"])
                    if pid:
                        target=next((i for i,e in enumerate(provider.installed_engines) if e.get("profile_id")==pid),None)
                        if target is None:raise IndexError("preserved board shortcut unavailable")
                        index=target
                return original_index(menu,index)
            DgtDisplay._process_fen=process_fen
            DgtMenu.set_engine_index=set_engine_index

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
            from provider_presets import display_special_group
            # INI remains unchanged. Alias only the in-memory presentation row.
            for entry in cls.favorite_engines:
                if "manufacturer" in entry:entry["manufacturer"]=display_special_group(entry["manufacturer"])
            cls.installed_engines = cls.modern_engines + cls.retro_engines + cls.favorite_engines
            cls._rebuild_profile_index()
            for id in self.imports:
                self.publish(id)
            if self.retro is not None:
                self.retro.publish(self.retro.status)
            if self.dos is not None:
                self.dos.publish(self)
            if self.pgn is not None:
                self.pgn.publish(self)
            cls.set_starred_ids(engine_favorites)

        provider.init = classmethod(init)

    async def scan_bounded(self):
        try:
            raw=await self.discovery.read_async(5,key=web_language.get())
            result=self.apply_scan(raw)
            try:self.apply_viewer_configs(await self.viewer_discovery.read_async(5))
            except TimeoutError:log.warning("Optional viewer metadata discovery deferred")
            for ident in self.imports:
                self.publish(ident)
                self._refresh_profile(ident,self.caps.get(ident,{}))
            return result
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
            probed=await probe_oex(self.launcher,id)
            await self.refresh_viewer_config(id)
            self.record_caps(id,probed)
            latest = dict(self.imports)
            latest[id] = category
            self._save(latest)
            self.imports = latest
            self.publish(id)
            if self.engine_options is not None:
                self.engine_options.publish_saved()
            return category

    def record_caps(self, id, caps):
        latest = {key:value for key,value in self.caps.items() if key in self.imports}
        latest[id] = caps
        if caps.get("provider_errors"):
            log.warning("Rejected signed engine presets for %s: %s",id,caps["provider_errors"])
        if len(json.dumps(latest,ensure_ascii=True).encode("utf-8"))+1 > MAX_CAP_BYTES:
            raise ValueError("OEX capability cache exceeds storage limit")
        self._save(latest, self.caps_file)
        self.caps = latest
        self._refresh_profile(id,caps)

    def _refresh_profile(self,id,caps):
        from uci.engine_provider import EngineProvider
        existing = EngineProvider.profiles_by_id.get(alias_for(id))
        if existing is not None:
            generated = self.effective_levels(id, caps)
            if self.engine_options is not None:
                from android_custom_levels import MARKER
                for name, opts in existing["level_dict"].items():
                    if name not in generated and isinstance(opts, dict) and set(opts) == {MARKER}:
                        generated[name] = opts
            # Preserve the selected level by its name when freshly discovered
            # provider presets change the sorted catalogue; never restart a game.
            self.provider_custom_store._publish(existing, generated, menu=self.menu, provider=EngineProvider)
            refreshed = self.entry(id)
            if refreshed is not None:
                existing["name"], existing["text"] = refreshed["name"], refreshed["text"]
                if existing.get("manufacturer","") != refreshed["manufacturer"]:
                    previous = self._selection(EngineProvider)
                    existing["manufacturer"] = refreshed["manufacturer"]
                    self._reindex(EngineProvider, previous)
            if self.engine_options is not None:
                self.engine_options.publish_saved()

    async def migrate(self):
        from android_uci import probe_oex
        from provider_presets import provider_catalog_changed
        for id in self.imports.copy():
            entry = self.discovered.get(id)
            if not entry or entry["error"]:
                continue
            try:
                if id in self.caps:
                    cached=self.caps[id]
                    changed=await self.catalog_revision_discovery.read_async(
                        5,key=id,call=lambda ident=id,record=cached:provider_catalog_changed(self.launcher,ident,record))
                    if not changed:continue
                # Upgrade/repack with new signed metadata also refreshes old
                # imported records; do not require removal or re-import.
                refreshed = await probe_oex(self.launcher, id)
                if id in self.imports:
                    await self.refresh_viewer_config(id)
                    if id in self.imports:self.record_caps(id, refreshed)
            except Exception:
                # A stale provider marker can never launch (hash and live
                # schema are verified), retain existing generated/user levels.
                log.warning("Existing OEX profile retained after refresh failure: %s", id)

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
                    errors=imports.caps.get(data.get("id"),{}).get("provider_errors",{})
                    self.write({"ok": True, "category": category, "presetErrors":errors})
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
