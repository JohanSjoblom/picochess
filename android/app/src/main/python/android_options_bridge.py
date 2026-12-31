"""Connect the Android custom preset library to the original engine catalog."""
import asyncio
import logging
from pathlib import Path

from android_custom_levels import CustomLevels, EngineSchema, LevelError, MARKER, probe_engine, register_routes

log = logging.getLogger(__name__)


class EngineOptionsBridge:
    def __init__(self, base, launcher, stockfish, imports, *, classic=None):
        self.launcher = launcher
        self.stockfish = Path(stockfish).resolve()
        self.classic = Path(classic).resolve() if classic else None
        self.imports = imports
        self.store = CustomLevels(base)

    @staticmethod
    def _provider():
        from uci.engine_provider import EngineProvider
        return EngineProvider

    def lookup(self, profile):
        return self._provider().profiles_by_id.get(profile)

    def engine_id(self, file):
        path = Path(file).resolve()
        if path == self.stockfish:
            return ("a-stockf", "stockfish")
        if self.classic is not None and path == self.classic:
            return ("a-stockf16c", "stockfish-classic")
        id = self.imports.launch_id_for(path)
        if id:
            return (path.name, id)
        raise LevelError("engine_unavailable")

    def _legacy_revision(self, id, revision):
        # The previous revision can prove migration ONLY for the same installed
        # source as the authenticated, freshly probed process.
        legacy = getattr(self.launcher, "legacyEngineRevision", None)
        if legacy is None or id in ("stockfish", "stockfish-classic"):
            return None
        try:
            if str(self.launcher.engineRevision(id)) != revision:
                return None
            result = legacy(id)
            if str(self.launcher.engineRevision(id)) != revision:
                return None
            return str(result) if result is not None else None
        except Exception:
            log.info("Could not check the old Android engine revision", exc_info=True)
            return None

    async def _migrate(self, id, schema):
        try:
            legacy = await asyncio.wait_for(asyncio.to_thread(self._legacy_revision, id, schema.revision), 5)
            self.store.migrate_legacy(schema, legacy)
        except (LevelError, TimeoutError):
            # Leave the original store alone. Existing valid content signatures are
            # unaffected; an old unmatched record remains editable and unapplied.
            log.info("Could not migrate an old Android engine level", exc_info=True)

    async def fetch_schema(self, entry):
        profile, id = self.engine_id(entry["file"])
        if profile != entry["profile_id"]:
            raise LevelError("engine_unavailable")
        revision_for = lambda: str(self.launcher.engineRevision(id))
        if id in ("stockfish", "stockfish-classic"):
            native = self.stockfish if id == "stockfish" else self.classic
            return await probe_engine(self.launcher, profile, revision_for, stockfish_path=native)
        schema = await probe_engine(self.launcher, profile, revision_for, oex_id=id)
        await self._migrate(id, schema)
        return schema

    def publish_saved(self):
        try:
            profiles = self.store.profile_ids()
        except LevelError:
            log.exception("Could not read saved Android engine profiles")
            return
        for profile in profiles:
            entry = self.lookup(profile)
            if entry is None:
                continue
            try:
                entry_profile, id = self.engine_id(entry["file"])
                if profile == entry_profile:
                    revision = str(self.launcher.engineRevision(id))
                    self.store.publish_saved(entry, revision, legacy_revision=self._legacy_revision(id, revision))
            except Exception:
                # A profile with a missing or replaced engine is never published.
                log.info("Could not restore a saved Android engine profile", exc_info=True)

    def language(self):
        menu = self.imports.menu
        lang = getattr(getattr(menu, "dgttranslate", None), "language", "en")
        return "de" if str(lang).lower().startswith("de") else "en"

    def routes(self, app):
        register_routes(app, self.store, self.lookup, self.fetch_schema,
                        menu_for=lambda: self.imports.menu, provider=self._provider(),
                        language_for=self.language)

    def install(self, engine_type):
        provider = self._provider()
        init = provider.init
        def catalog_init(cls, *args, **kwargs):
            result = init(*args, **kwargs)
            self.publish_saved()
            return result
        provider.init = classmethod(catalog_init)

        startup = engine_type.startup
        async def validated_startup(engine, options, rating=None):
            opts = dict(options or {})
            from android_engine_view import ARTWORK_MARKER, interactive_artwork, artwork_levels, overlay_level_value, explicit_graphics
            marker = opts.pop(ARTWORK_MARKER, None)
            selected_artwork = None if marker is None else str(marker).casefold()=="true"
            from provider_presets import PROVIDER_MARKER, resolve_provider_preset
            stock_name = opts.get(PROVIDER_MARKER)
            custom_level = MARKER in opts
            if PROVIDER_MARKER in opts:
                try:
                    if marker is not None or set(opts)!={PROVIDER_MARKER}:
                        raise ValueError("mixed provider preset")
                    _, id = self.engine_id(engine.get_file())
                    if not id.startswith("oex:"):
                        raise ValueError("not OEX")
                    revision = getattr(engine, "_android_executable_revision", None)
                    caps = self.imports.caps.get(id,{})
                    if not revision or caps.get("provider_revision") != revision:
                        raise ValueError("provider revised")
                    selected = await asyncio.wait_for(asyncio.to_thread(resolve_provider_preset,
                        self.launcher,id,revision,engine.engine,opts[PROVIDER_MARKER],caps), 5)
                    overlay = self.imports.overlay_for(id, opts[PROVIDER_MARKER])
                    selected_artwork = self.imports.artwork_for(id, opts[PROVIDER_MARKER])
                    opts = dict(selected)
                    if overlay is not None:
                        opts["Overlay"] = overlay
                except Exception:
                    log.info("Provider preset not applied")
                    return False
            if MARKER in opts:
                try:
                    profile, id = self.engine_id(engine.get_file())
                    revision = getattr(engine, "_android_executable_revision", None)
                    schema = EngineSchema.from_protocol(profile, revision, engine.engine)
                    await self._migrate(id, schema)
                    opts = self.store.resolve_for_startup(profile, opts, schema)
                except LevelError as exc:
                    log.warning("Android engine profile not applied: %s", exc.code)
                    return False  # Original PicoChess handles fallback to the previous engine.
            try:
                _, provider_id = self.engine_id(engine.get_file())
            except LevelError:
                return await startup(engine, opts, rating)
            if provider_id and "Overlay" not in opts:
                overlay = self.imports.overlay_for(provider_id)
                if overlay is not None:
                    opts["Overlay"] = overlay
            native_options = getattr(engine.engine, "options", {})
            if selected_artwork is None and provider_id and getattr(getattr(engine,'transport',None),'_historic',None):
                selected_artwork=self.imports.artwork_for(provider_id)
            # Signed stock provider presets must inherit the current viewer's
            # named or DEFAULT profile, not a stale cached artwork marker.
            # Custom user levels and explicit native flags retain precedence.
            if provider_id and stock_name is not None and not custom_level:
                try:
                    settings=artwork_levels(self.launcher.viewerLevelConfig(provider_id))
                    signed_view=overlay_level_value(settings,stock_name) or {}
                    signed_graphics=explicit_graphics(signed_view)
                    if signed_graphics is not None and explicit_graphics(opts) is None:
                        selected_artwork=signed_graphics
                        if 'overlay' in signed_view:
                            opts['Overlay']=signed_view['overlay']
                except Exception:
                    pass
            from android_viewer_capabilities import engine_has
            verified_heritage = getattr(engine, '_android_heritage_view', False) is True
            order_capability = verified_heritage and engine_has(engine,'presentation-order-v1')
            graphics_follows_overlay = engine_has(engine,'native-graphics-follows-overlay-v1')
            # Canonical native graphics option is generic. Only a signed viewer
            # from the real installed OEX route can supply artwork metadata.
            # Explicit native options/legacy aliases retain precedence; this
            # does not enable host Overlay, which remains independent.
            native_graphics = native_options.get('Show Artwork')
            signed_viewer = False
            if provider_id and native_graphics and getattr(native_graphics,'type',None)=='check':
                try:
                    signed_viewer = bool(self.launcher.viewerLevelConfig(provider_id))
                except Exception:
                    signed_viewer = False
                if signed_viewer:
                    explicit = explicit_graphics(opts)
                    requested = selected_artwork if explicit is None else explicit
                    if requested is not None:
                        opts['Show Artwork'] = 'true' if requested else 'false'
            # Canonicalize explicit aliases before resolving host artwork, so
            # an explicit Graphics=false is not masked by a signed fallback.
            show_artwork = interactive_artwork(opts, selected_artwork)
            if graphics_follows_overlay and native_graphics and getattr(native_graphics,'type',None)=='check' and signed_viewer:
                # Preserve the existing specialized native presentation policy.
                opts['Show Artwork'] = 'true' if show_artwork else 'false'
            if provider_id and getattr(getattr(engine,'transport',None),'_historic',None):
                log.info('Historical artwork startup: stock=%s custom=%s selected=%s overlay=%s visible=%s',
                         stock_name is not None,custom_level,selected_artwork,opts.get('Overlay'),show_artwork)
            # Old provider binaries may not advertise Show Artwork. No shadow
            # artwork marker or unknown alias is sent to their native UCI.
            for name in tuple(opts):
                if str(name).strip().casefold() in ("show artwork","graphics","artwork") and name not in native_options:
                    opts.pop(name)

            thread = native_options.get("Threads")
            if (thread and thread.type == "spin" and isinstance(thread.min, int) and isinstance(thread.max, int)
                    and thread.min <= 1 <= thread.max
                    and not any(k.casefold() == "threads" for k in opts)):
                opts[thread.name] = "1"
            historic=getattr(getattr(engine,"transport",None),"_historic",None)
            if historic:
                historic.opted=show_artwork
                if historic.kind=="turochamp" and "PaperTrace" in native_options:opts["PaperTrace"]="true" if show_artwork else "false"
                if historic.kind=="ajedrecista" and "ShowReason" in native_options:opts["ShowReason"]="true" if show_artwork else "false"
                if historic.kind in {"machack_dec_enhanced","machack_its","chess46"} and "Show Artwork" in native_options:
                    opts["Show Artwork"]="true" if show_artwork else "false"
                if historic.kind in {"machack_dec_enhanced","machack_its"}:opts["Analysis"]="false"
            # Turk's presentation ordering belongs to the Android host, not
            # the provider's UCI wire (Overlay is deliberately filtered there).
            turk = historic if (historic and historic.kind == "turk" and order_capability) else None
            if turk:
                turk.set_host_artwork(False)
            result = await startup(engine, opts, rating)
            if result is not False:
                engine._android_show_artwork = show_artwork
                if turk:
                    turk.set_host_artwork(show_artwork)
            return result
        engine_type.startup = validated_startup
