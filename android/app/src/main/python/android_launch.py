"""Android entry point: app-private files, authenticated loopback and original PicoChess."""
import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import tarfile
import threading
import traceback
import logging

_LOCK = threading.Lock()
_LOOP = _TASK = _DAEMON = None


class ReadOnlyDiscovery:
    """One outstanding native read; no accumulating executor workers when a
    SAF/PackageManager call stalls. Expired results are never published, and
    different keyed callers share the lane without receiving each other's data."""
    _STALE=object()

    def __init__(self,call=None):
        self.call=call
        self.lock=threading.Lock()
        self.pending=None

    def _job(self,key,call):
        with self.lock:
            if self.pending is not None:
                job=self.pending
                if not job[0].is_set() or (not job[2] and job[3]==key):
                    return job
                self.pending=None
            import contextvars
            context=contextvars.copy_context()
            event=threading.Event()
            row=[]
            job=[event,row,False,key]
            self.pending=job
            def worker():
                try:row.extend((True,context.run(call)))
                except Exception as exc:row.extend((False,exc))
                finally:event.set()
            threading.Thread(target=worker,daemon=True,name="android-discovery").start()
            return job

    def _expire(self,job,key):
        with self.lock:
            # Do not expire the request of another caller whose lane we awaited.
            if job[3]==key:job[2]=True

    def _result(self,job,key):
        with self.lock:
            if self.pending is job:self.pending=None
            if job[2] or job[3]!=key:return self._STALE
        ok,value=job[1]
        if not ok:raise value
        return value

    def read(self,timeout=5.0,*,key=None,call=None):
        import time
        deadline=time.monotonic()+timeout
        while True:
            job=self._job(key,call or self.call)
            if not job[0].wait(max(0,deadline-time.monotonic())):
                self._expire(job,key)
                raise TimeoutError("Optional Android discovery timed out")
            result=self._result(job,key)
            if result is not self._STALE:return result
            if time.monotonic()>=deadline:raise TimeoutError("Optional Android discovery timed out")

    async def read_async(self,timeout=5.0,*,key=None,call=None):
        loop=asyncio.get_running_loop()
        deadline=loop.time()+timeout
        while True:
            job=self._job(key,call or self.call)
            try:
                while not job[0].is_set():
                    if loop.time()>=deadline:
                        self._expire(job,key)
                        raise TimeoutError("Optional Android discovery timed out")
                    await asyncio.sleep(min(.05,deadline-loop.time()))
            except asyncio.CancelledError:
                self._expire(job,key)
                raise
            result=self._result(job,key)
            if result is not self._STALE:return result
            if loop.time()>=deadline:raise TimeoutError("Optional Android discovery timed out")

def bounded_discovery(call, timeout=5.0):
    return ReadOnlyDiscovery(call).read(timeout)


# Only these package-owned files are safe to retire. Mutable configuration,
# imported profiles, opening books and user game data are retained even if
# they happen to match the currently bundled version byte for byte.
_CACHE_TREES=frozenset(("web","gamesdb","talker","narrator-assets","dgt","uci","eboard","relay","manual"))

def _cache_path(path):
    return (len(path.parts)>1 and path.parts[0] in _CACHE_TREES
            and path.suffix.casefold() not in (".ini",".uci",".cfg",".pgn",".db",".sqlite",".sqlite3")
            or len(path.parts)==1 and path.suffix==".py")

def _file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def _cache_manifest(core):
    result={}
    for path in core.rglob("*"):
        rel=path.relative_to(core)
        if _cache_path(rel) and not path.is_symlink() and path.is_file():
            result[rel.as_posix()]=_file_hash(path)
    return result

