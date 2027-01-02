"""Android session pause building block; no desktop or board transport changes.

The caller must serialize this with game events and must not invoke this for a
stateful retro emulator.  Its native pause mechanism is handled separately.
"""
from dataclasses import dataclass, replace
import asyncio
import time


class PauseError(RuntimeError):
    """The playing state could not safely be suspended or restored."""


@dataclass(frozen=True)
class Checkpoint:
    game_generation: int
    fen: str
    moves: tuple
    user_move_revision: int
    mode: object
    pending_move: object
    engine: object
    clock: object
    clock_running: bool
    restart_search: bool
    tutor_should_run: bool
    retro: bool

    def matches(self, core):
        state = core.state
        return (state.game_generation == self.game_generation
                and state.get_fen() == self.fen
                and tuple(state.game.move_stack) == self.moves
                and state.user_move_revision == self.user_move_revision
                and state.interaction_mode == self.mode
                and state.done_computer_fen == self.pending_move
                and core.engine is self.engine
                and state.time_control is self.clock)


class SessionPause:
    """Pause an ordinary UCI session without replacing its board, clock or engine.

    This is the core building block, not yet the Android app lifecycle handler.
    Only a caller that has quiesced incoming events may use it.
    """
    def __init__(self, core):
        self.core = core
        self.checkpoint = None
        self._ready = False
        self._lock = asyncio.Lock()

    @property
    def paused(self):
        return self.checkpoint is not None

    async def pause(self, *, allow_retro=False, search_inflight=False, pause_at=None):
        async with self._lock:
            if self.checkpoint is not None:
                if self._ready:
                    return self.checkpoint
                return await self._finish_pause(pause_at)
            core, state = self.core, self.core.state
            retro = core.emulation_mode()
            if retro and not allow_retro:
                raise PauseError("Retro requires its native pause mechanism")
            if core.online_mode() or core.pgn_mode():
                raise PauseError("Non-local playing modes require separate handling")
            if state.time_control is None or core.engine is None:
                raise PauseError("Game is not initialized")

            running = state.time_control.internal_running()
            restart_search = (not retro and core.eng_plays() and state.game_started
                              and state.is_not_user_turn() and not state.done_computer_fen
                              and not state.game_declared and not state.game.is_game_over()
                              and (core.engine.is_thinking() or running or search_inflight))
            tutor = state.picotutor
            cp = Checkpoint(state.game_generation, state.get_fen(),
                            tuple(state.game.move_stack), state.user_move_revision,
                            state.interaction_mode, state.done_computer_fen,
                            core.engine, state.time_control, running,
                            bool(restart_search), bool(tutor and tutor._should_run_tutor()), bool(retro))
            self.checkpoint = cp
            self._ready = False
            if restart_search:
                state.engine_search_revision += 1
            return await self._finish_pause(pause_at)

    async def _finish_pause(self, pause_at=None):
        """Retry only quiescence of the same captured game; never refund twice
        or invalidate a second search revision after a failed stop."""
        cp=self.checkpoint
        core,state=self.core,self.core.state
        if not cp.matches(core):
            raise PauseError("Position changed during pause")
        if state.time_control.internal_running():
            refund=max(0.0,time.time()-pause_at) if pause_at is not None else 0.0
            await state.stop_clock(refund_seconds=refund)
        if cp.clock_running:
            cp.clock.clock_time.update(cp.clock.internal_time)
        if not cp.retro and not await core.stop_search():
            raise PauseError("Engine did not reach idle; retry pause before resuming")
        if state.picotutor:
            await state.picotutor.stop()
        if not cp.matches(core):
            raise PauseError("Position changed during pause")
        self._ready=True
        return cp

    async def resume(self):
        async with self._lock:
            cp = self.checkpoint
            if cp is None:
                return False
            core, state = self.core, self.core.state
            if not self._ready:
                raise PauseError("Pause did not reach a safe idle state")
            if not cp.matches(core) or (not cp.retro and not core.engine.is_waiting()):
                raise PauseError("Session changed or engine is not idle")
            if state.time_control.internal_running():
                raise PauseError("Unexpected running clock during pause")
            if cp.tutor_should_run:
                tutor = state.picotutor
                if tutor and tutor._should_run_tutor():
                    await tutor.start()
            if not cp.matches(core):
                raise PauseError("Session changed during resume")
            if cp.restart_search:
                # The original think() emits a new search revision and
                # retains the board, history and remaining clock time.
                task = asyncio.create_task(core.think(None))
                core.non_main_tasks.add(task)
                task.add_done_callback(core.non_main_tasks.discard)
            else:
                if not cp.retro:
                    await core._start_or_stop_analysis_as_needed()
                if cp.clock_running and not state.game_declared and not state.game.is_game_over():
                    await state.start_clock()
            self.checkpoint = None
            self._ready = False
            return True


