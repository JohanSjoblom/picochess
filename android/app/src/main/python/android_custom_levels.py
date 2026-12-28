"""Android-only advanced UCI presets; no commands are sent to the active game."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import unicodedata

log = logging.getLogger(__name__)
MARKER = "PicoChess_AndroidCustomLevel"
MAX_FILE = 512_000
MAX_OPTIONS = 64
MAX_LEVELS = 24
MAX_ENGINES = 256
MAX_REQUEST = 16_384

_ERRORS = {
    "invalid_request": (400, "Invalid engine-options request.", "Ungültige Anfrage für Engine-Optionen."),
    "engine_unavailable": (503, "This engine's options are not available.", "Die Optionen dieser Engine sind nicht verfügbar."),
    "invalid_name": (400, "Choose a level name with 1 to 48 letters, digits or simple punctuation.", "Wähle einen Levelnamen mit 1 bis 48 Buchstaben, Ziffern oder einfachen Satzzeichen."),
    "builtin_name": (409, "That name belongs to a built-in level.", "Diesen Namen verwendet bereits ein eingebautes Level."),
    "level_exists": (409, "A custom level with that name already exists. Select it in Edit an existing custom level to review and update it.", "Ein eigenes Level mit diesem Namen ist schon vorhanden. Wähle es unter Vorhandenes eigenes Level bearbeiten, um es zu prüfen und zu aktualisieren."),
    "option_range": (400, "The value is outside this option’s supported range or Android safety limit.", "Der Wert liegt außerhalb des Engine-Bereichs oder der Android-Sicherheitsgrenze."),
    "invalid_option": (400, "One option is unknown or has an invalid value.", "Eine Option ist unbekannt oder hat einen ungültigen Wert."),
    "readonly_option": (400, "This option cannot be set in a level.", "Diese Option kann nicht in einem Level gesetzt werden."),
    "stale_level": (409, "The engine or its options have changed. Open the options again and replace this level.", "Die Engine oder ihre Optionen haben sich geändert. Öffne die Optionen erneut und ersetze dieses Level."),
    "limit": (400, "The custom-level storage limit has been reached.", "Die maximale Anzahl eigener Level ist erreicht."),
    "storage_error": (503, "Custom levels could not be saved.", "Eigene Level konnten nicht gespeichert werden."),
}

class LevelError(ValueError):
    def __init__(self, code, option=None, bounds=None):
        self.code = code
        self.option = option
        self.bounds = bounds
        super().__init__(self.message())
    @property
    def status(self):
        return _ERRORS[self.code][0]
    def message(self, language="en"):
        base = _ERRORS[self.code][2 if language == "de" else 1]
        if self.bounds is not None:
            return f"{base} {self.option}: {self.bounds[0]}–{self.bounds[1]}."
        return base


def _strict_text(value, size):
    return isinstance(value, str) and len(value) <= size and not any(
        unicodedata.category(x).startswith("C") for x in value
    )


def _safe_value(value):
    # Prevent UCI command/INI injection and configuration-dependent file names.
    # A display-only option may still advertise strings outside this grammar.
    return (_strict_text(value, 160) and value == value.strip()
            and re.fullmatch(r"[\w \-+.,()@]*", value) is not None
            and not re.search(r"\b(?:value|default|var|setoption|uciok|readyok)\b", value, re.I)
            and value not in (".", "..") and ".." not in value
            and not re.search(r"\.(?:txt|json|cfg|ini|yaml|yml|onnx|nnue|bin|dat|so|dll|exe|epd|pgn)\b",value,re.I))


def _canonical_name(value):
    if not _strict_text(value, 48):
        raise LevelError("invalid_name")
    name = unicodedata.normalize("NFC", value.strip())
    if not name or not any(c.isalnum() for c in name) or re.fullmatch(r"[\w .()+@\-]+", name) is None:
        raise LevelError("invalid_name")
    if _namekey(name) == "default":
        raise LevelError("builtin_name")
    return name


def _namekey(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def _optkey(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def _policy(name, typ):
    key = _optkey(name)
    if typ == "button":
        return False, "button"
    if key in {"ponder", "multipv", "ucichess960", "ucivariant", "ucianalysemode",
               "variant", "analysis", "name", "ucishowwdl", "picosearchdepth", "picodepth",
               "piconode", "picochesssearchdepth"} or key.startswith("picochess"):
        return True, "managed"
    if any(fragment in key for fragment in ("path", "file", "folder", "directory",
            "net", "syzygy", "tablebase", "weights", "log", "license", "command", "script",
            "exec", "workingdir", "process", "affinity", "numa", "debug", "socket", "host",
            "url", "endpoint", "save", "load", "export", "import", "backend", "model",
            "bank", "resourc", "tbdir", "workdir", "persist")):
        return True, "managed"
    return False, None


@dataclass(frozen=True)
class EngineSchema:
    profile_id: str
    revision: str
    signature: str
    identity: dict
    options: tuple

    @classmethod
    def from_protocol(cls, profile_id, revision, protocol, *, max_hash_mib=512, max_threads=None):
        if not _strict_text(profile_id, 128) or not profile_id or not _strict_text(revision, 1024) or not revision:
            raise LevelError("engine_unavailable")
        identity = {k: v for k, v in protocol.id.items()
                    if k in {"name", "author"} and _strict_text(v, 256)}
        if not identity.get("name"):
            raise LevelError("engine_unavailable")
        if max_threads is None:
            try:
                cores = len(os.sched_getaffinity(0))
            except (AttributeError, OSError):
                cores = os.cpu_count() or 1
            max_threads = max(1,min(8,cores))
        rows = []
        seen = set()
        for x in protocol.options.values():
            if len(rows) >= 512:
                raise LevelError("engine_unavailable")
            name, typ = x.name, x.type
            if (not _strict_text(name, 100) or not name.strip() or name != name.strip()
                    or name.casefold() in seen or typ not in ("check", "spin", "combo", "string", "button")):
                continue
            seen.add(name.casefold())
            default, lo, hi, choices = x.default, x.min, x.max, list(x.var or ())
            managed, reason = _policy(name, typ)
            if profile_id == "a-stockf16c" and _optkey(name) == "usennue":
                managed, reason = True, "managed"
            if (re.fullmatch(r"[\w .()+@\-]+", name) is None or
                    re.search(r"\b(?:value|name)\b", name, re.I) or
                    (typ == "spin" and (type(lo) is not int or type(hi) is not int or lo > hi)) or
                    (typ == "combo" and (not choices or len(choices) > 256 or any(not _safe_value(v) for v in choices)))):
                reason = reason or "unsafe_format"
            if isinstance(default, str) and not _strict_text(default, 256):
                default = None
            # Keep genuine defaults/bounds; do not leak paths configured in engine packages.
            if typ == "string" and reason == "managed" and isinstance(default, str):
                default = None
            if len(choices) > 256:
                choices = []
            choices = [c for c in choices if _strict_text(c, 256)]
            edit_min, edit_max = lo, hi
            if typ == "spin" and type(lo) is int and type(hi) is int:
                key = _optkey(name)
                ceiling = max_hash_mib if key in {"hash","hashsize","hashmb"} else max_threads if key == "threads" else None
                if ceiling is not None:
                    edit_max = min(hi, ceiling)
                    if edit_max < lo:
                        reason = reason or "device_limit"
            rows.append(dict(name=name, type=typ, default=default, min=lo, max=hi,
                             edit_min=edit_min, edit_max=edit_max, choices=choices,
                             managed=managed, readonly=bool(reason), reason=reason))
        return cls._build(profile_id, revision, identity, tuple(rows))

    @classmethod
    def _build(cls, profile_id, revision, identity, rows):
        wire = json.dumps([profile_id, revision, identity, sorted(rows, key=lambda x:x["name"])],
                          sort_keys=True, ensure_ascii=True, separators=(",",":"))
        return cls(profile_id, revision, hashlib.sha256(wire.encode()).hexdigest(), identity, tuple(rows))

    def with_revision(self, revision):
        # Reconstruct the identical legacy schema hash; never reuse an old signature blindly.
        if not _strict_text(revision, 1024) or not revision:
            raise LevelError("engine_unavailable")
        return self._build(self.profile_id, revision, self.identity, self.options)

    def validate(self, options):
        if not isinstance(options, dict) or len(options) > MAX_OPTIONS:
            raise LevelError("invalid_option")
        catalog = {x["name"]: x for x in self.options}
        result = {}
        for name, value in options.items():
            row = catalog.get(name)
            if row is None:
                raise LevelError("invalid_option")
            if row["readonly"]:
                raise LevelError("readonly_option", name)
            typ = row["type"]
            if typ == "spin" and type(value) is int and not row["edit_min"] <= value <= row["edit_max"]:
                raise LevelError("option_range", name, (row["edit_min"],row["edit_max"]))
            if ((typ == "check" and type(value) is not bool)
                    or (typ == "spin" and type(value) is not int)
                    or (typ == "combo" and (type(value) is not str or value not in row["choices"]))
                    or (typ == "string" and not _safe_value(value))):
                raise LevelError("invalid_option", name)
            result[name] = value
        return result

    def wire(self, options):
        options = self.validate(options)
        threads = next((row for row in self.options if row["name"].casefold() == "threads"
                        and row["type"] == "spin" and not row["readonly"]), None)
        if threads and threads["edit_min"] <= 1 <= threads["edit_max"]:
            options.setdefault(threads["name"], 1)
        return {k: ("true" if v else "false") if type(v) is bool else str(v) for k,v in options.items()}


def _parse(raw):
    def keyed(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=keyed)


def _atomic(path, content):
    temp = None
    try:
        # The base is the app-owned private directory; caller never supplies a filename.
        fd, temp = tempfile.mkstemp(prefix=".custom-levels-", dir=path.parent)
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        temp = None
        try:
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass  # Some Android filesystems disallow directory fsync.
    finally:
        if temp is not None:
            Path(temp).unlink(missing_ok=True)


class _ExplicitLevel(dict):
    def __bool__(self):
        # Original interprets false as 'read the bundled .uci defaults', not an explicit empty level.
        return True


class CustomLevels:
    """Owns the private store. Single Android event loop serializes its synchronous saves."""
    def __init__(self, private_dir):
        self.path = Path(private_dir) / "android-custom-levels.json"

    def _read(self):
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(MAX_FILE + 1)
            if len(raw) > MAX_FILE:
                raise ValueError("too large")
            data = _parse(raw)
            if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("engines"), dict):
                raise ValueError("format")
            engines = data["engines"]
            if len(engines) > MAX_ENGINES:
                raise ValueError("too many engines")
            for key, levels in engines.items():
                if not _strict_text(key, 128) or not isinstance(levels, dict) or len(levels) > MAX_LEVELS:
                    raise ValueError("invalid engine")
                for name, val in levels.items():
                    if _canonical_name(name) != name or not isinstance(val, dict) or \
                            set(val) != {"signature", "revision", "options"} or not _strict_text(val["revision"], 1024) or not val["revision"] or not isinstance(val["options"], dict) or \
                            re.fullmatch(r"[a-f0-9]{64}", str(val["signature"])) is None:
                        raise ValueError("invalid level")
            return engines
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, UnicodeError) as exc:
            raise LevelError("storage_error") from exc

    def profile_ids(self):
        return tuple(self._read())

    def reserved_custom_names(self, profile):
        # Even stale custom levels remain editable; upgrades must not steal names.
        return tuple(self._read().get(profile, {}))

    def _valid(self, schema, record):
        if schema.revision != record["revision"] or schema.signature != record["signature"]:
            return False
        try:
            schema.validate(record["options"])
            return True
        except LevelError:
            return False

    def list_levels(self, schema, builtins=()):
        reserved = {_namekey(n) for n in builtins}
        result = []
        for name, record in sorted(self._read().get(schema.profile_id, {}).items()):
            valid = _namekey(name) not in reserved and self._valid(schema, record)
            options = {}
            unavailable = []
            for key, value in record["options"].items():
                try:
                    options.update(schema.validate({key: value}))
                except LevelError:
                    # Stored options remain unchanged. Expose safe old values for review only,
                    # never pass removed, managed or invalid values to a current engine.
                    item = {"name": key if _strict_text(key, 100) else "?"}
                    if type(value) in (int, bool) or _safe_value(value):
                        item["value"] = value
                    unavailable.append(item)
            result.append({"name": name, "options": options, "stale": not valid,
                           "unavailable_options": unavailable})
        return result

    def migrate_legacy(self, schema, legacy_revision):
        """One-time metadata->content revision upgrade, only for an exact fresh old schema."""
        if (not _strict_text(legacy_revision, 1024) or not legacy_revision
                or legacy_revision == schema.revision):
            return 0
        old_schema = schema.with_revision(legacy_revision)
        all_levels = self._read()
        migrated = 0
        for record in all_levels.get(schema.profile_id, {}).values():
            if self._valid(old_schema, record):
                record["signature"] = schema.signature
                record["revision"] = schema.revision
                migrated += 1
        if migrated:
            self._write(all_levels)
        return migrated

    def _write(self, all_levels):
        raw = (json.dumps({"format":1, "engines":all_levels}, ensure_ascii=True, sort_keys=True) + "\n").encode()
        if len(raw) > MAX_FILE:
            raise LevelError("limit")
        try:
            _atomic(self.path, raw)
        except OSError as exc:
            raise LevelError("storage_error") from exc

    def save(self, schema, name, options, builtins=(), *, replace=False):
        if type(replace) is not bool:
            raise LevelError("invalid_request")
        name = _canonical_name(name)
        if _namekey(name) in {_namekey(n) for n in builtins}:
            raise LevelError("builtin_name")
        opts = schema.validate(options)
        all_levels = self._read()
        if schema.profile_id not in all_levels and len(all_levels) >= MAX_ENGINES:
            raise LevelError("limit")
        levels = all_levels.setdefault(schema.profile_id, {})
        existing = next((k for k in levels if _namekey(k) == _namekey(name)), None)
        if existing and not replace:
            raise LevelError("level_exists")
        if not existing and len(levels) >= MAX_LEVELS:
            raise LevelError("limit")
        if existing:
            name = existing
        levels[name] = {"signature": schema.signature, "revision": schema.revision, "options": opts}
        self._write(all_levels)
        return {"name": name, "options": opts, "stale": False}

    def resolve_for_startup(self, profile_id, options, fresh_schema):
        options = dict(options)
        if MARKER not in options:
            return options
        if set(options) != {MARKER} or fresh_schema.profile_id != profile_id:
            raise LevelError("stale_level")
        name = options[MARKER]
        if not isinstance(name, str):
            raise LevelError("stale_level")
        saved = self._read().get(profile_id, {}).get(name)
        if not saved or not self._valid(fresh_schema,saved):
            raise LevelError("stale_level")
        return _ExplicitLevel(fresh_schema.wire(saved["options"]))

    def uci_text(self, fresh_schema, builtins=()):
        """Standalone exact-case export; never touches Original's .uci."""
        sections = []
        for level in self.list_levels(fresh_schema, builtins):
            if level["stale"]:
                continue
            sections.append("[" + level["name"] + "]\n" + "".join(
                f"{key} = {value}\n" for key,value in fresh_schema.wire(level["options"]).items()))
        return "\n".join(sections)

    @staticmethod
    def builtin_names(entry):
        return tuple(k for k,v in entry.get("level_dict", {}).items()
                     if not (isinstance(v,dict) and set(v) == {MARKER}))

    def publish(self, entry, schema, *, menu=None, provider=None):
        """Refresh one profile's catalog, without selecting levels or touching game state."""
        if entry.get("profile_id") != schema.profile_id:
            raise LevelError("engine_unavailable")
        old = entry.get("level_dict", {})
        new = {name: old[name] for name in self.builtin_names(entry)}
        for saved in self.list_levels(schema, new):
            if not saved["stale"]:
                new[saved["name"]] = {MARKER: saved["name"]}
        self._publish(entry,new,menu=menu,provider=provider)

    def publish_saved(self, entry, revision, *, legacy_revision=None, menu=None, provider=None):
        """Show persisted names for the current content or exact current legacy revision.
        Legacy names are provisional, just as content names are: startup must validate
        the authentic schema and migrate before applying anything.
        Missing/unavailable revisions strip previously published custom entries.
        """
        old = entry.get("level_dict", {})
        new = {name:old[name] for name in self.builtin_names(entry)}
        reserved = {_namekey(name) for name in new}
        if _strict_text(revision,1024) and revision:
            for name, val in self._read().get(entry.get("profile_id"), {}).items():
                if val["revision"] in (revision, legacy_revision) and _namekey(name) not in reserved:
                    new[name] = {MARKER:name}
        self._publish(entry,new,menu=menu,provider=provider)

    @staticmethod
    def _publish(entry,new,*,menu,provider):
        old = entry.get("level_dict", {})
        if old == new:
            return
        attrs = (("installed_engines","menu_engine_index","menu_engine_level"),
                 ("installed_engines","res_engine_index","res_engine_level"),
                 ("modern_engines","menu_modern_engine_index","menu_modern_engine_level"),
                 ("retro_engines","menu_retro_engine_index","menu_retro_engine_level"),
                 ("favorite_engines","menu_fav_engine_index","menu_fav_engine_level"),
                 ("starred_engines","menu_starred_engine_index","menu_starred_engine_level"))
        changes = {}
        if menu is not None and provider is not None:
            before, after = sorted(old), sorted(new)
            for cat, en, lev in attrs:
                catalog = getattr(provider, cat, ())
                n, i = getattr(menu, en, None), getattr(menu, lev, None)
                if (type(n) is int and 0 <= n < len(catalog) and catalog[n] is entry
                        and type(i) is int and 0 <= i < len(before)):
                    preserved = before[i]
                    if preserved in after:
                        changes[lev] = after.index(preserved)
                    elif after:
                        changes[lev] = after.index("Default") if "Default" in after else 0
        entry["level_dict"] = new
        for lev, i in changes.items():
            setattr(menu, lev, i)