def _retire_old_cores(base,current,active_manifest):
    """Called after successful local startup and PGN migration. Reclaim only
    files byte-identical to the independently verified active archive. A local
    old stamp alone cannot prove that differing bytes are disposable."""
    active=active_manifest
    retired=base/"retired-cores"
    for old in sorted(base.glob("core-*")):
        if old==current or old.is_symlink() or not old.is_dir() or not __import__("re").fullmatch(r"core-[a-f0-9]{16}",old.name):continue
        retired.mkdir(exist_ok=True)
        target=retired/old.name
        if target.exists():continue
        old.rename(target)
    if not retired.is_dir():return
    for target in retired.iterdir():
        if target.is_symlink() or not target.is_dir() or not __import__("re").fullmatch(r"core-[a-f0-9]{16}",target.name):continue
        for path in target.rglob("*"):
            rel=path.relative_to(target)
            if path.is_symlink() or not path.is_file() or not _cache_path(rel):continue
            expected=active.get(rel.as_posix())
            if expected and _file_hash(path)==expected:path.unlink()
        # Never traverse or unlink symlinks (e.g. original games/logs mounts).
        for path in sorted(target.rglob("*"),key=lambda p:len(p.parts),reverse=True):
            if path.is_dir() and not path.is_symlink():
                try:path.rmdir()
                except OSError:pass


def _safe_unpack(archive, target):
    total = 0
    with tarfile.open(archive, "r:gz") as payload:
        for i, member in enumerate(payload):
            path = Path(member.name)
            if i > 14000 or path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError("Invalid embedded PicoChess payload member")
            out = target / path
            if member.isdir():
                out.mkdir(parents=True, exist_ok=True)
            else:
                total += member.size
                if total > 350_000_000:
                    raise ValueError("PicoChess payload too large")
                out.parent.mkdir(parents=True, exist_ok=True)
                with payload.extractfile(member) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst)


def _archive_cache_manifest(archive):
    """Derive the complete immutable asset list from the digest-named
    original payload; the writable extracted-core stamp is never authority."""
    result={}
    total=0
    with tarfile.open(archive,mode="r|gz") as payload:
        for i,member in enumerate(payload):
            path=Path(member.name)
            if i>14000 or path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError("Invalid embedded PicoChess payload member")
            if member.isfile():
                total+=member.size
                if total>350_000_000:raise ValueError("PicoChess payload too large")
                if _cache_path(path):
                    name=path.as_posix()
                    if name in result:raise ValueError("Duplicate core asset")
                    with payload.extractfile(member) as source:
                        result[name]=hashlib.file_digest(source,"sha256").hexdigest()
    return result


def _write_cache_manifest(core,manifest):
    path=core/".android-core-assets.json"
    temp=path.with_suffix(".tmp")
    with temp.open("w",encoding="utf-8") as file:
        json.dump(manifest,file);file.flush();os.fsync(file.fileno())
    os.replace(temp,path)


def _cached_manifest(core):
    import re
    path=core/".android-core-assets.json"
    try:
        if path.is_symlink() or path.stat().st_size>8_000_000:return None
        values=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values,dict) or not values:return None
        if not all(isinstance(k,str) and not Path(k).is_absolute() and ".." not in Path(k).parts
                   and _cache_path(Path(k)) and isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v)
                   for k,v in values.items()):return None
        return values
    except (OSError,ValueError):return None


def _check_cache_path(core,rel):
    path=core/rel
    # App-private cache data must not be written through an unexpected mount.
    if any(p.is_symlink() for p in path.parents if p!=core and core in p.parents):
        raise OSError("Unexpected linked directory in generated PicoChess core: "+str(rel))
    return path


def _bad_cache_files(core,manifest):
    broken=[]
    for rel,expected in manifest.items():
        path=_check_cache_path(core,rel)
        if path.is_symlink() or not path.is_file() or _file_hash(path)!=expected:
            broken.append(rel)
    return broken


