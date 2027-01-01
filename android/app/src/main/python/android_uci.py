"""Feed Android Java process pipes into the original python-chess UCI protocol."""
from android_messages import message
import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
from hashlib import sha256
import re
from pathlib import Path

log = logging.getLogger(__name__)
_signed_metadata_discovery=None


class OexProbeError(RuntimeError):
    """A safe, phase-specific diagnostic for the engine picker."""


async def open_oex(launcher, id, launch=None, timeout=5):
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(None, launch or launcher.openOexEngine, id)
    try:
        return await asyncio.wait_for(asyncio.shield(future), timeout)
    except (TimeoutError, asyncio.CancelledError):
        # A Java launch cannot be cancelled by cancelling its Python waiter.
        def close_late(done):
            try:
                process = done.result()
            except Exception:
                return
            loop.run_in_executor(None, process.stop, True)
        future.add_done_callback(close_late)
        raise



def create_artwork_capture(launcher, provider, capabilities=frozenset()):
    """Optional OEX view; discovery is not part of the UCI launch contract."""
    if provider is not None:
        try:
            if (getattr(launcher, "viewerNeedsTelemetry", lambda _: True)(provider)
                    and getattr(launcher, "viewerLevelConfig", lambda _: None)(provider)):
                from android_uci_artwork import UciArtwork
                return UciArtwork(pioneer_fun='structured-position-telemetry-v1' in capabilities)
        except Exception:
            log.warning("Optional UCI artwork capture unavailable")
    return None


def create_heritage_view(launcher,provider):
    try:
        return bool(provider is not None and getattr(launcher,"viewerIsHeritage",lambda _:False)(provider))
    except Exception:
        return False


def bound_viewer(launcher, provider, process_revision):
    """Never attach presentation metadata from a replacement APK to an old child."""
    disabled = (False, frozenset(), None)
    if provider is None or not process_revision:return disabled
    try:
        if str(launcher.engineRevision(provider)) != process_revision:return disabled
        from android_viewer_capabilities import resolve
        heritage = create_heritage_view(launcher,provider)
        caps = resolve(launcher,provider)
        artwork = create_artwork_capture(launcher,provider,caps)
        if str(launcher.engineRevision(provider)) != process_revision:return disabled
        return heritage, caps, artwork
    except Exception:
        return disabled


async def bound_viewer_async(lane,launcher,provider,process_revision,timeout=5):
    """Optional package/asset inspection must never freeze the host's UI
    event loop or attach metadata received after the launch timed out."""
    disabled=(False,frozenset(),None)
    if provider is None or not process_revision:return disabled
    try:
        return await lane.read_async(timeout,key=(provider,process_revision),
                    call=lambda:bound_viewer(launcher,provider,process_revision))
    except TimeoutError:
        log.warning("Optional OEX artwork metadata did not respond for %s",provider)
        return disabled