class LifecycleGate:
    """Android-only, authenticated session transition around the existing event loop.

    Suppress new game input during a real background transition; in-flight
    moves finish their commit or stop at the existing search revision boundary.
    The internal artwork buttons never invoke this controller.
    """
    def __init__(self, core, base, retro_paused=lambda: False, request_retro_pause=lambda _value: False):
        self.core = core
        self.base = base
        self.retro_paused = retro_paused
        self.request_retro_pause = request_retro_pause
        self.pause_state = SessionPause(core)
        self.lock = asyncio.Lock()
        self.gated = False
        self.active = set()
        self.thinking = set()
        self.clock_requested = False
        self.deferred_search = False
        self.latest_fen = None
        self.best_move = None
        self.connection_event = None
        self.native_before = None
        self.resume_task = None
        self.core.state._android_lifecycle = self

    def native_board(self):
        from android_chessnut_board import read_snapshot
        for bridge in ("chessnut-evo-bridge", "chessnut-bridge", "dgt-bridge",
                       "millennium-bridge", "certabo-bridge"):
            row = read_snapshot(self.base.parent / bridge / "board.json")
            if row.get("enabled") is True:
                return (bridge, row.get("mode"), row.get("fen"))
        return None

    async def _drain(self, *, allow_think, seconds):
        limit = asyncio.get_running_loop().time() + seconds
        while self.active.difference(self.thinking if allow_think else ()):
            if asyncio.get_running_loop().time() >= limit:
                raise PauseError("A PicoChess event did not reach a safe transition point")
            await asyncio.sleep(.025)

    async def pause(self, pause_at=None):
        async with self.lock:
            if self.gated and self.pause_state.paused:
                cp = await self.pause_state.pause(pause_at=pause_at)
                await self._drain(allow_think=cp.retro, seconds=5)
                if self.deferred_search or self.clock_requested:
                    self.pause_state.checkpoint=replace(cp,
                        restart_search=cp.restart_search or self.deferred_search,
                        clock_running=cp.clock_running or self.clock_requested)
                return self.pause_state.checkpoint
            self.gated = True
            self.clock_requested = self.deferred_search = False
            self.latest_fen = self.best_move = self.connection_event = None
            self.native_before = self.native_board()
            try:
                # A normal active search runs inside think() and will drain
                # after the revision invalidation. Do not wait for a long search.
                await self._drain(allow_think=True, seconds=8)
                retro = self.core.emulation_mode()
                if retro:
                    # The worker must have acknowledged the native pause;
                    # never send the ordinary UCI stop to a stateful machine.
                    if not self.request_retro_pause(True):
                        raise PauseError("MAME worker is not ready to pause")
                    limit = asyncio.get_running_loop().time() + 3
                    while not self.retro_paused():
                        if asyncio.get_running_loop().time() >= limit:
                            raise PauseError("MAME worker has not confirmed pause")
                        await asyncio.sleep(.05)
                cp = await self.pause_state.pause(allow_retro=retro, search_inflight=bool(self.thinking), pause_at=pause_at)
                await self._drain(allow_think=retro, seconds=5)
                if not cp.matches(self.core):
                    raise PauseError("Board changed during pause")
                if self.deferred_search or self.clock_requested:
                    self.pause_state.checkpoint = replace(
                        cp, restart_search=cp.restart_search or self.deferred_search,
                        clock_running=cp.clock_running or self.clock_requested)
                return self.pause_state.checkpoint
            except Exception:
                # Before a safe checkpoint has been taken, don't trap the
                # game behind a gate. After a partial pause, refuse unsafe
                # automatic restart and retain the diagnostic.
                if not self.pause_state.paused:
                    if self.core.emulation_mode():
                        self.request_retro_pause(False)
                    self.gated = False
                raise

    async def resume(self):
        async with self.lock:
            if not self.gated:
                return False
            before, current = self.native_before, self.native_board()
            if before and before[1] == "connected" and current != before:
                raise PauseError("Restore the physical board position and connection")
            cp = self.pause_state.checkpoint
            if cp is not None and not self.pause_state._ready:
                cp = await self.pause_state.pause()
                await self._drain(allow_think=cp.retro, seconds=5)
                if self.deferred_search or self.clock_requested:
                    self.pause_state.checkpoint=replace(cp,
                        restart_search=cp.restart_search or self.deferred_search,
                        clock_running=cp.clock_running or self.clock_requested)
            retro = bool(cp and cp.retro)
            await self._drain(allow_think=retro,seconds=5)
            if cp is not None and not cp.matches(self.core):
                raise PauseError("Session changed before resume")
            self.resume_task = asyncio.current_task()
            try:
                if retro:
                    if not self.request_retro_pause(False):
                        raise PauseError("MAME worker is not ready to resume")
                    limit = asyncio.get_running_loop().time() + 3
                    while self.retro_paused():
                        if asyncio.get_running_loop().time() >= limit:
                            raise PauseError("MAME worker has not confirmed resume")
                        await asyncio.sleep(.05)
                restored = await self.pause_state.resume()
            except Exception:
                if retro:self.request_retro_pause(True)
                raise
            finally:
                self.resume_task = None
            self.gated = False
            # A MAME reply can already be in the event queue when the native
            # pause arrives. Keep it exactly once; ordinary stopped searches
            # are rejected by the upstream search revision check.
            for event in (self.connection_event, self.best_move):
                if event is not None:
                    from utilities import Observable
                    await Observable.fire(event)
            self.latest_fen = self.best_move = self.connection_event = None
            return restored

    def status(self):
        state = self.core.state
        tc = state.time_control
        return dict(paused=self.gated, ready=self.pause_state._ready,
                    fen=state.get_fen(), moves=len(state.game.move_stack),
                    clock_running=bool(tc and tc.internal_running()),
                    thinking=bool(self.core.engine and self.core.engine.is_thinking()),
                    seconds=dict(tc.internal_time) if tc else {},
                    search_revision=state.engine_search_revision)