def _repair_cached_core(base,core,archive):
    """Reuse a healthy unpacked core; reconstruct damaged immutable package
    files from the exact digest-named archive without deleting old data."""
    manifest=_archive_cache_manifest(archive)
    broken=_bad_cache_files(core,manifest)
    if not broken:
        if _cached_manifest(core)!=manifest:_write_cache_manifest(core,manifest)
        return manifest
    import tempfile
    stage=Path(tempfile.mkdtemp(prefix=".core-repair-",dir=base))
    backup=None
    try:
        _safe_unpack(archive,stage)
        verified=_cache_manifest(stage)
        if verified!=manifest:raise OSError("Unpacked PicoChess assets do not match exact archive")
        for rel in broken:
            target=_check_cache_path(core,rel)
            if target.exists() or target.is_symlink():
                # Keep any differing prior file, including private modifications,
                # rather than making repair destructively overwrite unknown data.
                if backup is None:
                    parent=base/"core-repair-backup";parent.mkdir(exist_ok=True)
                    backup=Path(tempfile.mkdtemp(prefix=core.name+"-",dir=parent))
                old=backup/rel;old.parent.mkdir(parents=True,exist_ok=True)
                os.replace(target,old)
            target.parent.mkdir(parents=True,exist_ok=True)
            os.replace(stage/rel,target)
        if _bad_cache_files(core,verified):raise OSError("Generated PicoChess core repair incomplete")
        _write_cache_manifest(core,verified)
        return verified
    finally:
        shutil.rmtree(stage,ignore_errors=True)


def _quarantine_core_path(base,core,path):
    import tempfile
    backup=base/"core-repair-backup";backup.mkdir(exist_ok=True)
    target=Path(tempfile.mkdtemp(prefix=core.name+"-mount-",dir=backup))/path.name
    os.replace(path,target)
    return target


def _restore_mutable_mount(base,core,name):
    """Legacy/unexpected real game/log directories are data, not disposable
    generated cache. Move unique regular files into the persistent mount and
    retain any conflicts or links separately."""
    dest=base/name
    if dest.is_symlink():raise OSError("Unexpected persistent PicoChess link: "+name)
    dest.mkdir(exist_ok=True)
    mount=core/name
    if mount.is_symlink() and mount.resolve()==dest.resolve():return
    if mount.exists() or mount.is_symlink():
        old=_quarantine_core_path(base,core,mount)
        if old.is_dir() and not old.is_symlink():
            for source in old.rglob("*"):
                if source.is_symlink() or not source.is_file():continue
                relative=source.relative_to(old)
                target=dest/relative
                if any(parent.is_symlink() for parent in target.parents if dest in parent.parents):continue
                if target.exists() or target.is_symlink():continue
                try:
                    target.parent.mkdir(parents=True,exist_ok=True)
                    # Same app-private filesystem. Link first so interruption
                    # cannot lose either the old or the persistent copy.
                    os.link(source,target)
                    source.unlink()
                except OSError:
                    logging.getLogger(__name__).warning("Retained old %s file separately: %s",name,relative)
    mount.symlink_to(dest,target_is_directory=True)