class AndroidTransport:
    def __init__(self, process, protocol, artwork=None, provider=None, *, verified_heritage=False, capabilities=frozenset()):
        self._loop = asyncio.get_running_loop()
        self._process = process
        self._protocol = protocol
        self._artwork = artwork
        from android_historic_art import HistoricCapture
        from android_viewer_capabilities import historic_protocol
        role=historic_protocol(capabilities) if verified_heritage else None
        self._historic = HistoricCapture(role,self._loop,lambda b:protocol.pipe_data_received(1,b)) if role else None
        from android_turk_order import TurkCapture
        if verified_heritage and 'presentation-order-v1' in capabilities:
            self._historic=TurkCapture(self._loop,lambda b:protocol.pipe_data_received(1,b))
        self._returncode = None
        self._closed = False
        self._writes = asyncio.Queue(maxsize=64)
        self._failure = None
        self._tasks = []
        # stdout, stderr and wait may all block for the life of this child.
        # Reserve a separate fourth worker for writing; leave asyncio's shared
        # default pool free for scan, process launch, stop, and application I/O.
        self._io = ThreadPoolExecutor(max_workers=4, thread_name_prefix="uci-pipes")
        protocol.connection_made(self)
        self._tasks.append(self._loop.create_task(self._supervise()))

    def _capture(self, direction, payload):
        if self._artwork is not None:
            try:
                self._artwork.feed(direction, payload)
            except Exception:
                # A failed optional viewer must never stop engine I/O, even
                # on a display-less installation. Do not log engine payload.
                self._artwork = None
                log.warning("Optional UCI artwork capture disabled")

    def get_pipe_transport(self, fd):
        return self if fd == 0 else None

    def write(self, data):
        if self._closed or self._returncode is not None:
            return
        try:
            self._writes.put_nowait(bytes(data))
            self._capture("in", bytes(data))
            if self._historic:self._historic.input(bytes(data))
        except asyncio.QueueFull:
            self._failure = RuntimeError("UCI input queue overflow")
            self.kill()

    def get_pid(self):
        # For protocol logging only. Never use as an operating-system PID.
        return 0

    def get_returncode(self):
        return self._returncode

    def is_closing(self):
        return self._closed or self._returncode is not None

    def close(self):
        self.kill()

    def terminate(self):
        self._schedule_stop(False)

    def kill(self):
        self._schedule_stop(True)

    def _schedule_stop(self, force):
        if self._returncode is not None or (self._closed and not force):
            return
        self._closed = True
        if self._historic:self._historic.discard()
        self._loop.create_task(asyncio.to_thread(self._process.stop, force))

    async def _reader(self, fd):
        try:
            while True:
                data = await self._loop.run_in_executor(self._io, self._process.read, fd)
                if data is None or len(data) == 0:
                    if fd==1 and self._historic:self._historic.eof()
                    return
                # JNI's 'byte' is signed; normalize payload bytes before python-chess framing.
                payload = bytes((n & 255 for n in data))
                if fd == 1:
                    self._capture("out", payload)
                if fd==1 and self._historic:self._historic.output(payload)
                else:self._protocol.pipe_data_received(fd, payload)
        except Exception as exc:
            self._failure = exc
            self.kill()

    async def _writer(self):
        try:
            while True:
                data = await self._writes.get()
                # Text UCI protocol; a complete command line arrives by write().
                await self._loop.run_in_executor(self._io, self._process.writeUtf8, data.decode("utf-8"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._failure = exc
            self.kill()

    async def _supervise(self):
        writer = self._loop.create_task(self._writer())
        readers = [self._loop.create_task(self._reader(fd)) for fd in (1, 2)]
        code = -1
        try:
            code = int(await self._loop.run_in_executor(self._io, self._process.waitForExit))
            # Exit and pipe EOF have independent order. Drain before notifying python-chess.
            await asyncio.wait_for(asyncio.gather(*readers), 2)
        except (Exception, asyncio.CancelledError) as exc:
            self._failure = self._failure or exc
            self.kill()
        finally:
            writer.cancel()
            await asyncio.gather(writer, *readers, return_exceptions=True)
            self._io.shutdown(wait=False, cancel_futures=True)
            self._returncode = code
            self._closed = True
            self._protocol.process_exited()
            self._protocol.connection_lost(self._failure)


async def probe_oex(launcher, id):
    try:
        process = await open_oex(launcher, id)
    except TimeoutError as exc:
        raise OexProbeError(message(launcher, 'Android did not start this OEX engine within 5 seconds.', 'Android hat diese OEX-Engine nicht innerhalb von 5 Sekunden gestartet.')) from exc
    except Exception as exc:
        raise OexProbeError(message(launcher, "Android could not execute this package's OEX binary.", 'Android konnte das OEX-Programm aus diesem Paket nicht ausführen.')) from exc
    return await _probe_process(process, launcher, provider_id=id)


async def probe_stockfish(launcher, path):
    process = await asyncio.wait_for(asyncio.to_thread(launcher.openEngine, str(path)), 5)
    return await _probe_process(process, launcher, check_depth=False)


async def _probe_process(process, launcher, check_depth=True, provider_id=None):
    from uci.engine import CooperativeUciProtocol
    from android_levels import capabilities, levels
    protocol = CooperativeUciProtocol()
    protocol.output_label = "OEX import"
    transport = AndroidTransport(process, protocol)
    try:
        for response, action, seconds in (("uciok", protocol.initialize, 8),
                                          ("readyok", protocol.ping, 5)):
            try:
                await asyncio.wait_for(action(), seconds)
            except TimeoutError as exc:
                raise OexProbeError(message(launcher, f'Engine did not send {response} within {seconds} seconds.', f'Die Engine hat {response} nicht innerhalb von {seconds} Sekunden gesendet.')) from exc
            except Exception as exc:
                raise OexProbeError(message(launcher, f'Engine stopped or broke its UCI pipe before {response}.', f'Die Engine wurde vor {response} beendet oder hat ihre UCI-Verbindung unterbrochen.')) from exc
        caps = capabilities(protocol.options)
        if provider_id:
            from provider_presets import read_signed_presets, catalog_revision
            def signed_caps():
                # This very process must match the installed executable when
                # recording the install stamp; an update during probe is not cached.
                revision = str(process.engineRevision())
                installation = catalog_revision(launcher, provider_id)
                if str(launcher.engineRevision(provider_id)) != revision:
                    raise ValueError("package changed during probe")
                data = read_signed_presets(launcher, provider_id, revision, protocol) or {}
                if (str(launcher.engineRevision(provider_id)) != revision
                        or catalog_revision(launcher, provider_id) != installation):
                    raise ValueError("package changed during probe")
                return dict(data, catalog_revision=installation)
            try:
                from android_launch import ReadOnlyDiscovery
                global _signed_metadata_discovery
                if _signed_metadata_discovery is None:_signed_metadata_discovery=ReadOnlyDiscovery()
                caps.update(await _signed_metadata_discovery.read_async(
                    5,key=(id(launcher),provider_id,id(process)),call=signed_caps))
            except Exception:
                log.exception("Provider presets unavailable; retaining normal generated levels")
                caps["provider_errors"]={"Metadata":"Could not validate signed provider metadata; normal UCI levels retained."}
        engine_name = protocol.id.get("name")
        if isinstance(engine_name, str) and engine_name.strip():
            caps["uci_name"] = engine_name[:160]
        if check_depth and len(levels(caps)) == 1:
            import chess
            from chess.engine import INFO_BASIC, Limit
            board = chess.Board()
            board.push_uci("e2e4")
            try:
                reply = await asyncio.wait_for(
                    protocol.play(board, Limit(depth=1), info=INFO_BASIC), 2)
                if reply.move in board.legal_moves and reply.info.get("depth") == 1:
                    caps["verified_search_depth"] = True
            except Exception:
                log.info("The OEX engine did not establish finite depth support; keeping Default")
        return caps
    finally:
        try:
            await asyncio.wait_for(protocol.quit(), 1)
        except Exception:
            pass
        finally:
            transport.close()


def verified_syzygy_path(directory):
    """Recognize a provisioned private pack and cheaply confirm its known pair.

    Provisioning verifies the full SHA256SUMS list before publishing this directory.
    Here we spot-check the small KQvK pair rather than re-hash up to a GB at app start.
    """
    if directory is None:
        return None
    directory = Path(directory)
    known = {"KQvK.rtbw": bytes.fromhex("71e8235d"),
             "KQvK.rtbz": bytes.fromhex("d7660ca5")}
    try:
        marker = directory / "SHA256SUMS"
        if directory.is_symlink() or marker.is_symlink() or not marker.is_file():
            return None
        with marker.open("rb") as stream:
            manifest = stream.read(128_001)
        if len(manifest) > 128_000:
            return None
        digests = {}
        for line in manifest.splitlines():
            match = re.fullmatch(rb"([0-9a-fA-F]{64}) [ *](?:\./)?(KQvK\.rtb[wz])", line)
            if match:
                digest, name = (part.decode("ascii") for part in match.groups())
                if name in digests:
                    return None
                digests[name] = digest.lower()
        if digests.keys() != known.keys():
            return None
        for name, digest in digests.items():
            table = directory / name
            if table.is_symlink() or not table.is_file():
                return None
            with table.open("rb") as stream:
                contents = stream.read(262_145)
            if (not 16 <= len(contents) <= 262_144 or not contents.startswith(known[name])
                    or sha256(contents).hexdigest() != digest):
                return None
        return str(directory.resolve())
    except (OSError, ValueError):
        return None


async def configure_bundled_syzygy(protocol, directory):
    if directory and "SyzygyPath" in protocol.options:
        await protocol.configure({"SyzygyPath": directory})
        # Drain the configure command before the first search or tutor analysis.
        await protocol.ping()


def install(launcher, allowed_files, oex_imports=None, *, syzygy_directory=None, dos=None, pgn=None):
    from uci.engine import UciEngine, CooperativeUciProtocol, PlayingContinuousAnalysis

    allowed = {str(Path(x).resolve()) for x in allowed_files}
    if not allowed:
        raise ValueError("No Android UCI engines configured")

    syzygy_path = verified_syzygy_path(syzygy_directory)
    retro = getattr(oex_imports, "retro", None)
    original_force_kill = UciEngine._force_kill_transport
    from android_launch import ReadOnlyDiscovery
    viewer_metadata_discovery=ReadOnlyDiscovery()

    async def force_kill(self):
        if getattr(self, "_android_retro_transport", False) or getattr(self, "_android_dos_transport", False) or getattr(self, "_android_pgn_transport", False):
            if self.transport:
                self.transport.kill()
                await self._wait_for_transport_exit(3.0)
            return
        return await original_force_kill(self)

    async def open_local(self):
        file = str(Path(self.file).resolve())
        rid = retro.launch_id_for(file) if retro else None
        did = dos.launch_id_for(file) if dos else None
        pid = pgn.launch_id_for(file) if pgn else None
        self._android_pgn_transport = bool(pid)
        self._android_dos_transport = bool(did)
        id = oex_imports.launch_id_for(file) if oex_imports else None
        self._android_retro_transport = bool(rid)
        self._android_retro_artwork_available = False
        if pid:
            process = pgn.open()
        elif did:
            process = dos.open(did)
        elif rid:
            menu = retro.menu
            artwork = bool(menu.get_engine_rdisplay()) if menu is not None else False
            sound = bool(menu.get_engine_rsound()) if menu is not None else False
            process = await open_oex(launcher, rid,
                                     launch=lambda key: launcher.openRetroEngine(key, artwork, sound), timeout=12)
        elif self.is_mame:
            raise RuntimeError("MAME profile is not in the Android Retro catalog")
        elif id is not None:
            process = await open_oex(launcher, id)
        elif file in allowed:
            process = await asyncio.to_thread(launcher.openEngine, file)
        else:
            raise PermissionError("Engine not in Android's installed catalog")
        revision = getattr(process, "engineRevision", None)
        self._android_executable_revision = str(revision()) if revision else None
        if rid or did or pid:
            from chess.engine import UciProtocol
            self.engine = UciProtocol()
        else:
            self.engine = CooperativeUciProtocol()
            self.engine.output_label = self.whoami
            self.engine.discard_stopped_info = self.whoami == "best picotutor"
        try:
            self._android_heritage_view, self._android_viewer_capabilities, artwork = await bound_viewer_async(
                viewer_metadata_discovery,launcher,id,self._android_executable_revision)
        except BaseException:
            # No transport owns the native process yet; cancellation here must
            # not leave the private engine alive with unread pipes.
            asyncio.get_running_loop().run_in_executor(None,process.stop,True)
            raise
        self.transport = AndroidTransport(process, self.engine, artwork, id,
                                          verified_heritage=self._android_heritage_view, capabilities=self._android_viewer_capabilities)
        try:
            await asyncio.wait_for(self.engine.initialize(), 82 if rid else (100 if did == "gambit-dos-original" else (45 if did else 10)))
            if rid:
                self._android_retro_artwork_available = bool(process.hasArtworkView())
            if id is not None:
                from android_engine_view import install_own_book
                install_own_book(self, oex_imports, id)
            if not rid and not did and id is None and file in allowed:
                await asyncio.wait_for(configure_bundled_syzygy(self.engine, syzygy_path), 5)
        except BaseException:
            self.transport.close()
            raise

    filter_options = UciEngine.filter_options
    def filter_android_options(self, wanted, allowed):
        options = filter_options(self, wanted, allowed)
        if oex_imports is not None and oex_imports.launch_id_for(Path(self.file).resolve()):
            # Overlay is consumed by the Android host, never sent to the desktop wrapper.
            for name in list(options):
                if name.casefold() == "overlay":
                    del options[name]
        return options

    UciEngine.filter_options = filter_android_options
    UciEngine._open_local_engine = open_local
    UciEngine._force_kill_transport = force_kill
    from android_depth_limit import install_depth_limit
    install_depth_limit(UciEngine, PlayingContinuousAnalysis)
