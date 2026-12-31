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

_LOCK = threading.Lock()
_LOOP = _TASK = _DAEMON = None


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


def _unpack(base, archive):
    digest = hashlib.sha256()
    with archive.open("rb") as f:
        for chunk in iter(lambda: f.read(262144), b""):
            digest.update(chunk)
    core = base / ("core-" + digest.hexdigest()[:16])
    if not core.exists():
        temp = core.with_suffix(".tmp")
        if temp.exists():
            shutil.rmtree(temp)
        temp.mkdir()
        _safe_unpack(archive, temp)
        temp.rename(core)
    # Private mutable data survives a change of embedded upstream commit.
    for name in ("games", "logs"):
        dest = base / name
        dest.mkdir(exist_ok=True)
        mount = core / name
        if not mount.is_symlink():
            if mount.is_dir():
                shutil.rmtree(mount)
            mount.symlink_to(dest, target_is_directory=True)
    config = base / "picochess.ini"
    if not config.exists():
        book = "books/h-varied.bin" if (core / "books/h-varied.bin").is_file() else "books/a-nobook.bin"
        config.write_text("language = en\ntheme = light\nuser-voice = en:christina\ncomputer-voice = en:christina\n"
                          "web-speech-local = true\nweb-audio-backend-remote = true\n"
                          "time = 1\nbook = "+book+"\n", encoding="utf-8")
    if not (core / "picochess.ini").exists():
        (core / "picochess.ini").symlink_to(config)
    return core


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


def run(private_dir, archive_path, port, token, stockfish_path, launcher):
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
        core = _unpack(base, Path(archive_path))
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
            dos_assets = prepare_assets(base)
            if dos_assets is not None:
                dos = DosBridge(base,dos_assets)
                dos.engine_dir = engine_dir
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Optional private DOS runtime unavailable")
        active_engine = executable
        retro_at_start = None
        saved_retro = False
        if hasattr(launcher, "scanOex"):
            from android_oex import Imports
            from configobj import ConfigObj
            imports = Imports(base, engine_dir, launcher)
            imports.pgn = pgn
            if dos is not None:
                imports.dos = dos
                dos.imports = imports
            try:
                imports.scan()
            except Exception:
                # Missing or temporarily unavailable Android package discovery
                # must never stop the built-in engine and ordinary PicoChess.
                import logging
                logging.getLogger(__name__).exception("OEX startup discovery unavailable")
            if hasattr(launcher, "scanRetro") and hasattr(launcher, "openRetroEngine"):
                from android_retro import Retro, saved_machine
                imports.retro = Retro(launcher, engine_dir)
                try:
                    imports.retro.status = imports.retro.scan()
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Retro startup discovery unavailable")
            imports.install_provider()
            saved = ConfigObj(str(base / "picochess.ini"))
            active_engine = imports.preferred_engine(saved, executable)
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
        picochess._listen_web_app = lambda app, requested: _listen(app, int(port), token, ready, imports, games, session)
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
        if retro_at_start is not None:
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
        if saved_retro:
            # Do not apply a Boris level to the temporary boot engine. The
            # original INI retains both fields even when the ROM is absent.
            sys.argv.extend(("--engine-level", "None"))
        try:
            asyncio.run(_main(picochess, launcher, stockfish, engine_dir / "a-stockf.uci"))
        except asyncio.CancelledError:
            return
    except Exception:
        (base / "startup-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