def _unpack(base, archive, *, return_manifest=False):
    digest = hashlib.sha256()
    with archive.open("rb") as f:
        for chunk in iter(lambda: f.read(262144), b""):
            digest.update(chunk)
    core = base / ("core-" + digest.hexdigest()[:16])
    if core.is_symlink():raise OSError("Unexpected linked generated PicoChess core")
    if not core.exists():
        temp = core.with_suffix(".tmp")
        if temp.exists():
            shutil.rmtree(temp)
        temp.mkdir()
        try:
            _safe_unpack(archive, temp)
            verified_manifest=_cache_manifest(temp)
            _write_cache_manifest(temp,verified_manifest)
            temp.rename(core)
        except BaseException:
            shutil.rmtree(temp,ignore_errors=True)
            raise
    else:
        verified_manifest=_repair_cached_core(base,core,archive)
    # Private mutable data survives a change of embedded upstream commit.
    for name in ("games","logs"):_restore_mutable_mount(base,core,name)
    config=base/"picochess.ini"
    core_config=core/"picochess.ini"
    if config.is_symlink():raise OSError("Unexpected persistent PicoChess configuration link")
    if core_config.is_file() and not core_config.is_symlink():
        # A legacy nonlinked working config was the active user preference
        # file. Preserve any previous canonical settings and migrate it whole.
        if config.exists():_quarantine_core_path(base,core,config)
        os.replace(core_config,config)
    elif core_config.is_symlink() and core_config.resolve()!=config.resolve():
        _quarantine_core_path(base,core,core_config)
    if not config.exists():
        book = "books/h-varied.bin" if (core / "books/h-varied.bin").is_file() else "books/a-nobook.bin"
        config.write_text("language = en\ntheme = light\nuser-voice = en:christina\ncomputer-voice = en:christina\n"
                          "web-speech-local = true\nweb-audio-backend-remote = true\n"
                          "time = 1\nbook = "+book+"\n", encoding="utf-8")
    if not core_config.is_symlink():
        if core_config.exists():_quarantine_core_path(base,core,core_config)
        core_config.symlink_to(config)
    return (core,verified_manifest) if return_manifest else core


def secure_application(web_app, port, token):
    from tornado.web import ErrorHandler
    original = web_app.find_handler

    def find_handler(request, **kwargs):
        cookie = request.cookies.get("pico_session")
        host = request.host
        origin = request.headers.get("Origin")
        if (host != f"127.0.0.1:{port}" or
                (origin not in (None, f"http://127.0.0.1:{port}")) or
                cookie is None or not hmac.compare_digest(cookie.value.encode("utf-8"), token.encode("ascii"))):
            return web_app.get_handler_delegate(request, ErrorHandler, {"status_code": 403})
        return original(request, **kwargs)
    web_app.find_handler = find_handler
    return web_app


def _listen(web_app, port, token, ready, imports=None, games=None, session=None):
    from tornado.netutil import bind_sockets
    from tornado.httpserver import HTTPServer
    sockets = bind_sockets(port, address="127.0.0.1")
    actual = sockets[0].getsockname()[1]
    if imports is not None:
        imports.routes(web_app)
        from android_engine_view import routes as engine_view_routes
        engine_view_routes(web_app, lambda: _DAEMON, imports)
        imports.start_migration()
        if imports.retro is not None:
            imports.retro.routes(web_app)
        if getattr(imports,"dos",None) is not None:
            imports.dos.routes(web_app, lambda: _DAEMON)
        if getattr(imports,"pgn",None) is not None:
            imports.pgn.routes(web_app, imports)
        if imports.engine_options is not None:
            imports.engine_options.routes(web_app)
    if games is not None:
        from android_games import install_routes
        install_routes(web_app, *games)
    if session is not None:
        from android_session_pause import install_routes
        install_routes(web_app, lambda: _DAEMON, session)
    secure_application(web_app, actual, token)
    http = HTTPServer(web_app)
    http.add_sockets(sockets)
    ready_temp = ready.with_suffix(".tmp")
    ready_temp.write_text(json.dumps({"port": actual, "session": hashlib.sha256(token.encode("ascii")).hexdigest()}),
                          encoding="utf-8")
    ready_temp.replace(ready)
    return actual


def _desktop_actions_disabled(*_a, **_kw):
    return False


async def _main(picochess, launcher, stockfish, profile):
    global _LOOP, _TASK, _DAEMON
    with _LOCK:
        _LOOP, _TASK = asyncio.get_running_loop(), asyncio.current_task()
    try:
        from android_levels import stockfish19_levels
        from android_uci import probe_stockfish
        try:
            caps = await probe_stockfish(launcher, stockfish)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Bundled Stockfish options unavailable; Default remains available")
            caps = {}
        cfg = __import__("configparser").ConfigParser()
        cfg.optionxform = str
        defaults = stockfish19_levels(caps)
        default = defaults.pop("Default")
        cfg.read_dict({**defaults, "Default": default})
        with profile.open("w", encoding="utf-8") as file:
            cfg.write(file)
        from android_clock_groups import install as install_clock_groups
        install_clock_groups()
        await picochess.main()
    finally:
        with _LOCK:
            _LOOP = _TASK = _DAEMON = None