async def probe_engine(launcher, profile_id, revision_for, *, stockfish_path=None, oex_id=None):
    """Short-lived independent process; revision_for() is a trusted synchronous adapter.
    It must identify exact installed package/binary (not a user-controlled request value).
    Pass either the allowlisted bundled binary path or the catalog-resolved OEX ID.
    """
    from android_uci import AndroidTransport, open_oex
    from uci.engine import CooperativeUciProtocol
    if (stockfish_path is None) == (oex_id is None):
        raise LevelError("engine_unavailable")
    process = transport = None
    try:
        revision = await asyncio.wait_for(asyncio.to_thread(revision_for),5)
        if not revision:
            raise LevelError("engine_unavailable")
        if oex_id is not None:
            process = await open_oex(launcher, oex_id)
        else:
            fut = asyncio.create_task(asyncio.to_thread(launcher.openEngine, str(stockfish_path)))
            try:
                process = await asyncio.wait_for(asyncio.shield(fut),5)
            except (TimeoutError, asyncio.CancelledError):
                def cleanup(done):
                    try:
                        child = done.result()
                    except Exception:
                        return
                    asyncio.create_task(asyncio.to_thread(child.stop, True))
                fut.add_done_callback(cleanup)
                raise
        handle_revision = getattr(process, "engineRevision", None)
        if handle_revision is not None and str(handle_revision()) != revision:
            raise LevelError("engine_unavailable")
        protocol = CooperativeUciProtocol()
        protocol.output_label = "Android engine-options metadata only"
        transport = AndroidTransport(process, protocol)
        await asyncio.wait_for(protocol.initialize(),8)
        await asyncio.wait_for(protocol.ping(),5)
        if await asyncio.wait_for(asyncio.to_thread(revision_for),5) != revision:
            raise LevelError("engine_unavailable")
        return EngineSchema.from_protocol(profile_id,revision,protocol)
    except LevelError:
        raise
    except Exception as exc:
        log.info("Could not read Android UCI option declarations", exc_info=True)
        raise LevelError("engine_unavailable") from exc
    finally:
        if transport is not None:
            try:
                await asyncio.wait_for(protocol.quit(),1)
            except Exception:
                pass
            finally:
                transport.close()
        elif process is not None:
            await asyncio.to_thread(process.stop, True)