def install(MainLoop, State, base, retro_paused=lambda: False, request_retro_pause=lambda _value: False):
    from dgt.api import Event

    def controller(core):
        instance = getattr(core, "_android_lifecycle", None)
        if instance is None:
            instance = LifecycleGate(core,base,retro_paused,request_retro_pause)
            core._android_lifecycle = instance
        return instance

    original_event = MainLoop.process_main_events
    original_think = MainLoop.think
    original_analyse = MainLoop.analyse
    original_start_clock = State.start_clock

    async def event(core, item):
        gate = controller(core)
        if gate.gated and not isinstance(item, Event.SHUTDOWN):
            if isinstance(item, Event.FEN):
                gate.latest_fen = item
            elif isinstance(item, Event.BEST_MOVE):
                gate.best_move = item
            elif isinstance(item, (Event.BOARD_CONNECTION_LOST, Event.BOARD_CONNECTION_RESTORED)):
                gate.connection_event = item
            return
        task = asyncio.current_task()
        gate.active.add(task)
        try:
            return await original_event(core,item)
        finally:
            gate.active.discard(task)

    async def think(core,*args,**kwargs):
        gate = controller(core)
        if gate.gated:
            gate.deferred_search = True
            return
        task = asyncio.current_task()
        gate.thinking.add(task)
        try:
            return await original_think(core,*args,**kwargs)
        finally:
            gate.thinking.discard(task)

    async def analyse(core,*args,**kwargs):
        gate = controller(core)
        if gate.gated:
            return None
        task = asyncio.current_task()
        add = task not in gate.active
        if add:
            gate.active.add(task)
        try:
            return await original_analyse(core,*args,**kwargs)
        finally:
            if add:
                gate.active.discard(task)

    async def start_clock(state,*args,**kwargs):
        gate = getattr(state,"_android_lifecycle",None)
        if gate is not None and gate.gated and asyncio.current_task() is not gate.resume_task:
            gate.clock_requested = True
            return
        return await original_start_clock(state,*args,**kwargs)

    MainLoop.process_main_events = event
    MainLoop.think = think
    MainLoop.analyse = analyse
    State.start_clock = start_clock
    return controller


def install_routes(app, daemon, controller):
    import json
    from tornado import web

    class SessionHandler(web.RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control","no-store")

        def gate(self):
            core = daemon()
            if core is None or core.engine is None or core.state.time_control is None:
                raise web.HTTPError(503)
            return controller(core)

        def get(self):
            self.write(self.gate().status())

        async def post(self):
            try:
                value = json.loads(self.request.body)
                if type(value) is not dict or not {"paused"} <= set(value) <= {"paused","at"} or type(value["paused"]) is not bool:
                    raise ValueError()
                pause_at=None
                if "at" in value:
                    if type(value["at"]) is not int or value["at"] < 0:raise ValueError()
                    candidate=value["at"]/1000
                    if 0<=time.time()-candidate<7*86400:pause_at=candidate
            except (ValueError,TypeError):
                raise web.HTTPError(400)
            gate = self.gate()
            try:
                if value["paused"]:
                    await gate.pause(pause_at)
                else:
                    await gate.resume()
            except PauseError as e:
                self.set_status(409)
                self.write({"ok":False,"error":str(e),**gate.status()})
                return
            self.write({"ok":True,**gate.status()})

    app.add_handlers(r"127\.0\.0\.1", [(r"/android/session", SessionHandler)])