def stop():
    with _LOCK:
        if _LOOP:
            if _DAEMON:
                _LOOP.call_soon_threadsafe(_DAEMON._start_shutdown_task)
            elif _TASK:
                _LOOP.call_soon_threadsafe(_TASK.cancel)


def run(private_dir, archive_path, port, token, stockfish_path, launcher, dos_available=None):
    base = Path(private_dir)
    try:
        base.mkdir(parents=True, exist_ok=True)
        if not (int(port) == 0 or 1024 < int(port) < 65536) or len(token) < 24 or not token.isascii():
            raise ValueError("Invalid PicoChess session parameters")
        ready = base / "ready.json"
        ready.unlink(missing_ok=True)
        (base / "startup-error.txt").unlink(missing_ok=True)
        stockfish = Path(stockfish_path)
        if not stockfish.is_file() or not os.access(stockfish, os.X_OK):
            raise FileNotFoundError("Bundled Android Stockfish executable unavailable")
        core,verified_core_assets = _unpack(base, Path(archive_path),return_manifest=True)
        try:
            from android_voices import merge
            linked, voices = merge(core, base.parent / "pico-extra-voices")
            if linked or voices:
                import logging
                logging.getLogger(__name__).info("Android voice overlay: %s files linked, %s custom voice definitions", linked, voices)
        except Exception:
            # Customized voices must never prevent the original app from starting.
            import logging
            logging.getLogger(__name__).exception("Android custom voice overlay unavailable")
        os.chdir(core)
        sys.path.insert(0, str(core))

        # Optional SSH is unavailable in this initial offline profile. Do not silently
        # substitute a local engine or load a desktop cryptography wheel.
        import importlib.util
        if importlib.util.find_spec("asyncssh") is None:
            import types
            module = types.ModuleType("asyncssh")
            async def no_ssh(*_a, **_kw):
                raise RuntimeError("SSH engine transport is not enabled on Android")
            module.connect = no_ssh
            sys.modules["asyncssh"] = module

        os.environ["PICOCHESS_ANDROID_LOCAL"] = "1"
        import picochess
        import audio_volume
        import server
        import mainloop
        import picotalker
        from dgt.menu import DgtMenu
        from uci.architecture import local_engine_directory
        from android_uci import install as install_uci

        engine_dir = local_engine_directory()
        engine_dir.mkdir(parents=True, exist_ok=True)
        executable = engine_dir / "a-stockf"
        if executable.is_symlink() and executable.resolve() != stockfish.resolve():
            executable.unlink()
        if not executable.exists():
            executable.symlink_to(stockfish)
        # Builds without the verified Stockfish 19 contain the official Stockfish 18.
        primary = "Stockfish 19" if stockfish.stat().st_size == 100523448 else "Stockfish"
        catalogue = f"; Manufacturer: Standard Engines (A–H)\n\n[a-stockf]\nname = {primary}\nweb = {primary}\nelo = 3000\nlarge = stockf\nmedium = stockf\nsmall = stockf\n"
        classic_name = launcher.bundledClassicPath() if hasattr(launcher, "bundledClassicPath") else None
        classic = Path(str(classic_name)).resolve() if classic_name else None
        tutor = executable
        if classic is not None and classic.is_file() and os.access(classic, os.X_OK):
            tutor = engine_dir / "a-stockf16c"
            if tutor.is_symlink() and tutor.resolve() != classic:
                tutor.unlink()
            if not tutor.exists():
                tutor.symlink_to(classic)
            catalogue += ("\n; Manufacturer: Other Modern Engines\n\n[a-stockf16c]\nname = Stockfish 16 Classic\n"
                          "web = Stockfish 16 Classic\nelo = \nlarge = SF16Classic\n"
                          "medium = SF16Clsc\nsmall = SF16C\n")
            (engine_dir / "a-stockf16c.uci").write_text("[Default]\n", encoding="utf-8")
        else:
            classic = None
        (engine_dir / "engines.ini").write_text(catalogue, encoding="utf-8")
        imports = None
        pgn = None
        try:
            from android_pgn import PgnBridge
            pgn = PgnBridge(base, core, engine_dir, executable)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Optional PGN Replay setup unavailable')
        dos = None
        try:
            from android_dos import DosBridge, prepare_assets
            dos_assets = None if dos_available is False else prepare_assets(base)
            if dos_assets is not None:
                dos = DosBridge(base,dos_assets)
                dos.engine_dir = engine_dir
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Optional private DOS runtime unavailable")
        active_engine = executable
        retro_at_start = None
        saved_retro = False
        saved_oex_unavailable = False
        if hasattr(launcher, "scanOex"):
            from android_oex import Imports
            from configobj import ConfigObj
            imports = Imports(base, engine_dir, launcher)
            imports.pgn = pgn
            if dos is not None:
                imports.dos = dos
                dos.imports = imports
            try:
                imports.apply_scan(imports.discovery.read())
                try:imports.apply_viewer_configs(imports.viewer_discovery.read())
                except TimeoutError:__import__("logging").getLogger(__name__).warning("Optional viewer metadata discovery deferred")
            except Exception:
                # Missing or temporarily unavailable Android package discovery
                # must never stop the built-in engine and ordinary PicoChess.
                import logging
                logging.getLogger(__name__).exception("OEX startup discovery unavailable")
            if hasattr(launcher, "scanRetro") and hasattr(launcher, "openRetroEngine"):
                from android_retro import Retro, saved_machine
                imports.retro = Retro(launcher, engine_dir)
                try:
                    imports.retro.status = imports.retro.discovery.read()
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Retro startup discovery unavailable")
            imports.install_provider()
            saved = ConfigObj(str(base / "picochess.ini"))
            active_engine = imports.preferred_engine(saved, executable)
            saved_oex_unavailable=(active_engine==executable and
                Path(str(saved.get("engine",""))).name.startswith("android-oex-"))
            if pgn is not None and pgn.launch_id_for(engine_dir / Path(str(saved.get("engine", ""))).name):
                active_engine = engine_dir / "pgn_engine"
            if imports.retro is not None:
                saved_path = str(saved.get("engine", ""))
                machine = saved_machine(saved_path)
                saved_retro = machine is not None
                if (saved_retro and imports.retro.status.get("installed")
                        and imports.retro.status.get("configured")
                        and machine in imports.retro.status.get("available", ())):
                    retro_at_start = (machine, str(saved.get("engine-level", "")), saved_path)
            if classic is not None and Path(str(saved.get("engine", ""))).name == tutor.name:
                active_engine = tutor
        install_uci(launcher, [p for p in (stockfish, classic) if p is not None], imports,
                    syzygy_directory=base.parent / "pico-extra-syzygy", dos=dos, pgn=pgn)
        if imports is not None and hasattr(launcher, "engineRevision"):
            from android_options_bridge import EngineOptionsBridge
            from uci.engine import UciEngine
            imports.engine_options = EngineOptionsBridge(base, launcher, stockfish, imports, classic=classic)
            imports.engine_options.install(UciEngine)
        games = ((launcher.queryHistoricalGames, core / "gamesdb")
                 if hasattr(launcher, "queryHistoricalGames") else None)
        from android_session_pause import install as install_session_pause
        from picostate import PicochessState
        session = install_session_pause(mainloop.MainLoop, PicochessState, base,
                     retro_paused=getattr(launcher, 'retroSessionPaused', lambda: False),
                     request_retro_pause=getattr(launcher, 'requestRetroSessionPause', lambda _value: False))
        def listen_and_retire(app,requested):
            actual=_listen(app,int(port),token,ready,imports,games,session)
            if pgn is not None:
                def retire():
                    try:_retire_old_cores(base,core,verified_core_assets)
                    except Exception:__import__("logging").getLogger(__name__).exception("Old core cache retirement deferred")
                threading.Thread(target=retire,daemon=True,name="android-core-retirement").start()
            return actual
        picochess._listen_web_app=listen_and_retire
        picochess.pairing_ipc.default_socket_path = lambda uid=None: str(base / "pairing.sock")
        picochess.drop_inherited_capabilities = lambda: None
        # Android Core runs in an app-owned worker, not a POSIX-managed systemd process.
        # Clear only the daemon's two registrations while creating its MainLoop.
        main_loop_init = picochess.MainLoop.__init__
        def service_main_loop_init(self, *args, **kwargs):
            global _DAEMON
            old = signal.signal
            def daemon_signal(sig, hook):
                if sig not in (signal.SIGINT, signal.SIGTERM):
                    return old(sig, hook)
            signal.signal = daemon_signal
            try:
                result = main_loop_init(self, *args, **kwargs)
                self.shared["android_position_pending"] = lambda: bool(
                    self._placement_board_connected() and (
                        self.state.position_mode or self.state.set_position_ack_ready
                        or self.state.position_checkpoint_restore_pending
                    )
                )
                if imports is not None:
                    imports.menu = self.state.dgtmenu
                    imports.active_engine_file = lambda: self.state.engine_file
                    if imports.retro is not None:
                        imports.retro.menu = imports.menu
                with _LOCK:
                    _DAEMON = self
                return result
            finally:
                signal.signal = old
        picochess.MainLoop.__init__ = service_main_loop_init
        if saved_retro or saved_oex_unavailable:
            original_initialise = picochess.MainLoop.initialise

            async def restore_saved_retro(daemon):
                from utilities import Observable
                from uci.engine_provider import EngineProvider

                # Initialise the ordinary UI with the reliable local engine first.
                # A failed Retro switch then uses Johan's normal rollback instead
                # of aborting or overwriting the user's saved choice at startup.
                for _ in range(50):
                    if server.EventHandler.clients:
                        break
                    await asyncio.sleep(.2)
                else:
                    return
                machine, level, saved_path = retro_at_start
                current = ConfigObj(str(base / "picochess.ini"))
                if (str(current.get("engine", "")) != saved_path or
                        str(current.get("engine-level", "")) != level or
                        Path(daemon.state.engine_file) != executable or
                        bool(daemon.state.game.move_stack)):
                    return
                entry = EngineProvider.resolve_engine(str(imports.retro.root / machine))
                if entry and entry.get("profile_id") == "mame/" + machine:
                    engine_level, engine_start = server._engine_change_events(entry, level, daemon.state.dgttranslate)
                    engine_start.android_restore_at_start = True
                    await Observable.fire(engine_level)
                    await Observable.fire(engine_start)

            async def initialise_and_restore(self, *args, **kwargs):
                self.android_provisional_engine = True
                try:
                    await original_initialise(self, *args, **kwargs)
                finally:
                    self.android_provisional_engine = False
                if retro_at_start is not None:
                    task = asyncio.create_task(restore_saved_retro(self))
                    self.non_main_tasks.add(task)
                    task.add_done_callback(self.non_main_tasks.discard)

            picochess.MainLoop.initialise = initialise_and_restore
        audio_volume.set_system_volume = _desktop_actions_disabled
        picotalker.set_system_volume = server.set_system_volume = _desktop_actions_disabled
        # The Android WebView handles the original OGG streams; do not spawn SoX.
        picotalker.PicoTalkerDisplay.pico3_sound_player = _desktop_actions_disabled
        DgtMenu._set_volume_voice = _desktop_actions_disabled
        if hasattr(server, "_supports_linux_host_integration"):
            server._supports_linux_host_integration = _desktop_actions_disabled
        from android_retro import install_artwork_lifecycle
        install_artwork_lifecycle(mainloop.MainLoop, imports.retro if imports is not None else None)
        mainloop.shutdown = mainloop.reboot = mainloop.exit_pico = mainloop.stop_legacy_kiosk = _desktop_actions_disabled
        from android_engine_view import install_gesture
        install_gesture(mainloop.MainLoop, imports, launcher)

        mainloop.MainLoop.get_last_update_status = mainloop.MainLoop.get_git_status = lambda self: None
        # The only WebSocket clients here have already passed loopback/token validation.
        server.EventHandler.has_remote_clients = classmethod(lambda cls: bool(cls.clients))
        from android_position_clock import install as install_position_clock
        install_position_clock(server)
        from android_startup_clock import install as install_startup_clock
        install_startup_clock(server)
        from android_start_audio import install as install_start_audio
        install_start_audio(picotalker.PicoTalkerDisplay, server.EventHandler)
        from android_narrator import install as install_narrator
        install_narrator(server, picochess, base)
        for cls in vars(server).values():
            if isinstance(cls, type) and "_get_web_audio_backend_setting" in vars(cls):
                cls._get_web_audio_backend_setting = (
                    lambda self: bool(self.shared.get("web_audio_backend_remote", False)))

        from android_chessnut_board import enabled as android_chessnut_enabled, install as install_android_chessnut
        from android_dgt_board import enabled as android_dgt_enabled, install as install_android_dgt
        from android_millennium_board import enabled as android_millennium_enabled, install as install_android_millennium
        from android_certabo_board import enabled as android_certabo_enabled, install as install_android_certabo
        board_type = "NOEBOARD"
        if android_chessnut_enabled(base, "chessnut-evo-bridge"):
            install_android_chessnut(picochess, base, "chessnut-evo-bridge", "Chessnut Evo")
            from android_chessnut_board import install_evo_lift_preview, install_evo_move_confirmation
            install_evo_move_confirmation(base)
            install_evo_lift_preview(mainloop, base)
            board_type = "CHESSNUT"
            server._active_eboard_name = lambda: "Chessnut Evo"
        elif android_certabo_enabled(base):
            install_android_certabo(picochess, base)
            board_type = "CERTABO"
        elif android_millennium_enabled(base):
            install_android_millennium(picochess, base)
            board_type = "CHESSLINK"
        elif android_dgt_enabled(base):
            install_android_dgt(picochess, base)
            board_type = "DGT"
        elif android_chessnut_enabled(base):
            from android_chessnut_board import install_evo_move_confirmation
            install_android_chessnut(picochess, base, state=lambda: getattr(_DAEMON, "state", None))
            install_evo_move_confirmation(base, "chessnut-bridge", destination_only=True)
            board_type = "CHESSNUT"
        # Johan's original web menu reads this key to highlight its current tile.
        # The Android preference remains authoritative for mode and reconnect.
        from utilities import write_picochess_ini
        from configobj import ConfigObj
        if ConfigObj(str(base / "picochess.ini")).get("board-type") != board_type.lower():
            write_picochess_ini("board-type", board_type.lower())
        sys.argv = ["picochess", "--web-server", str(port or 65530),
                    "--board-type", board_type, "--window-control-backend", "none",
                    "--engine", str(active_engine), "--tutor-engine", str(tutor),
                    "--log-file", "picochess-android.log", "--log-level", "info"]
        if saved_retro or saved_oex_unavailable:
            # Do not apply a saved optional level to the temporary boot engine. The
            # original INI retains both fields even when the ROM is absent.
            sys.argv.extend(("--engine-level", "None"))
        try:
            asyncio.run(_main(picochess, launcher, stockfish, engine_dir / "a-stockf.uci"))
        except asyncio.CancelledError:
            return
    except Exception:
        (base / "startup-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