def register_routes(app, store, lookup, fetch_schema, *, menu_for=lambda:None,
                    provider=None, language_for=lambda:"en"):
    """Register on Original's existing cookie-authenticated local application.
    lookup(profile_id) returns the EngineProvider catalog entry or None;
    fetch_schema(entry) returns a coroutine with authentic metadata.
    """
    from tornado.web import RequestHandler
    probe_lock = asyncio.Lock()

    class Handler(RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control", "no-store")
        def _error(self, exc):
            self.set_status(exc.status)
            self.write(dict(ok=False, error=exc.message(language_for()), code=exc.code))
        async def _lookup(self, profile_id):
            if not _strict_text(profile_id, 128) or not profile_id:
                raise LevelError("invalid_request")
            entry = lookup(profile_id)
            if entry is None:
                raise LevelError("engine_unavailable")
            if probe_lock.locked():
                raise LevelError("engine_unavailable")
            async with probe_lock:
                schema = await fetch_schema(entry)
            if lookup(profile_id) is not entry or schema.profile_id != profile_id:
                raise LevelError("engine_unavailable")
            return entry,schema
        async def get(self):
            try:
                entry,schema = await self._lookup(self.get_query_argument("profile_id",None))
                store.publish(entry,schema, menu=menu_for(),provider=provider)
                self.write(dict(ok=True, options=schema.options, signature=schema.signature,
                                levels=store.list_levels(schema, store.builtin_names(entry))))
            except LevelError as exc:
                self._error(exc)
        async def post(self):
            try:
                if (self.request.headers.get("Content-Type","").split(";",1)[0].strip().lower() != "application/json"
                        or len(self.request.body) > MAX_REQUEST):
                    raise LevelError("invalid_request")
                try:
                    data = _parse(self.request.body)
                except (ValueError,UnicodeError) as exc:
                    raise LevelError("invalid_request") from exc
                if (not isinstance(data,dict) or not {"profile_id","name","options"} <= set(data)
                        or set(data) - {"profile_id","name","options","replace","signature"}):
                    raise LevelError("invalid_request")
                entry,schema = await self._lookup(data["profile_id"])
                if "signature" in data and data["signature"] != schema.signature:
                    raise LevelError("stale_level")
                level = store.save(schema,data["name"],data["options"],store.builtin_names(entry),
                                   replace=data.get("replace",False))
                store.publish(entry,schema, menu=menu_for(),provider=provider)
                self.write(dict(ok=True,level=level,levels=store.list_levels(schema,store.builtin_names(entry))))
            except LevelError as exc:
                self._error(exc)

    app.add_handlers(r".*$", [(r"/android/engine-options", Handler)])
