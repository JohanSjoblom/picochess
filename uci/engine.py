# Copyright (C) 2013-2018 Jean-Francois Romang (jromang@posteo.de)
#                         Shivkumar Shivaji ()
#                         Jürgen Précour (LocutusOfPenguin@posteo.de)
#                         Johan Sjöblom (messier109@gmail.com)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

from __future__ import annotations

import ast
import asyncio
from asyncio import CancelledError
from collections import deque
from dataclasses import dataclass
import os
import re
import signal
import traceback
from typing import Any, Optional, Iterable, Awaitable, Callable, Mapping
import logging
import configparser
import copy
from pathlib import Path

import asyncssh  # type: ignore

import chess.engine  # type: ignore
from chess.engine import InfoDict, Limit, UciProtocol, AnalysisResult, PlayResult, EngineTerminatedError
from chess import Board  # type: ignore
from uci.architecture import local_engine_directory
from uci.rating import Rating, Result
from utilities import write_picochess_ini

MAX_ANALYSIS_ATTEMPTS = 2  # Allow one retry after a naturally completed watching search.
FLOAT_ANALYSIS_WAIT = 0.1  # save CPU in ContinuousAnalysis

# Safe math operations allowed in UCI_Elo expressions (e.g. "max(auto, 800)")
_SAFE_OPERATORS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.USub: lambda a: -a,
}
_SAFE_FUNCTIONS = {"max": max, "min": min, "abs": abs, "int": int}


def safe_eval_elo(expr: str) -> int:
    """Evaluate a simple math expression safely (no arbitrary code execution).

    Supports: numbers, +, -, *, /, //, max(), min(), abs(), int().
    Raises ValueError on anything else.
    """
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"invalid expression: {expr}") from e

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return int(node.value)
        if isinstance(node, ast.BinOp):
            op_fn = _SAFE_OPERATORS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"unsupported operator: {type(node.op).__name__}")
            return op_fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp):
            op_fn = _SAFE_OPERATORS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"unsupported unary operator: {type(node.op).__name__}")
            return op_fn(_eval(node.operand))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCTIONS:
                raise ValueError(f"unsupported function call: {ast.dump(node.func)}")
            if node.keywords:
                raise ValueError("keyword arguments are not supported")
            args = [_eval(a) for a in node.args]
            try:
                return _SAFE_FUNCTIONS[node.func.id](*args)
            except (ArithmeticError, TypeError, ValueError) as e:
                raise ValueError(f"invalid {node.func.id}() arguments") from e
        raise ValueError(f"unsupported expression node: {type(node).__name__}")

    try:
        return int(_eval(tree))
    except ValueError:
        raise
    except (ArithmeticError, TypeError) as e:
        raise ValueError("invalid arithmetic expression") from e


# Seconds to wait for an engine to exit before escalating.
ENGINE_QUIT_TIMEOUT = 3.0  # waiting seconds for a normal engine to quit
ENGINE_TERMINATE_TIMEOUT = 2.0  # if not send SIGTERM and wait a bit
ENGINE_KILL_TIMEOUT = 1.0  # finally send SIGKILL, wait time gives OS some time
ENGINE_READY_POLL_TIMEOUT = 0.5  # short poll; a timeout does not make the ping safe to abandon
ENGINE_READY_DEADLINE = 5.0  # retire an engine that never completes its active readiness command
ENGINE_ANALYSER_CANCEL_TIMEOUT = 10.0  # allow bounded shutdown/restart cleanup after cancellation
REMOTE_ENGINE_CONNECT_TIMEOUT = 15.0  # ssh TCP connect, key exchange and login
REMOTE_ENGINE_INIT_TIMEOUT = 30.0  # after login: one budget to start the remote command and get uciok

UCI_ELO = "UCI_Elo"
UCI_ELO_NON_STANDARD = "UCI Elo"
UCI_ELO_NON_STANDARD2 = "UCI_Limit"

logger = logging.getLogger(__name__)


_MAME_CAPABILITY_PATTERN = re.compile(r"\(((?:pos|edit|info)(?:\+(?:pos|edit|info))*)\)")


@dataclass(frozen=True)
class AnalyserStopOutcome:
    """Result of one analyser stop without consulting shared stop flags."""

    completed: bool
    forced: bool = False


@dataclass(frozen=True)
class MameCapabilities:
    """Capabilities reported by the selected MAME Lua interface."""

    position: bool = False
    edit: bool = False
    info: bool = False

    @classmethod
    def from_engine_name(cls, engine_name: str) -> tuple[str, MameCapabilities]:
        """Parse Lua capability markers and return a clean engine name."""
        features = {
            feature
            for match in _MAME_CAPABILITY_PATTERN.finditer(engine_name)
            for feature in match.group(1).split("+")
        }
        clean_name = _MAME_CAPABILITY_PATTERN.sub("", engine_name).strip()
        return clean_name, cls(
            position="pos" in features,
            edit="edit" in features,
            info="info" in features,
        )

    def retro_info(self) -> str:
        """Return the compact feature text used by the Retro Info menu."""
        features = []
        if self.position:
            features.append("pos")
        if self.edit:
            features.append("edit")
        if self.info:
            features.append("info")
        if features == ["pos"]:
            return " position"
        if features == ["info"]:
            return " information"
        return " " + " + ".join(features) if features else " /"

    def as_dict(self) -> dict[str, bool]:
        """Return JSON-safe structured capability flags for display clients."""
        return {
            "position": self.position,
            "edit": self.edit,
            "info": self.info,
        }


class CooperativeUciProtocol(UciProtocol):
    """Parse engine output in ordered batches without monopolising the shared loop."""

    OUTPUT_BATCH_LINES = 8
    OUTPUT_BATCH_SECONDS = 0.005

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._output_chunks: deque[tuple[int, bytes, float]] = deque()
        self._output_task: asyncio.Task | None = None
        self._output_bytes = 0
        self._output_connection_lost: tuple[Exception | None] | None = None
        self._output_warning_at = 0.0
        self.output_label = "uci"
        self.discard_stopped_info = False
        self._stopped_tutor_search = False
        self._discarding_stopped_info_line = False

    def send_line(self, line):
        # PicoTutor has already snapshotted the position before it stops its
        # deep search. Its queued info cannot improve that move evaluation, but
        # can keep bestmove (and the next position) waiting behind many PVs.
        if self.discard_stopped_info:
            if line == "stop" and self.config.get("MultiPV", 1) > 1:
                self._stopped_tutor_search = True
            elif line.startswith("go "):
                self._stopped_tutor_search = False
        super().send_line(line)

    def pipe_data_received(self, fd, data):
        # Framing and PV parsing happen in the consumer, not in this I/O callback.
        if isinstance(data, str):
            data = data.encode("utf-8")
        # Keep ordinary single-PV searches on the original synchronous path.
        # During a MultiPV -> single-PV transition, drain queued output first:
        # new input must never overtake an earlier info/bestmove response.
        if self.config.get("MultiPV", 1) <= 1 and self._output_task is None:
            super().pipe_data_received(fd, data)
            return
        self._output_chunks.append((fd, data, self.loop.time()))
        self._output_bytes += len(data)
        if self._output_task is None:
            self._output_task = self.loop.create_task(self._drain_output(), name=f"uci-input:{self.output_label}")

    def connection_lost(self, exc):
        # bestmove/uciok may still be queued when the process exits. Deliver
        # received lines before python-chess terminates its active commands.
        if self._output_task is not None:
            self._output_connection_lost = (exc,)
        else:
            super().connection_lost(exc)

    async def _drain_output(self):
        batch_lines = 0
        batch_started = self.loop.time()
        try:
            while self._output_chunks:
                fd, data, received = self._output_chunks.popleft()
                age = self.loop.time() - received
                if self.loop.get_debug() and age >= 0.5 and self.loop.time() >= self._output_warning_at:
                    logger.warning(
                        "%s engine output queued %.3fs pending_bytes=%d",
                        self.output_label, age, self._output_bytes,
                    )
                    self._output_warning_at = self.loop.time() + 1.0
                # Feed one complete line at a time to the original parser. Its
                # per-fd buffer still owns any trailing fragment from earlier input.
                parts = data.split(b"\n")
                for index, part in enumerate(parts):
                    fragment = part + b"\n" if index < len(parts) - 1 else part
                    if not fragment:
                        continue
                    self._output_bytes -= len(fragment)
                    if self._stopped_tutor_search and fd == 1:
                        # A UCI line may span several transport reads. Include
                        # the base parser's partial line before deciding whether
                        # this is obsolete analysis output.
                        if self._discarding_stopped_info_line or (
                            self.buffer[1] + fragment
                        ).startswith(b"info "):
                            self.buffer[1].clear()
                            self._discarding_stopped_info_line = not fragment.endswith(b"\n")
                            batch_lines += 1
                            if (
                                batch_lines >= self.OUTPUT_BATCH_LINES
                                or self.loop.time() - batch_started >= self.OUTPUT_BATCH_SECONDS
                            ):
                                await asyncio.sleep(0)
                                batch_lines = 0
                                batch_started = self.loop.time()
                            continue
                    stopped_bestmove = (
                        self._stopped_tutor_search and fd == 1
                        and (self.buffer[1] + fragment).startswith(b"bestmove ")
                        and fragment.endswith(b"\n")
                    )
                    try:
                        super().pipe_data_received(fd, fragment)
                    except Exception as exc:
                        # Match asyncio's callback error reporting and continue
                        # draining subsequent lines instead of losing the batch.
                        self.loop.call_exception_handler({
                            "message": "exception while parsing engine output",
                            "exception": exc,
                            "protocol": self,
                            "transport": self.transport,
                        })
                    if stopped_bestmove:
                        self._stopped_tutor_search = False
                    batch_lines += 1
                    if (
                        batch_lines >= self.OUTPUT_BATCH_LINES
                        or self.loop.time() - batch_started >= self.OUTPUT_BATCH_SECONDS
                    ):
                        await asyncio.sleep(0)
                        batch_lines = 0
                        batch_started = self.loop.time()
        finally:
            self._output_task = None
            if self._output_connection_lost is not None:
                (connection_lost_exc,) = self._output_connection_lost
                self._output_connection_lost = None
                super().connection_lost(connection_lost_exc)


class TolerantUciProtocol(UciProtocol):
    """UCI protocol that drops pre-uciok info lines to avoid init chatter crashes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ready_seen = False

    def _line_received(self, line: str) -> None:
        if line.strip() in ("uciok", "readyok"):
            self._ready_seen = True
        if line.startswith("info") and not self._ready_seen:
            # Drop early info chatter (e.g. tablebase banners) before the engine is ready.
            logger.debug("tolerant uci: dropping pre-ready info line: %s", line)
            return
        logger.debug("tolerant uci: line: %s", line)
        super()._line_received(line)

    def pipe_data_received(self, fd, data):
        """Guard against protocol state glitches when receiving data."""
        super().pipe_data_received(fd, data)


class CooperativeTolerantUciProtocol(CooperativeUciProtocol, TolerantUciProtocol):
    """Preserve remote-engine init filtering while yielding between output batches."""


class EngineLease:
    """Coordinate exclusive access to a single engine analysis session."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._owner: str | None = None
        self._interrupt_event = asyncio.Event()
        self._requester: str | None = None

    async def acquire(self, owner: str, preempt: bool = False) -> None:
        """
        Acquire exclusive access for ``owner``.

        When ``preempt`` is True, request the current owner to stop and release.
        """
        if self._owner == owner:
            return

        requester = owner if preempt else None
        if requester:
            self._requester = requester
            self._interrupt_event.set()

        try:
            await self._lock.acquire()
        except Exception:
            if requester and self._requester == requester:
                self._requester = None
                self._interrupt_event.clear()
            raise

        self._owner = owner
        self._requester = None
        self._interrupt_event.clear()

    def release(self, owner: str) -> None:
        """Release the lease if ``owner`` currently holds it."""
        if owner != self._owner:
            return

        self._owner = None
        self._interrupt_event.clear()
        if self._lock.locked():
            self._lock.release()

    def interrupt_requested(self, owner: str) -> bool:
        """Return True if ``owner`` has been asked to release the lease."""
        return self._owner == owner and self._interrupt_event.is_set()

    async def wait_for_interrupt(self, owner: str, poll_interval: float = 0.02) -> bool:
        """Wait until ``owner`` is asked to release the lease or stops owning it."""
        while self._owner == owner:
            if self._interrupt_event.is_set():
                return True
            await asyncio.sleep(poll_interval)
        return False

    def owner(self) -> str | None:
        """Return the current lease owner (if any)."""
        return self._owner


class UciShell(object):
    """Hold local or remote UCI engine connection settings."""

    def __init__(
        self,
        hostname=None,
        username=None,
        key_file=None,
        password=None,
        windows=False,
        remote_home=None,
        known_hosts=None,
    ):
        super(UciShell, self).__init__()
        self.hostname = hostname
        self.username = username
        self.key_file = key_file
        self.password = password
        self.known_hosts = known_hosts
        self.remote_home = remote_home
        self.windows = windows

    def get(self):
        return self if self.hostname else None


class ContinuousAnalysis:
    """class for continous analysis from a chess engine"""

    def __init__(
        self,
        engine: UciProtocol,
        delay: float,
        loop: asyncio.AbstractEventLoop,
        engine_debug_name: str,
        engine_lease: EngineLease,
        recover_engine_cb: Callable[[str], Awaitable[bool]] | None = None,
    ):
        """
        A continuous analysis generator that runs as a background async task.

        :param delay: Time interval to do CPU saving sleep between analysis.
        """
        self.game: chess.Board | None = None  # latest position requested to be analysed
        self.limit_reached = False  # True when limit reached for position
        self.current_game: chess.Board | None = None  # latest position being analysed
        self.delay = delay
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._analysis_data: list[InfoDict] | None = None
        self.loop = loop  # main loop everywhere
        self.whoami = engine_debug_name  # picotutor or engine
        self.limit: Limit | None = None  # limit for analysis - set in start
        self.multipv: int | None = None  # multipv for analysis - set in start
        self._analysis_started_ts: float | None = None
        self._active_analysis: AnalysisResult | None = None
        self._ready_ping_task: asyncio.Task | None = None
        self._failure_reason: str | None = None
        self._last_stop_was_forced = False
        self._waiting_for_lease = False  # True while the task only waits for the engine lease
        self.lock = asyncio.Lock()
        self.engine: UciProtocol = engine
        self.game_id = self.current_game_id = 1
        self._bestmove: chess.Move | None = None
        self.engine_lease = engine_lease
        self._recover_engine_cb = recover_engine_cb
        if not self.engine:
            logger.error("%s ContinuousAnalysis initialised without engine", self.whoami)

    def set_game_id(self, game_id: int):
        """Set the current game identifier."""
        # current_game_id belongs to the cached search until the worker switches.
        self.game_id = game_id

    def is_limit_reached(self) -> bool:
        """return True if limit was reached for position being analysed"""
        return self.limit_reached

    async def _wait_for_engine_ready(self, timeout: float = 1.0) -> bool:
        """Poll readiness without cancelling python-chess's active ping command.

        ``False`` means that the ping is still pending. Actual protocol and
        engine failures propagate so the watching analyser can stop or recover.
        """
        if not self.engine:
            return False
        if self._ready_ping_task is None:
            self._ready_ping_task = self.loop.create_task(self.engine.ping())

            # A timed-out ping remains active so a late readyok can finish the
            # python-chess command cleanly. Consume its exception even if the
            # analyser is stopped or the engine is replaced before the next poll.
            def consume_exception(task: asyncio.Task) -> None:
                if not task.cancelled():
                    task.exception()

            self._ready_ping_task.add_done_callback(consume_exception)
        try:
            await asyncio.wait_for(asyncio.shield(self._ready_ping_task), timeout=timeout)
            self._ready_ping_task = None
            return True
        except asyncio.TimeoutError:
            logger.debug("%s engine readiness ping still pending", self.whoami)
            return False
        except CancelledError:
            # shield() leaves the protocol ping alive. Keep the reference so
            # _analyse_forever() can retire that protocol before releasing.
            raise
        except Exception:
            self._ready_ping_task = None
            raise

    async def _safe_stop(self, analysis, guard_window: float = 0.20, wait_timeout: float = 1.0) -> bool:
        """
        Safely stop analysis and wait for teardown to avoid CommandState.NEW:
        - use a small guard window only when the analysis command was started very recently
        - stop() is wrapped in try/except so an AssertionError on NEW state never
          prevents analysis.wait() from being called for a clean teardown
        - bound analysis.wait() so lease preemption cannot hang forever on a bad engine
        """
        clean_stop = True
        try:
            await self._send_guarded_stop(analysis, guard_window=guard_window)
            try:
                await asyncio.wait_for(analysis.wait(), timeout=wait_timeout)
            except asyncio.TimeoutError:
                logger.warning("%s analysis.wait() timed out after %.1fs", self.whoami, wait_timeout)
                clean_stop = False
            except Exception as e:
                logger.debug("%s analysis.wait() raised: %s", self.whoami, e)
                clean_stop = False
        except Exception as e:
            logger.debug("%s safe_stop failed: %s", self.whoami, e)
            clean_stop = False
        return clean_stop

    async def _send_guarded_stop(self, analysis, guard_window: float = 0.20) -> None:
        """Send stop after a small post-start guard window if needed."""
        if self._analysis_started_ts is not None and self.loop:
            elapsed = self.loop.time() - self._analysis_started_ts
            remaining = guard_window - elapsed
            if remaining > 0:
                await asyncio.sleep(remaining)
        try:
            analysis.stop()
        except Exception as e:
            logger.debug("%s analysis.stop() raised (CommandState not ready?): %s", self.whoami, e)

    async def _stop_when_preempted(self, analysis, guard_window: float = 0.20) -> None:
        """Send stop even before the first info packet when the lease is preempted."""
        interrupted = await self.engine_lease.wait_for_interrupt("continuous")
        if interrupted:
            await self._send_guarded_stop(analysis, guard_window=guard_window)

    async def _request_active_stop(self, guard_window: float = 0.20) -> bool:
        """Request stop on the live analysis session without waiting for the next info packet."""
        analysis = self._active_analysis
        if analysis is None:
            return False
        await self._send_guarded_stop(analysis, guard_window=guard_window)
        return True

    async def _handle_protocol_state_failure(self, exc: BaseException) -> bool:
        """Clear stale analyser state and try to restart the engine after protocol errors."""
        reason = f"continuous analysis protocol failure: {type(exc).__name__}: {exc}"
        self._failure_reason = reason
        self._bestmove = None
        self.limit_reached = False
        async with self.lock:
            self._analysis_data = None
        logger.warning("%s %s", self.whoami, reason)
        if not self._recover_engine_cb:
            return False
        try:
            recovered = await self._recover_engine_cb(reason)
        except Exception:
            logger.exception("%s failed while recovering from protocol failure", self.whoami)
            return False
        if recovered:
            self.clear_failure()
        return recovered

    async def _watching_analyse(self):
        """Internal function for continuous analysis in the background."""
        attempts = 0
        debug_once_limit = True
        debug_once_game = True
        self.limit_reached = False  # True when depth limit reached for position
        while self._running:
            try:
                if not self._game_analysable(self.game):
                    if debug_once_game:
                        logger.debug("%s no game to analyse", self.whoami)
                        debug_once_game = False  # dont flood log
                    await asyncio.sleep(self.delay * 2)
                    continue
                same_position = self.current_game_id == self.game_id and self.get_fen() == self.game.fen()
                if not same_position:
                    attempts = 0
                elif self.limit_reached or attempts >= MAX_ANALYSIS_ATTEMPTS:
                    if debug_once_limit:
                        logger.debug("%s analysis waiting after %d natural completions", self.whoami, attempts)
                        debug_once_limit = False  # dont flood log
                    await asyncio.sleep(self.delay * 2)
                    continue
                async with self.lock:
                    # new limit, position, possibly new game_id infinite analysis
                    self.current_game = self.game.copy()  # position
                    self.limit_reached = False
                    self.current_game_id = self.game_id  # new id for each game
                    # Keep the first result visible if the retry sends no info.
                    if not attempts:
                        self._analysis_data = None
                        self._bestmove = None
                debug_once_limit = True  # ok to debug once more after coming here again
                debug_once_game = True
                previous_data = self._analysis_data
                best = await self._analyse_forever(self.limit, self.multipv)
                if best is not None:
                    # Each search has its own MultiPV list. A silent retry leaves
                    # the previous list in place, so keep its move with it.
                    if self._analysis_data is not previous_data or (previous_data is None and not self._bestmove):
                        self._bestmove = best.move
                    attempts += 1
                    if attempts < MAX_ANALYSIS_ATTEMPTS:
                        await asyncio.sleep(self.delay * 2)  # lease already released
            except asyncio.CancelledError:
                logger.debug("%s cancelled", self.whoami)
                # same situation as in stop
                self._task = None
                self._running = False
                # Avoid bubbling cancellation in background analyser tasks (3.11+ keeps it pending).
                task = asyncio.current_task()
                if task and hasattr(task, "uncancel"):
                    while task.cancelling():
                        task.uncancel()
                return
            except chess.engine.EngineTerminatedError:
                logger.debug("Engine terminated while analysing - maybe user switched engine")
                # have to stop analysing
                self._task = None
                self._running = False
            except (AssertionError, asyncio.InvalidStateError) as e:
                recovered = await self._handle_protocol_state_failure(e)
                if recovered and self._running:
                    await asyncio.sleep(self.delay)
                    continue
                self._task = None
                self._running = False
                return
            except chess.engine.AnalysisComplete:
                logger.debug("%s ran out of information", self.whoami)
                await asyncio.sleep(self.delay * 2)  # maybe it helps to wait some extra?

    async def _analyse_forever(self, limit: Limit | None, multipv: int | None) -> chess.engine.BestMove | None:
        """Return a result only when the engine ends the search on its own."""
        self._waiting_for_lease = True
        try:
            await self.engine_lease.acquire(owner="continuous")
        finally:
            self._waiting_for_lease = False
        recovery_reason = ""
        analysis: AnalysisResult | None = None
        # Track whether _safe_stop() was already called for this analysis session.
        # _safe_stop() calls analysis.wait() which transitions the command to FINISHED.
        # If the caller then also calls analysis.stop() (as the old `with` __aexit__ did),
        # python-chess queues a new StopCommand on the FINISHED result.  That stale command
        # is sent to the engine on the next go(), causing the engine to hang waiting for a
        # bestmove that never arrives.  By recording that _safe_stop was called we can skip
        # the redundant stop in the cleanup path.
        _already_stopped = False
        try:
            # stop() may win the scheduling race before the readiness command
            # is created. In that case there is nothing to synchronize.
            if not self._running:
                return None

            # A python-chess ping remains the active protocol command after a
            # short timeout. Keep the lease until readyok completes it, or
            # retire the old protocol after the separate definitive deadline.
            ready_deadline = self.loop.time() + ENGINE_READY_DEADLINE
            while True:
                remaining = ready_deadline - self.loop.time()
                if remaining <= 0:
                    recovery_reason = (
                        f"continuous analysis readiness ping timed out after {ENGINE_READY_DEADLINE:.1f}s"
                    )
                    return None
                ready = await self._wait_for_engine_ready(
                    timeout=min(ENGINE_READY_POLL_TIMEOUT, remaining)
                )
                if ready:
                    break
                if self.delay:
                    await asyncio.sleep(min(self.delay, max(0.0, ready_deadline - self.loop.time())))

            # Playing analysis may have requested the lease while readyok was
            # delayed. The ping is complete now, so hand over without starting
            # another ContinuousAnalysis command first.
            if not self._running or self.engine_lease.interrupt_requested("continuous"):
                return None

            self._analysis_started_ts = self.loop.time() if self.loop else None
            # Avoid `with await engine.analysis() as analysis` because the context-manager
            # __aexit__ always calls analysis.stop().  After _safe_stop() that is a
            # double-stop on a FINISHED command → stale StopCommand → engine hang.
            # We manage cleanup ourselves in the outer finally instead.
            current_game = self.current_game
            if current_game is None:
                return None
            analysis = await self.engine.analysis(
                board=current_game, limit=limit, multipv=multipv, game=self.current_game_id
            )
            self._active_analysis = analysis
            if not self._running or self.engine_lease.interrupt_requested("continuous"):
                _already_stopped = True
                if not await self._safe_stop(analysis):
                    recovery_reason = "continuous analysis stop timed out before first info"
                return None
            interrupt_task = self.loop.create_task(self._stop_when_preempted(analysis)) if self.loop else None
            try:
                async for info in analysis:
                    if self.engine_lease.interrupt_requested("continuous"):
                        _already_stopped = True
                        if not await self._safe_stop(analysis):
                            recovery_reason = "continuous analysis stop timed out after preemption"
                        return None

                    async with self.lock:
                        if (
                            not self._running
                            or self.current_game_id != self.game_id
                            or self.current_game is None
                            or self.game is None
                            or self.current_game.fen() != self.game.fen()
                            or self.engine_lease.interrupt_requested("continuous")
                        ):
                            self._analysis_data = None  # drop ref into library
                            _already_stopped = True
                            if not await self._safe_stop(analysis):
                                recovery_reason = "continuous analysis stop timed out while switching position"
                            return None  # quit analysis
                        updated = self._update_analysis_data(analysis)  # update to latest
                    if updated:
                        #  self._analysis data got a value
                        #  self.debug_analyser()  # normally commented out
                        if limit:
                            # @todo change 0 to -1 to get all multipv finished
                            analysis_data = self._analysis_data
                            if not analysis_data:
                                continue
                            info_limit: InfoDict = analysis_data[0]
                            depth = info_limit.get("depth")
                            if depth is not None and limit.depth is not None:
                                if depth >= limit.depth:
                                    self.limit_reached = True
                                    return None  # limit reached
                    await asyncio.sleep(self.delay)  # save cpu
                _already_stopped = True
                best = await analysis.wait()
                if (
                    self._running
                    and not self.engine_lease.interrupt_requested("continuous")
                    and self.current_game_id == self.game_id
                    and self.game is not None
                    and current_game.fen() == self.game.fen()
                ):
                    return best
                return None
            finally:
                if self._active_analysis is analysis:
                    self._active_analysis = None
                if interrupt_task:
                    interrupt_task.cancel()
                    try:
                        await interrupt_task
                    except CancelledError:
                        pass
        finally:
            # Stop the analysis exactly once.  If _safe_stop() was already called it
            # consumed the bestmove reply (analysis is FINISHED); a second stop() would
            # queue a stale StopCommand that hangs the next engine search.
            if not _already_stopped and analysis is not None:
                try:
                    analysis.stop()
                except Exception as e:
                    logger.debug("%s cleanup stop raised: %s", self.whoami, e)
            self._analysis_started_ts = None
            try:
                # Cancellation while polling readiness must also retire the old
                # protocol before another owner can issue a command on it.
                if self._ready_ping_task is not None and not self._ready_ping_task.done():
                    recovery_reason = recovery_reason or "continuous analysis cancelled with readiness ping pending"
                if recovery_reason and self._recover_engine_cb:
                    recovered = await self._recover_engine_cb(recovery_reason)
                    if not recovered:
                        logger.error("%s failed to recover engine after dirty analysis stop", self.whoami)
            finally:
                # The lease contract must survive cancellation or a failed
                # recovery callback; playing must never wait on a dead owner.
                self.engine_lease.release("continuous")

    def debug_analyser(self):
        """use this debug call to see how low and deep depth evolves"""
        # lock is on when we come here
        if self._analysis_data:
            j: InfoDict = self._analysis_data[0]
            if "depth" in j:
                logger.debug("%s deep depth: %d", self.whoami, j.get("depth"))

    async def get_latest_seen_depth(self) -> int:
        """return the latest depth seen in analysis info"""
        result = 0
        async with self.lock:
            if self._analysis_data:
                j: InfoDict = self._analysis_data[0]
                result = j.get("depth", 0)
        return result

    def _update_analysis_data(self, analysis: AnalysisResult) -> bool:
        """internal function for updating while analysing
        returns True if data was updated"""
        # lock is on when we come here
        result = False
        if analysis.multipv:
            self._bestmove = None
            self._analysis_data = analysis.multipv
            result = True
        return result

    def _game_analysable(self, game: chess.Board | None) -> bool:
        """return True if game is analysable"""
        if game is None:
            return False
        if game.is_game_over():
            return False
        return True

    def start(self, game: chess.Board, limit: Limit | None = None, multipv: int | None = None):
        """Starts the analysis.

        :param game: The current position to analyse.
        :param limit: limit the analysis, None means forever
        :param multipv: analyse with multipv, None means 1
        """
        if not self._running:
            if not self.engine:
                logger.error("%s ContinuousAnalysis cannot start without engine", self.whoami)
            else:
                self.game = game.copy()  # remember this game position
                self._analysis_data = None
                self._bestmove = None
                self.limit_reached = False  # True when limit reached for position
                self.limit = limit
                self.multipv = multipv
                self._last_stop_was_forced = False
                self.clear_failure()
                self._running = True
                self._task = self.loop.create_task(self._watching_analyse())
                logging.debug("%s started", self.whoami)
        else:
            logging.info("%s ContinuousAnalysis already running - strange!", self.whoami)

    def get_limit_depth(self) -> int | None:
        """return the limit.depth used by analysis - None if no limit or no limit.depth"""
        if self.limit:
            return self.limit.depth
        return None

    def get_multipv(self) -> int | None:
        """Return the MultiPV value used by analysis; None means one line."""
        return self.multipv

    def stop(self):
        """Stops the continuous analysis - in a nice way
        it lets infinite analyser stop by itself"""
        if self._running:
            self._running = False  # causes infinite analysis loop to send stop to engine
            logging.debug("%s asking to stop running", self.whoami)

    async def stop_async(
        self,
        timeout: float = 1.0,
        cancel_timeout: float = ENGINE_ANALYSER_CANCEL_TIMEOUT,
    ) -> bool:
        """Stop analyser cleanly while preserving the legacy boolean API."""
        outcome = await self._stop_async_with_outcome(timeout, cancel_timeout)
        self._last_stop_was_forced = outcome.forced
        return outcome.completed

    async def _stop_async_with_outcome(
        self,
        timeout: float = 1.0,
        cancel_timeout: float = ENGINE_ANALYSER_CANCEL_TIMEOUT,
    ) -> AnalyserStopOutcome:
        """Stop analyser and return task-local completion and forced status."""
        task = self._task
        if not self._running and not task:
            return AnalyserStopOutcome(completed=True)

        self._running = False
        if not task:
            self._task = None
            return AnalyserStopOutcome(completed=True)
        if task.done():
            self._task = None
            return AnalyserStopOutcome(completed=True)

        if self._waiting_for_lease:
            # Another search (the engine's own move) owns the engine and the task only waits
            # for the lease: no engine command is in flight, so cancel it instead of waiting.
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=cancel_timeout)
            except asyncio.CancelledError:
                pass
            except asyncio.TimeoutError:
                logger.error("%s analyser task did not finish %.1fs after cancellation", self.whoami, cancel_timeout)
                return AnalyserStopOutcome(completed=False)
            self._task = None
            return AnalyserStopOutcome(completed=True)

        await self._request_active_stop()

        # An ordinary stop during an active ping is not a protocol failure.
        # Give that ping its full readiness deadline so a loaded engine can
        # answer readyok without being restarted merely because the usual
        # one-second analyser-stop window elapsed.
        graceful_timeout = timeout
        if self._ready_ping_task is not None and not self._ready_ping_task.done():
            graceful_timeout = max(timeout, ENGINE_READY_DEADLINE + ENGINE_READY_POLL_TIMEOUT)

        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=graceful_timeout)
            self._task = None
            return AnalyserStopOutcome(completed=True)
        except asyncio.TimeoutError:
            logger.warning("%s analyser stop timed out after %.1fs - cancelling task", self.whoami, graceful_timeout)
            forced = True
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("%s analyser stop failed before cancellation: %s", self.whoami, e)
            forced = False

        task.cancel()
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=cancel_timeout)
        except asyncio.CancelledError:
            pass
        except asyncio.TimeoutError:
            logger.error("%s analyser task did not finish %.1fs after cancellation", self.whoami, cancel_timeout)
            return AnalyserStopOutcome(completed=False, forced=forced)
        except Exception as e:
            logger.warning("%s analyser task failed while cancelling: %s", self.whoami, e)
            return AnalyserStopOutcome(completed=False, forced=forced)

        self._task = None
        return AnalyserStopOutcome(completed=True, forced=forced)

    def cancel(self):
        """force the analyser to stop by cancelling the async task"""
        if self._running:
            if self._task is not None:
                logger.debug("%s cancelling by killing task", self.whoami)
                self._task.cancel()
                self._task = None
                self._running = False
            else:
                logger.debug("ContinousAnalyser strange - running but task is none")

    def get_fen(self) -> str:
        """return the fen the analysis is based on"""
        return self.current_game.fen() if self.current_game else ""

    async def get_analysis(self) -> dict:
        """Return a raw snapshot of the watching search and its final move."""
        # due to the nature of the async analysis update it
        # continues to update it all the time, deepcopy needed
        async with self.lock:
            result = {
                "info": copy.deepcopy(self._analysis_data),
                "bestmove": copy.copy(self._bestmove),
                "fen": copy.deepcopy(self.current_game.fen()) if self.current_game else "",
                "game": self.current_game_id,
            }
            return result

    async def update_game(self, new_game: chess.Board):
        """Updates the position for analysis. The game id is still the same"""
        async with self.lock:
            self.game = new_game.copy()  # remember this game position
            self.limit_reached = False  # True when limit reached for position
            # dont reset self._analysis_data to None
            # let the main loop self._analyze_position manage it

    def is_running(self) -> bool:
        """
        Checks if the analysis is running.

        :return: True if analysis is running, otherwise False.
        """
        return self._running

    def needs_recovery(self) -> bool:
        """Return True if the analyser saw a protocol-state failure."""
        return self._failure_reason is not None

    def clear_failure(self) -> None:
        """Forget any previously recorded protocol-state failure."""
        self._failure_reason = None

    def consume_forced_stop(self) -> bool:
        """Return whether the last stop needed forced cancellation and clear the flag."""
        result = self._last_stop_was_forced
        self._last_stop_was_forced = False
        return result

    def get_current_game(self) -> Optional[chess.Board]:
        """
        Retrieves the current board being analyzed.

        :return: A copy of the current chess board or None if no board is set.
        """
        return self.current_game.copy() if self.current_game else None


# Issue 109 - new class to get engine moves from uci engine
# by using analysis() instead of play() calls to the engine
# The idea is to have a sister class to ContinuousAnalysis
# ContinuousAnalysis is used for only analysing positions, not playing
# This UciEngine class can be used for playing and getting info while engine is thinking
class PlayingContinuousAnalysis:
    """Lightweight async engine handler for timed searches (play-like)."""

    def __init__(
        self,
        engine: UciProtocol,
        loop: asyncio.AbstractEventLoop,
        engine_lease: EngineLease,
        engine_debug_name: str,
        allow_info_loop: bool = True,
    ):
        self.engine = engine
        self.loop = loop
        self.latest_info: InfoDict = {}
        self.latest_fen: str = ""
        self._waiting = False
        self._task: asyncio.Task | None = None
        self._force_event = asyncio.Event()
        self._cancel_event = asyncio.Event()
        self._search_started = asyncio.Event()
        self._analysis_started_ts: float | None = None
        self._active_analysis: AnalysisResult | None = None
        self._search_generation = 0
        self.whoami = f"{engine_debug_name} (playing)"
        self.engine_lease = engine_lease
        self.allow_info_loop = allow_info_loop
        self.set_game_id(1)

    def set_game_id(self, game_id: int):
        """Set the current game identifier."""
        self.game_id = game_id

    def _end_analysis_with_its_command(self, analysis: AnalysisResult) -> None:
        """Fail the stream if the search command ends without finishing it.

        python-chess leaves the stream open when it can't parse the bestmove, for example
        the "bestmove ----" of the MAME chessengine plugin after a position it can't set up.
        """

        def fail_open_stream(_finished=None) -> None:
            try:
                analysis.set_exception(chess.engine.EngineError("search ended without a valid bestmove"))
            except asyncio.InvalidStateError:
                pass  # the normal end: the stream already has its result

        command = getattr(self.engine, "command", None)
        if command is None:
            fail_open_stream()
        else:
            command.finished.add_done_callback(fail_open_stream)

    def set_allow_info_loop(self, allow: bool):
        """Toggle whether analysis() info loop should run."""
        self.allow_info_loop = allow

    async def play_move(
        self,
        game: chess.Board,
        limit: Limit,
        ponder: bool,
        result_queue: asyncio.Queue,
        root_moves=None,
    ):
        """Start engine move search. Ends automatically on bestmove."""
        self._search_generation += 1
        self._waiting = True
        self.latest_info = {}
        self.latest_fen = ""
        self._force_event.clear()
        self._cancel_event.clear()
        self._search_started.clear()
        self._analysis_started_ts = None
        self._active_analysis = None
        search_generation = self._search_generation

        async def _engine_task():
            lease_acquired = False
            # Capture the outcome so we can release `_waiting` and the lease
            # before the consumer sees a result.
            should_queue = False
            queue_payload: PlayResult | chess.engine.EngineError | None = None
            try:
                await self.engine_lease.acquire(owner="playing", preempt=True)
                lease_acquired = True
                self.latest_fen = game.fen()
                best_move = None
                ponder_move = None
                info_snapshot: InfoDict | None = None

                if self._cancel_event.is_set():
                    logger.debug("%s play_move cancelled before search start", self.whoami)
                    should_queue = True
                    queue_payload = None
                    return

                if self.allow_info_loop:
                    self._analysis_started_ts = self.loop.time()
                    self._search_started.set()
                    analysis = await self.engine.analysis(
                        board=copy.deepcopy(game),
                        limit=limit,
                        game=self.game_id,
                        root_moves=root_moves,
                        info=chess.engine.INFO_ALL,
                    )
                    self._active_analysis = analysis
                    self._end_analysis_with_its_command(analysis)
                    try:
                        if self._force_event.is_set() or self._cancel_event.is_set():
                            self._request_stop_or_delay(search_generation=search_generation)

                        async for info in analysis:
                            self.latest_info = info
                            if self._force_event.is_set() or self._cancel_event.is_set():
                                analysis.stop()
                                break

                        # Ensure the search is halted even if no info loop iterations ran
                        try:
                            analysis.stop()
                        except Exception:
                            pass

                        try:
                            best = await analysis.wait()
                            if best:
                                best_move = best.move
                                ponder_move = best.ponder
                        except (CancelledError, chess.engine.EngineError):
                            raise
                        except Exception:
                            logger.debug("%s analysis.wait() failed to provide best move", self.whoami)

                        info_snapshot = copy.deepcopy(analysis.info)
                    finally:
                        if self._active_analysis is analysis:
                            self._active_analysis = None
                else:
                    self._analysis_started_ts = self.loop.time()
                    self._search_started.set()
                    play_response = await self.engine.play(
                        board=copy.deepcopy(game),
                        limit=limit,
                        game=self.game_id,
                        ponder=ponder,
                        root_moves=root_moves,
                        info=chess.engine.INFO_ALL,
                    )
                    if play_response:
                        best_move = play_response.move
                        ponder_move = play_response.ponder
                        self.latest_info = play_response.info or {}
                        info_snapshot = copy.deepcopy(play_response.info)

                if self._cancel_event.is_set():
                    should_queue = True
                    queue_payload = None
                else:
                    play_result = PlayResult(
                        move=best_move,
                        ponder=ponder_move,
                        info=info_snapshot,
                    )
                    play_result.analysed_fen = self.latest_fen
                    should_queue = True
                    queue_payload = play_result

            except CancelledError:
                should_queue = True
                queue_payload = None
                raise
            except EngineTerminatedError:
                logger.warning("%s engine terminated during play_move", self.whoami)
                should_queue = True
                queue_payload = None
            except chess.engine.EngineError as e:
                should_queue = True
                if self._cancel_event.is_set():
                    # a discarded search (MAME new game) ends its stream on purpose: no result
                    logger.debug("%s cancelled search ended without bestmove", self.whoami)
                    queue_payload = None
                else:
                    # An illegal or unreadable bestmove: the engine still runs, so pass the error on
                    # instead of None, which the caller can't tell apart from a resignation (#581).
                    logger.warning("%s engine sent an unusable bestmove during play_move: %s", self.whoami, e)
                    queue_payload = e
            except Exception as e:
                logger.exception("%s unexpected error during play_move: %s", self.whoami, e)
                should_queue = True
                queue_payload = None
            finally:
                self._waiting = False
                self._search_started.clear()
                self._analysis_started_ts = None
                self._active_analysis = None
                if lease_acquired:
                    self.engine_lease.release("playing")
                    lease_acquired = False
                if should_queue:
                    await result_queue.put(queue_payload)

        self._task = self.loop.create_task(_engine_task())

    async def get_analysis(self) -> dict:
        """Return latest info dict (safe to call even if not waiting)."""
        if self._waiting:
            return {"info": self.latest_info, "fen": self.latest_fen}
        return {"info": {}, "fen": ""}

    def force(self):
        """Ask the engine to stop thinking and return a bestmove as soon as possible."""
        if self._waiting:
            self._force_event.set()
            self._request_stop_or_delay()

    def cancel(self):
        """Cancel any ongoing search (e.g., engine shutdown)."""
        self._cancel_event.set()
        self._force_event.set()
        self._request_stop_or_delay()

    def is_waiting_for_move(self) -> bool:
        """True if engine is currently thinking about a move."""
        return self._waiting

    async def wait_until_idle(self, timeout: float | None = None) -> bool:
        """
        Wait until the playing loop is idle.

        :return: True if the engine stopped thinking before the timeout.
        """
        if not self._waiting:
            return True

        if timeout is None or timeout <= 0:
            while self._waiting:
                await asyncio.sleep(0.05)
            return True

        deadline = self.loop.time() + timeout
        while self._waiting:
            remaining = deadline - self.loop.time()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(0.05, remaining))
        return True

    def abort(self):
        """Hard-cancel the current playing task (used when force fails)."""
        if self._task and not self._task.done():
            self._task.cancel()

    def _request_stop_or_delay(self, guard_window: float = 0.2, search_generation: int | None = None) -> None:
        """Request stop immediately unless we're within the analysis-start guard window."""
        if not self._search_started.is_set():
            return

        current_generation = self._search_generation if search_generation is None else search_generation
        if self._analysis_started_ts is None or not self.loop:
            self._stop_current_search(current_generation)
            return

        elapsed = self.loop.time() - self._analysis_started_ts
        remaining = guard_window - elapsed
        if remaining <= 0:
            self._stop_current_search(current_generation)
            return

        async def _delayed_stop():
            await asyncio.sleep(remaining)
            self._stop_current_search(current_generation)

        self.loop.create_task(_delayed_stop())

    def _stop_current_search(self, search_generation: int) -> None:
        """Stop the currently active search if the generation still matches."""
        if search_generation != self._search_generation or not self._search_started.is_set():
            return

        if self._active_analysis is not None:
            try:
                self._active_analysis.stop()
                return
            except Exception as e:
                logger.debug("%s active analysis.stop() raised: %s", self.whoami, e)

        if hasattr(self.engine, "send_line"):
            self.engine.send_line("stop")


class UciEngine(object):
    """Handle the uci engine communication."""

    # The rewrite for the new python chess module:
    # This UciEngine class can be in two modes:
    # WATCHING = user plays both sides
    # - an analysis generator to ask latest info is running
    #   in this mode you can send multipv larger than zero
    #   which is what the PicoTutor instance will do
    #   in PicoTutor the PicoTutor engine is not playing
    #   its just watching
    # PLAYING = user plays against computer
    # - self.res is no longer used
    # - self.pondering indicates if engine is to ponder
    #   without pondering analysis will be "static" one-timer

    def __init__(
        self,
        file: str,
        uci_shell: UciShell,
        mame_par: str,
        loop: asyncio.AbstractEventLoop,
        engine_debug_name: str = "engine",
        suppress_info: bool = True,
        remote_binary_override: str | None = None,
    ):
        """initialise engine with file and mame_par info"""
        super(UciEngine, self).__init__()
        logger.info("mame parameters=%s", mame_par)
        self.pondering = False  # normal mode no pondering
        self.loop = loop  # main loop everywhere
        self.analyser: ContinuousAnalysis | None = None
        self.playing: PlayingContinuousAnalysis | None = None
        # previous existing attributes:
        self.is_adaptive = False
        self.engine_rating = -1
        self.uci_elo_eval_fn = None  # saved UCI_Elo eval function
        self.file = file
        self.mame_par = mame_par
        self.is_mame = "/mame/" in self.file
        self.is_script = "/script/" in self.file
        self.legacy_analysis_mode = False
        self.transport = None  # find out correct type
        self.engine: UciProtocol | None = None
        self.engine_name = "NN"
        self.engine_name_override: str | None = None
        self.mame_capabilities = MameCapabilities()
        self.options: dict[str, Any] = {}
        self.res: PlayResult | None = None
        self.level_support = False
        self.whoami = engine_debug_name
        self.engine_lock = asyncio.Lock()
        # A protocol failure can be observed by both the analyser task and a
        # concurrent caller such as newgame().  Keep the complete restart and
        # configure sequence atomic, and coalesce requests that belong to the
        # same failed engine generation.
        self._recovery_lock = asyncio.Lock()
        self._recovery_generation = 0
        self.engine_lease: EngineLease | None = None
        self._last_analyser_stop_was_forced = False
        self._analysis_allowed = False
        self._shutting_down = False
        self.game_id = 1
        self.variant = "chess"  # Chess variant, read from .uci file (e.g., "3check")
        self.uci_variant = None  # UCI_Variant value to send directly to engine (bypasses python-chess)
        self._variant_sent = False  # True once UCI_Variant has been sent; prevents crashing mid-game resend
        # Whether to suppress early/verbose info lines (used for remote main engine, not for tutor).
        self.suppress_info = suppress_info
        # Remote engine settings (asyncssh)
        self.remote_conn: asyncssh.SSHClientConnection | None = None
        self.remote_host = uci_shell.hostname if uci_shell else None
        self.remote_user = uci_shell.username if uci_shell else None
        self.remote_password = uci_shell.password if uci_shell else None
        self.remote_key_file = uci_shell.key_file if uci_shell else None
        self.remote_known_hosts = getattr(uci_shell, "known_hosts", None) if uci_shell else None
        self.remote_home = getattr(uci_shell, "remote_home", None) if uci_shell else None
        self.remote_is_windows = bool(getattr(uci_shell, "windows", False)) if uci_shell else False
        self.is_remote = bool(self.remote_host)
        self.remote_binary_override = remote_binary_override

    def _remote_engine_command(self) -> str:
        """Build the command to start the remote engine."""
        # Start from either an explicit override or the configured engine file.
        target_path = self.remote_binary_override if self.remote_binary_override else self.file

        # Determine a relative subpath under engines/<arch>/ when possible, even if the file is absolute.
        engine_subpath: str | None = None
        if not self.remote_binary_override:
            local_engines_root = local_engine_directory()
            try:
                engine_subpath = str(Path(self.file).resolve().relative_to(local_engines_root).as_posix())
            except Exception:
                engine_subpath = None

        # If override is absolute and not under engines root, use it verbatim.
        if self.remote_binary_override and os.path.isabs(target_path) and engine_subpath is None:
            cmd_path = target_path
        else:
            engine_subpath = engine_subpath if engine_subpath else os.path.basename(target_path)

            # Add .exe for Windows remotes when no extension is present.
            if self.remote_is_windows and not engine_subpath.lower().endswith(".exe"):
                engine_subpath = engine_subpath + ".exe"

            if self.remote_home:
                sep = "\\" if "\\" in self.remote_home else "/"
                home = self.remote_home.rstrip("\\/")
                engine_subpath = engine_subpath.replace("/", sep).replace("\\", sep)
                cmd_path = f"{home}{sep}{engine_subpath}" if home else engine_subpath
            else:
                cmd_path = engine_subpath

        if " " in cmd_path and not cmd_path.startswith(("'", '"')):
            return f'"{cmd_path}"'
        return cmd_path

    async def _open_local_engine(self):
        logger.info("file %s", self.file)
        if self.is_mame:
            mfile = [self.file, self.mame_par]
        else:
            mfile = [self.file]
        logger.info("mfile %s", mfile)
        logger.info("opening engine locally")
        if self.is_mame:
            # The start script runs MAME as its child, so signals to the script alone leave
            # MAME running. A process group of their own lets the shutdown reach both.
            self.transport, self.engine = await chess.engine.popen_uci(mfile, setpgrp=True)
        else:
            self.transport, self.engine = await CooperativeUciProtocol.popen(mfile)
            self.engine.output_label = self.whoami
            self.engine.discard_stopped_info = self.whoami == "best picotutor"
            try:
                await self.engine.initialize()
            except BaseException:
                self.transport.close()
                raise

    async def _open_remote_engine(self):
        if not self.remote_host:
            raise ValueError("remote engine requested but no host configured")
        conn_kwargs = {
            "host": self.remote_host,
            "username": self.remote_user,
            "connect_timeout": REMOTE_ENGINE_CONNECT_TIMEOUT,
        }
        # Without a setting asyncssh verifies against ~/.ssh/known_hosts; "none" is the explicit opt-out.
        if self.remote_known_hosts:
            if self.remote_known_hosts.lower() == "none":
                conn_kwargs["known_hosts"] = None
            else:
                conn_kwargs["known_hosts"] = self.remote_known_hosts
        if self.remote_key_file:
            conn_kwargs["client_keys"] = [self.remote_key_file]
        elif self.remote_password:
            conn_kwargs["password"] = self.remote_password
        logger.info("opening engine via ssh on %s", self.remote_host)
        self.remote_conn = await asyncssh.connect(**conn_kwargs)
        try:
            remote_cmd = self._remote_engine_command()
            logger.info("remote command: %s", remote_cmd)
            if self.is_mame:
                protocol_cls = TolerantUciProtocol if self.suppress_info else UciProtocol
            else:
                protocol_cls = CooperativeTolerantUciProtocol if self.suppress_info else CooperativeUciProtocol
            # A remote command that hangs on start or never speaks UCI would otherwise wait forever.
            async with asyncio.timeout(REMOTE_ENGINE_INIT_TIMEOUT):
                channel, engine = await self.remote_conn.create_subprocess(protocol_cls, remote_cmd)
                if isinstance(engine, CooperativeUciProtocol):
                    engine.output_label = self.whoami
                    engine.discard_stopped_info = self.whoami == "best picotutor"
                await engine.initialize()
        except BaseException:
            await self._close_remote_connection()
            raise
        self.loop.create_task(self._log_remote_exit(channel))
        self.transport, self.engine = channel, engine

    async def _start_engine_process(self):
        """Start the configured engine process."""
        if self.is_remote:
            await self._open_remote_engine()
        else:
            await self._open_local_engine()

    def _attach_engine_to_sisters(self):
        """Point existing helper objects at the current engine process."""
        if self.analyser and self.playing:
            self.analyser.engine = self.engine
            # A readiness ping belongs to the previous protocol instance. It
            # may finish after shutdown, but must never gate the replacement.
            self.analyser._ready_ping_task = None
            self.analyser.clear_failure()
            self.playing.engine = self.engine
            self.analyser.set_game_id(self.game_id)
            self.playing.set_game_id(self.game_id)
            self._analysis_allowed = False
            self._shutting_down = False

    async def _log_remote_exit(self, channel):
        """Log remote exit status when the SSH subprocess ends."""
        try:
            await channel.wait_closed()
            get_rc = getattr(channel, "get_returncode", None)
            rc = get_rc() if get_rc else None
            logger.info("remote engine channel closed with return code %s", rc)
        except Exception:
            logger.debug("failed to log remote exit status", exc_info=True)

    async def _after_engine_started(self):
        # Instantiate the two “sisters”
        self.engine_lease = EngineLease()
        self.analyser = ContinuousAnalysis(
            engine=self.engine,
            delay=FLOAT_ANALYSIS_WAIT,
            loop=self.loop,
            engine_debug_name=self.whoami,
            engine_lease=self.engine_lease,
            recover_engine_cb=self._recover_from_failed_analyser_stop,
        )
        self.playing = PlayingContinuousAnalysis(
            engine=self.engine,
            loop=self.loop,
            engine_lease=self.engine_lease,
            engine_debug_name=self.whoami,
            allow_info_loop=not self._should_disable_info_loop(),
        )
        self.analyser.set_game_id(self.game_id)
        self.playing.set_game_id(self.game_id)
        if self.engine:
            self._analysis_allowed = False
            self._shutting_down = False
            self._set_engine_name()
        else:
            logger.error("engine executable %s not found", self.file)

    def _set_engine_name(self) -> bool:
        """Apply the configured name override, or the name reported over UCI."""
        reported_name = self.engine.id.get("name") if self.engine else None
        if self.is_mame and reported_name:
            reported_name, self.mame_capabilities = MameCapabilities.from_engine_name(reported_name)
        else:
            self.mame_capabilities = MameCapabilities()
        if self.engine_name_override is not None:
            self.engine_name = self.engine_name_override
            return True
        if reported_name:
            self.engine_name = reported_name
            return True
        return False

    async def open_engine(self):
        """Open engine. Call after __init__"""
        try:
            await self._start_engine_process()
            await self._after_engine_started()
        except OSError:
            logger.exception("OS error in starting engine %s", self.file)
            self.transport = None
            self.engine = None
            await self._close_remote_connection()
        except TypeError:
            logger.exception("engine executable not found %s", self.file)
            self.transport = None
            self.engine = None
            await self._close_remote_connection()
        except chess.engine.EngineTerminatedError:
            logger.exception("engine terminated - could not execute file %s", self.file)
            self.transport = None
            self.engine = None
            await self._close_remote_connection()
        except asyncssh.Error:
            logger.exception("ssh error while starting remote engine %s", self.file)
            self.transport = None
            self.engine = None
            await self._close_remote_connection()

    async def reopen_engine(self) -> bool:
        """Re-open engine. Return True if engine re-opened ok."""
        try:
            await self.quit()
            logger.info("re-opening engine %s", self.file)

            await self._start_engine_process()

            # Reuse existing sisters if present, otherwise create them
            if self.analyser and self.playing and self.engine_lease:
                self._attach_engine_to_sisters()
            else:
                await self._after_engine_started()

            if self.engine and self._set_engine_name():
                self._variant_sent = False  # new engine process — allow UCI_Variant to be sent again
                configured = await self.send(strict=True)
                if configured and self._engine_process_alive():
                    self._analysis_allowed = True
                    return True
                if not self._engine_process_alive():
                    await self._discard_dead_engine()
        except Exception:
            logger.exception("failed to reopen engine %s", self.file)
            self.transport = None
            self.engine = None
            await self._close_remote_connection()
        return False

    async def _recover_from_failed_analyser_stop(self, reason: str) -> bool:
        """Restart the engine, completing setup even if the analyser is cancelled."""
        if self._shutting_down:
            logger.debug("%s recovery skipped while engine is shutting down", reason)
            if self.analyser:
                self.analyser.clear_failure()
            return True
        # Capture this before scheduling the inner task.  create_task() does not
        # run the coroutine immediately, so reading the generation inside it
        # could miss a recovery that completes in the scheduling gap.
        requested_generation = self._recovery_generation
        recovery_task = asyncio.create_task(
            self._recover_from_failed_analyser_stop_inner(reason, requested_generation)
        )
        try:
            return await asyncio.shield(recovery_task)
        except CancelledError:
            # stop_analysis() may cancel the analyser while this callback is
            # reopening the engine. Let the transaction finish so it cannot
            # leave a live engine permanently marked as setup-incomplete.
            # A transaction error from this second await intentionally replaces
            # the caller's cancellation because recovery itself then failed.
            logger.debug("%s recovery cancellation deferred until setup completes", reason)
            await asyncio.shield(recovery_task)
            raise

    async def _recover_from_failed_analyser_stop_inner(
        self, reason: str, requested_generation: int
    ) -> bool:
        """Perform the engine restart transaction for analyser recovery."""
        async with self._recovery_lock:
            # Shutdown may begin after the wrapper check while this task waits
            # for another recovery transaction to release the lock.
            if self._shutting_down:
                logger.debug("%s recovery skipped while engine is shutting down", reason)
                if self.analyser:
                    self.analyser.clear_failure()
                return True
            if requested_generation != self._recovery_generation:
                if self._engine_process_alive():
                    logger.debug("%s recovery already completed by another caller", reason)
                    return True
                logger.warning("%s recovery completed but replacement engine has terminated", reason)

            logger.warning("%s - restarting engine %s", reason, self.engine_name)
            should_send_options = False
            async with self.engine_lock:
                try:
                    await self._shutdown_standard_engine()
                    await self._start_engine_process()

                    if self.analyser and self.playing and self.engine_lease:
                        self._attach_engine_to_sisters()
                    else:
                        await self._after_engine_started()

                    if self.engine and self._set_engine_name():
                        self._variant_sent = False  # new engine process — allow UCI_Variant to be sent again
                        should_send_options = True
                except Exception:
                    logger.exception("failed to recover engine after dirty analyser stop")
                    self.transport = None
                    self.engine = None
                    await self._close_remote_connection()
                    return False
            if should_send_options:
                # Keep configuration inside the recovery transaction.  send()
                # takes engine_lock for configure(), while recovery_lock keeps a
                # second recovery from replacing this freshly started engine.
                configured = await self.send(strict=True)
                if not configured or not self._engine_process_alive():
                    if not self._engine_process_alive():
                        await self._discard_dead_engine()
                    return False
                self._analysis_allowed = True
                if self.analyser:
                    self.analyser.clear_failure()
                self._recovery_generation += 1
                return True
            return False

    def _engine_process_alive(self) -> bool:
        """Return whether the current python-chess protocol is still running."""
        return self.engine is not None and not self.engine.returncode.done()

    async def _discard_dead_engine(self) -> None:
        """Drop a terminated protocol and close its remaining transport handles."""
        if self.transport:
            try:
                self.transport.close()
            except Exception:
                logger.debug("transport close failed for %s", self.engine_name, exc_info=True)
        self.transport = None
        self.engine = None
        await self._close_remote_connection()

    def loaded_ok(self) -> bool:
        """check if engine was loaded ok"""
        return self.engine is not None

    def get_name(self) -> str:
        """Get engine name that was reported by engine"""
        return self.engine_name

    def is_mame_engine(self) -> bool:
        """Return True if this engine runs through the MAME/MESS emulation layer."""
        return self.is_mame

    def set_mame_speed(self, rspeed: float, mame_par: str) -> bool:
        """Change the emulation speed of the running MAME engine without restarting it.

        rspeed is the retro speed factor (1.0 = real time, 0.0 = unthrottled). The
        chessengine Lua plugin accepts "setoption name Speed" at any time, also while
        the machine is thinking, so the line is written directly: python-chess
        configure() would wait for or interrupt the running search. mame_par is kept
        for a later restart of this engine. Returns False if the speed was not sent.
        """
        percent = 0 if rspeed < 0.01 else round(rspeed * 100)
        if not self._send_mame_option("Speed", percent):
            return False
        self.mame_par = mame_par
        logger.info("retro speed changed live: %s%%, mame parameters=%s", percent, mame_par)
        return True

    def next_mame_view(self) -> bool:
        """Show the next artwork view of the running MAME engine, also while it is thinking.

        MAME keeps the view for the machine's next start. Returns False if it was not sent.
        """
        return self._send_mame_option("View", "next")

    def _send_mame_option(self, name: str, value: object) -> bool:
        """Write an option for the chessengine Lua plugin directly to the running MAME engine."""
        if not self.is_mame or self.engine is None or not hasattr(self.engine, "send_line"):
            return False
        returncode = getattr(self.engine, "returncode", None)
        if returncode is not None and returncode.done():
            return False
        try:
            self.engine.send_line(f"setoption name {name} value {value}")
        except Exception:
            logger.exception("could not send the %s option to %s", name, self.file)
            return False
        return True

    def get_mame_capabilities(self) -> MameCapabilities:
        """Return capabilities reported by the selected MAME Lua interface."""
        return self.mame_capabilities

    def supports_mame_edit(self) -> bool:
        """Return whether the selected MAME interface can replay move history."""
        return self.is_mame and self.mame_capabilities.edit

    def is_script_engine(self) -> bool:
        """Return True if this engine is provided via a script wrapper."""
        return self.is_script

    def is_legacy_engine(self) -> bool:
        """Return True if this engine requested legacy analysis handling via config."""
        return self.legacy_analysis_mode

    def should_skip_engine_analyser(self) -> bool:
        """Return True if PicoChess should avoid running the engine analyser."""
        return self.is_mame or self.is_script or self.legacy_analysis_mode

    def _should_disable_info_loop(self) -> bool:
        """Return True if PlayingContinuousAnalysis must avoid analysis() info loops.

        MAME engines keep the info loop: the chessengine plugin sends UCI info
        lines while the emulated computer thinks about its own move.
        """
        return self.legacy_analysis_mode

    def _apply_playing_mode_policy(self):
        """Ensure PlayingContinuousAnalysis matches the current info-loop policy."""
        if self.playing:
            self.playing.set_allow_info_loop(not self._should_disable_info_loop())

    def get_options(self):
        """Get engine options."""
        return self.engine.options if self.engine else {}

    def get_pgn_options(self):
        """Get options."""
        return self.options

    def option(self, name: str, value):
        """Set OptionName with value."""
        self.options[name] = value

    def filter_options(
        self,
        wanted: Mapping[str, Any],
        allowed: Mapping[str, object],
    ) -> dict[str, Any]:
        """
        Return a new dict containing only the keys from `wanted`
        that are present in `allowed`.
        """
        managed = set(chess.engine.MANAGED_OPTIONS)
        return {
            k: v
            for k, v in wanted.items()
            if k in allowed and k.lower() not in managed
        }

    async def send(self, *, strict: bool = False) -> bool:
        """Send options to engine and report whether configuration completed."""
        if not self.engine:
            logger.warning("send called but no engine is loaded")
            return False
        options = {}
        try:
            # Handle UCI_Variant separately - python-chess blocks this in configure()
            # Send it directly to the engine instead. Check both instance variable and
            # options dict (in case new UCI_Variant was added from .uci file during level change)
            if "UCI_Variant" in self.options:
                self.uci_variant = self.options["UCI_Variant"]
                del self.options["UCI_Variant"]

            # Send UCI_Variant directly to engine if set (bypasses python-chess blocking).
            # Only send once per engine lifetime to avoid crashing variant engines (e.g.,
            # Fairy-Stockfish SIGSEGV when UCI_Variant is re-sent mid-game).
            if self.uci_variant and not self._variant_sent:
                try:
                    self.engine.send_line(f"setoption name UCI_Variant value {self.uci_variant}")
                    self._variant_sent = True
                    logger.info("Sent UCI_Variant=%s directly to engine", self.uci_variant)
                except Exception as e:
                    logger.warning("Failed to send UCI_Variant to engine: %s", e)
                    if strict:
                        return False

            # issue 85 - remove options not allowed by engine before sending
            options = self.filter_options(self.options, self.engine.options)
            async with self.engine_lock:
                await self.engine.configure(options)
            return True
        except chess.engine.EngineTerminatedError as e:
            logger.warning("engine terminated while configuring options %s: %s", list(options), e)
            return False
        except OSError as e:
            logger.warning("engine I/O failed while configuring options %s: %s", list(options), e)
            if strict:
                return False
            raise
        except chess.engine.EngineError as e:
            logger.warning("engine rejected configuration options %s: %s", list(options), e)
            return False
        except AssertionError as e:
            # Engine may not be ready (e.g., CommandState.NEW after a recent stop/cancel).
            # Log the error but don't propagate — callers must not crash on option changes.
            logger.warning("engine.configure() failed (engine busy or cancelled): %s", e)
            return False
        except asyncio.InvalidStateError as e:
            logger.warning("engine.configure() failed with invalid command state: %s", e)
            if strict:
                return False
            raise
        except asyncio.CancelledError:
            logger.warning("engine.configure() was cancelled")
            if strict:
                raise
            return False

    def has_levels(self):
        """Return engine level support."""
        has_lv = self.has_skill_level() or self.has_handicap_level() or self.has_limit_strength() or self.has_strength()
        return self.level_support or has_lv

    def has_skill_level(self):
        """Return engine skill level support."""
        return bool(self.engine and "Skill Level" in self.engine.options)

    def has_handicap_level(self):
        """Return engine handicap level support."""
        return bool(self.engine and "Handicap Level" in self.engine.options)

    def has_limit_strength(self):
        """Return engine limit strength support."""
        return bool(self.engine and "UCI_LimitStrength" in self.engine.options)

    def has_strength(self):
        """Return engine strength support."""
        return bool(self.engine and "Strength" in self.engine.options)

    def has_chess960(self):
        """Return chess960 support."""
        return bool(self.engine and "UCI_Chess960" in self.engine.options)

    def has_ponder(self):
        """Return ponder support."""
        return bool(self.engine and "Ponder" in self.engine.options)

    def get_file(self):
        """Get File."""
        return self.file

    async def quit(self):
        """Quit engine."""
        self._analysis_allowed = False
        self._shutting_down = True
        if self.analyser:
            if not await self.stop_analysis():
                # Shutdown is the safe fallback: protocol.quit() bypasses
                # communicate(), followed by terminate/kill if needed.
                logger.warning("%s continuing direct shutdown after incomplete analyser stop", self.whoami)
        if self.playing and self.playing.is_waiting_for_move():
            self.playing.cancel()  # quit can force full cancel
        await self._shutdown_standard_engine()  # already awaits the process exit
        if self._keeps_fixed_engine_delays():
            await asyncio.sleep(1)  # MAME/PGN Replay timing was tuned with this pause
        await self._close_remote_connection()

    def _keeps_fixed_engine_delays(self) -> bool:
        """MAME adapters and the PGN Replay engine keep their old fixed quit/new-game pauses."""
        return self.is_mame or "PGN Replay" in self.engine_name

    async def _shutdown_standard_engine(self) -> None:
        """Attempt a graceful shutdown and escalate if the engine ignores us."""
        if not self.engine and not self.transport:
            return

        graceful = False
        if self.engine:
            try:
                await asyncio.wait_for(self.engine.quit(), timeout=ENGINE_QUIT_TIMEOUT)
                graceful = True
            except CancelledError:
                raise
            except EngineTerminatedError:
                graceful = True
            except asyncio.TimeoutError:
                logger.warning(
                    "%s engine failed to quit within %.1fs - terminating",
                    self.engine_name,
                    ENGINE_QUIT_TIMEOUT,
                )
            except Exception:
                logger.exception("error while shutting down %s", self.engine_name)

        if not graceful:
            await self._force_kill_transport()
        else:
            await self._wait_for_transport_exit(ENGINE_TERMINATE_TIMEOUT)

        if self.transport:
            try:
                self.transport.close()
            except Exception:
                logger.debug("transport close failed for %s", self.engine_name, exc_info=True)
        self.transport = None
        self.engine = None

    async def _close_remote_connection(self):
        """Close any open SSH connection."""
        if not self.remote_conn:
            return
        try:
            self.remote_conn.close()
            await self.remote_conn.wait_closed()
        except Exception:
            logger.debug("closing remote ssh connection failed for %s", self.engine_name, exc_info=True)
        self.remote_conn = None

    async def _force_kill_transport(self) -> None:
        """Send terminate/kill signals if the engine process ignores quit."""
        if not self.transport:
            return

        if self.is_mame and not self.is_remote:
            self._kill_process_group()
            await self._wait_for_transport_exit(ENGINE_KILL_TIMEOUT)
            return

        if not await self._terminate_and_wait():
            logger.warning("%s engine still running - killing process", self.engine_name)
            try:
                self.transport.kill()
            except ProcessLookupError:
                pass
            except Exception:
                logger.debug("transport kill failed for %s", self.engine_name, exc_info=True)
            await self._wait_for_transport_exit(ENGINE_KILL_TIMEOUT)

    def _kill_process_group(self) -> None:
        """Kill a MAME engine and its start script, and nothing else.

        SIGTERM is skipped: it would end the start script only, and MAME doesn't
        exit on it while the chessengine plugin waits for input.
        """
        if not self.transport:
            return
        logger.warning("%s engine failed to quit - killing its process group", self.engine_name)
        try:
            os.killpg(self.transport.get_pid(), signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            logger.debug("process group kill failed for %s", self.engine_name, exc_info=True)

    async def _terminate_and_wait(self) -> bool:
        """Send SIGTERM and wait for the engine to exit."""
        if not self.transport or self._transport_exited():
            return True
        try:
            self.transport.terminate()
        except ProcessLookupError:
            return True
        except Exception:
            logger.debug("transport terminate failed for %s", self.engine_name, exc_info=True)
        return await self._wait_for_transport_exit(ENGINE_TERMINATE_TIMEOUT)

    async def _wait_for_transport_exit(self, timeout: float) -> bool:
        """Wait until the current transport exits or timeout elapses."""
        if self._transport_exited():
            return True
        if not self.transport or timeout <= 0:
            return False
        deadline = self.loop.time() + timeout
        while not self._transport_exited():
            remaining = deadline - self.loop.time()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.1, remaining))
        return self._transport_exited()

    def _transport_exited(self) -> bool:
        """Return True if there is no transport or it already exited."""
        if not self.transport:
            return True
        try:
            get_returncode = getattr(self.transport, "get_returncode", None)
            if not get_returncode:
                return True
            return get_returncode() is not None
        except Exception:
            logger.debug("could not read returncode for %s", self.engine_name, exc_info=True)
            return True

    async def stop(self):
        """Stop background ContinuousAnalyser and/or force engine to move."""
        logger.debug(
            "engine.stop called (thinking=%s, waiting=%s)\n%s",
            self.is_thinking(),
            self.is_waiting(),
            "".join(traceback.format_stack(limit=6)),
        )
        outcome = await self.stop_with_outcome()
        self._last_analyser_stop_was_forced = outcome.forced
        return outcome.completed

    async def stop_with_outcome(self) -> AnalyserStopOutcome:
        """Stop analysis/search and return task-local analyser stop metadata."""
        outcome = await self._stop_analysis_with_outcome()
        if not outcome.completed:
            return outcome
        if not self.is_waiting():
            self.force_move()
        return outcome

    async def stop_analysis(self) -> bool:
        """Stop background ContinuousAnalyser and wait until it has fully stopped.

        ``True`` guarantees that the analyser task released the engine lease, so
        a subsequent send() → configure() call cannot race an in-flight stop or
        bestmove exchange. ``False`` tells callers not to issue another command.
        """
        outcome = await self._stop_analysis_with_outcome()
        self._last_analyser_stop_was_forced = outcome.forced
        return outcome.completed

    async def _stop_analysis_with_outcome(self) -> AnalyserStopOutcome:
        """Stop the analyser without routing its result through shared flags."""
        if self.analyser:
            outcome = await self.analyser._stop_async_with_outcome()
            if not outcome.completed:
                logger.error("%s analyser did not finish its stop/recovery transaction", self.whoami)
            return outcome
        return AnalyserStopOutcome(completed=True)

    def consume_forced_analyser_stop(self) -> bool:
        """Return whether the last analyser stop needed forced cancellation and clear the flag."""
        result = self._last_analyser_stop_was_forced
        self._last_analyser_stop_was_forced = False
        return result

    def force_move(self, timeout: float | None = None):
        """
        Force engine to move by issuing a stop and, if needed, cancelling a hung search.

        :param timeout: Seconds to wait; defaults to 5 for MAME and 2 for other engines.
        """
        if not self.engine or not self.playing:
            return

        if not self.playing.is_waiting_for_move():
            return

        logger.debug("forcing engine to make a move")
        # new chess lib does not have a stop call
        # issue 109 - use PlayingContinuousAnalysis force
        self.playing.force()

        if timeout is None:
            # MAME presses the emulated computer's move key and waits for its display.
            timeout = 5.0 if self.is_mame else 2.0
        if timeout and timeout > 0:
            self.loop.create_task(self._monitor_force_completion(timeout, self.playing, self.playing._task))

    async def _monitor_force_completion(
        self, timeout: float, playing: PlayingContinuousAnalysis, task: asyncio.Task | None
    ):
        """Wait for force() to finish, cancelling the search if it hangs."""
        try:
            if task is None:
                return
            done, _ = await asyncio.wait({task}, timeout=timeout)
            if done or self.playing is not playing or playing._task is not task:
                return
            logger.warning("force move timed out after %.1fs - cancelling hung engine", timeout)
            playing.cancel()
            playing.abort()
        except Exception:
            logger.exception("force move watchdog failed")

    def pause_pgn_audio(self):
        """Stop engine."""
        logger.info("pause audio old")
        # this is especially for pgn_engine
        if self.engine and hasattr(self.engine, "send_line"):
            self.engine.send_line("stop")

    def get_engine_limit(self, time_dict: dict) -> Limit:
        """convert time_dict to engine Limit for engine go command"""
        max_time = None
        try:
            logger.debug("molli: timedict: %s", str(time_dict))
            if "movestogo" in time_dict:
                moves = int(time_dict["movestogo"])
            else:
                moves = None
            if "wtime" in time_dict:
                white_t = float(time_dict["wtime"]) / 1000.0
            elif "movetime" in time_dict:
                # send max_time to search exactly N seconds
                white_t = None
                max_time = float(time_dict["movetime"]) / 1000.0
            else:
                white_t = None
                logger.debug("not sending white time to engine")
            if "btime" in time_dict:
                black_t = float(time_dict["btime"]) / 1000.0
            elif "movetime" in time_dict:
                # send max_time to search exactly N seconds
                black_t = None
                max_time = float(time_dict["movetime"]) / 1000.0
            else:
                black_t = None
                logger.warning("not sending black time to engine")
            white_inc = float(time_dict["winc"]) / 1000.0 if "winc" in time_dict else None
            black_inc = float(time_dict["binc"]) / 1000.0 if "binc" in time_dict else None
        except ValueError as e:
            logger.warning("wrong time control values %s", e)
            white_t = black_t = None
            white_inc = black_inc = 0
        use_time = Limit(
            time=max_time,
            white_clock=white_t,
            black_clock=black_t,
            white_inc=white_inc,
            black_inc=black_inc,
            remaining_moves=moves,
        )
        return use_time

    def get_engine_uci_options(self, time_dict: dict, limit: Limit):
        """add possible engine restrictions PicoDepth and PicoNode from uci options
        - ini file or user set values can be in input parameter time_dict
        - Result: add nodes and depth to the input parameter limit"""
        # issue #87 set Node and Depth restrictions for go
        # engine uci options in self.options have priority over time_dict
        # Node/Depth is a pair - take both from same priority source
        # this guarantees that we dont mix ini and uci file settings
        if "PicoNode" in self.options or "PicoDepth" in self.options:
            if "PicoDepth" in self.options and int(self.options["PicoDepth"]) > 0:
                limit.depth = int(self.options["PicoDepth"])
            # its allowed to send both uci Depth and Node to engine
            if "PicoNode" in self.options and int(self.options["PicoNode"]) > 0:
                limit.nodes = int(self.options["PicoNode"])
        else:
            if "depth" in time_dict and int(time_dict["depth"]) > 0:
                limit.depth = int(time_dict["depth"])
            # picochess will not send both, but prepare for future
            # not doing elif here like picochess - just if
            # TimeControl.uci() sends the menu/INI setting as "nodes", in thousands.
            # The singular key is still accepted as a raw node count.
            if "nodes" in time_dict and int(time_dict["nodes"]) > 0:
                limit.nodes = int(time_dict["nodes"]) * 1000
            elif "node" in time_dict and int(time_dict["node"]) > 0:
                limit.nodes = int(time_dict["node"])

    def drop_engine_uci_option(self, option: str):
        """drop an engine uci dummy option from self.options"""
        # user can override PicoDepth/PicoNode by dropping uci option
        # see priorities in get_engine_uci_opitons above
        if option in self.options:
            del self.options[option]
        logger.debug("user dropped dummyengine uci option %s", option)

    async def go(
        self,
        time_dict: dict,
        game: Board,
        result_queue: asyncio.Queue,
        root_moves: Optional[Iterable[chess.Move]],
        expected_turn: chess.Color | None = None,
        variant_board=None,
    ) -> bool:
        """Go engine.
        parameter game will not change, it is deep copied
        parameter variant_board: optional variant board (e.g., chess.variant.ThreeCheckBoard) that provides
                                 extended FEN for variant-aware engines like Fairy-Stockfish

        Returns True when a search was started; its result will arrive on result_queue:
        a PlayResult, an EngineError for an illegal or unreadable bestmove, or None.
        Returns False when no search was started; nothing will be put on result_queue."""
        if not self.engine:
            logger.error("go called but no engine loaded")
            return False

        if not self.playing:
            logger.warning("go called but playing engine not initialised yet")
            return False

        async with self.engine_lock:
            if self.playing.is_waiting_for_move():
                logger.debug("%s go() skipped - engine already thinking", self.whoami)
                return False
            if expected_turn is not None and game.turn != expected_turn:
                logger.warning(
                    "%s go() called with mismatching turn: board turn=%s expected=%s",
                    self.whoami,
                    game.turn,
                    expected_turn,
                )
            limit: Limit = self.get_engine_limit(time_dict)  # time restrictions
            self.get_engine_uci_options(time_dict, limit)  # possibly restrict Node/Depth
            # Use variant_board for FEN if provided, otherwise use standard game board
            board_for_engine = variant_board if variant_board is not None else game
            await self.playing.play_move(
                board_for_engine, limit=limit, ponder=self.pondering, result_queue=result_queue, root_moves=root_moves
            )
            return True

    async def start_analysis(self, game: chess.Board, limit: Limit | None = None, multipv: int | None = None) -> bool:
        """start analyser - returns True if if it was already running
        in current game position, which means result can be expected

        parameters:
        game: the game position to be analysed
        limit: limit for analysis - None means forever
        multipv: multipv for analysis - None means 1"""
        if self._shutting_down:
            logger.debug("%s start_analysis skipped - engine is shutting down", self.whoami)
            return False
        if not self._analysis_allowed:
            logger.debug("%s start_analysis skipped - engine setup not complete", self.whoami)
            return False
        if self.analyser and self.analyser.is_running():
            requested_depth = limit.depth if limit else None
            active_depth = self.analyser.get_limit_depth()
            requested_multipv = 1 if multipv is None else multipv
            active_multipv_value = self.analyser.get_multipv()
            active_multipv = 1 if active_multipv_value is None else active_multipv_value
            if requested_depth != active_depth or requested_multipv != active_multipv:
                logger.debug(
                    "%s restarting analysis after configuration change: depth %s -> %s, multipv %s -> %s",
                    self.whoami,
                    active_depth,
                    requested_depth,
                    active_multipv,
                    requested_multipv,
                )
                if not await self.stop_analysis():
                    logger.error("%s cannot restart analysis after an incomplete stop", self.whoami)
                    return False
            elif game.fen() != self.analyser.get_fen():
                await self.analyser.update_game(game)  # new position
                logger.debug("%s new analysis position", self.whoami)
                return False
            else:
                return True  # was running in this position with the requested configuration

        if not self.analyser or not self.analyser.is_running():
            if self.engine:
                async with self.engine_lock:
                    if self._shutting_down:
                        logger.debug("%s cannot start analysis - engine is shutting down", self.whoami)
                        return False
                    if not self.playing:
                        logger.debug("%s cannot start analysis - playing engine not initialised", self.whoami)
                    elif self.analyser is None:
                        logger.debug("%s cannot start analysis - analyser not initialised", self.whoami)
                    elif not self.playing.is_waiting_for_move():
                        self.analyser.start(game, limit=limit, multipv=multipv)
                    else:
                        # issue 109 - it is not allowed to start the analyser sister if playing is running
                        logger.debug("%s cannot start analysis - engine is thinking", self.whoami)
            else:
                logger.warning("start analysis requested but no engine loaded")
        return False

    def is_analyser_running(self) -> bool:
        """check if analyser is running"""
        return self.analyser is not None and self.analyser.is_running()

    def is_analyser_running_for(self, game: chess.Board) -> bool:
        """Return whether ContinuousAnalysis is running for this exact position."""
        if not self.analyser or not self.analyser.is_running():
            return False
        try:
            return self.analyser.get_fen() == game.fen()
        except AttributeError:
            return False

    async def get_thinking_analysis(self, game: chess.Board) -> dict:
        """get analysis info from playing engine - returns dict with info and fen"""
        # failed answer is empty lists
        result: dict[str, object] = {"info": [], "fen": ""}
        if self.playing and self.playing.is_waiting_for_move():
            latest = await self.playing.get_analysis()
            info_dict = latest.get("info") if latest else {}
            analysed_fen = latest.get("fen") if latest else ""
            if info_dict:
                result = {"info": [info_dict], "fen": analysed_fen or game.fen(), "game": None}
            else:
                result = {"info": [], "fen": analysed_fen or game.fen(), "game": None}
        else:
            logger.debug("get_thinking_analysis called but engine not thinking or playing engine missing")
        return result

    @staticmethod
    def _normalise_analysis(result: dict, game: chess.Board) -> None:
        """Fill gaps in a private snapshot, preserving reported depths and scores."""
        bestmove = result.pop("bestmove", None)
        lines = result.get("info") or []
        if not lines:
            lines = [{}]
        first = lines[0]
        depth = first.get("depth")
        if depth is None and first.get("pv"):
            depth = len(first["pv"])
        if not first.get("pv") and bestmove and game.is_legal(bestmove):
            first["pv"] = [bestmove]
            if depth is None:
                depth = 0
        if depth is not None:
            for line in lines:
                line.setdefault("depth", depth)
        result["info"] = lines if first else []

    async def get_analysis(self, game: chess.Board) -> dict:
        """get analysis info from engine - returns dict with info and fen
        key 'info': list of InfoDict (multipv)
        key 'fen': analysed board position fen"""
        # failed answer is empty lists
        result = {"info": [], "fen": ""}
        if not self._analysis_allowed:
            logger.debug("analysis requested while engine setup is incomplete")
            return result
        if self.analyser and self.analyser.is_running():
            if self.analyser.get_fen() == game.fen():
                snapshot = await self.analyser.get_analysis()
                if snapshot["game"] == self.game_id and snapshot["fen"] == game.fen():
                    self._normalise_analysis(snapshot, game)
                    result = snapshot
            else:
                logger.debug("analysis for old position")
                logger.debug("current new position is %s", game.fen())
        return result

    def is_analysis_limit_reached(self) -> bool:
        """return True if limit was reached for position being analysed"""
        if self.analyser and self.analyser.is_running():
            return self.analyser.is_limit_reached()
        return False

    async def get_latest_seen_depth(self) -> int:
        """return the latest depth seen in analysis info"""
        result = 0
        if self.analyser and self.analyser.is_running():
            result = await self.analyser.get_latest_seen_depth()
        else:
            # this is the famous - this should not happen log
            logger.debug("get_latest_seen_depth from engine but analyser not running")
        return result

    def is_thinking(self):
        """Engine thinking."""
        # as of issue 109 we have to check the playing sister
        return bool(self.playing and self.playing.is_waiting_for_move())

    def is_pondering(self):
        """Engine pondering."""
        # in the new chess module we are possibly idle
        # but have to inform picochess.py that we could
        # be pondering anyway
        return self.pondering

    def is_waiting(self):
        """Engine waiting."""
        # as of issue 109 we have to check the playing sister
        # @todo - check if all calls from picochess.py is really needed any more
        if self.playing:
            return not self.playing.is_waiting_for_move()
        return True

    async def wait_until_idle(self, timeout: float | None = None) -> bool:
        """Wait until the playing search is idle without exposing its implementation."""
        if not self.playing:
            return True
        return await self.playing.wait_until_idle(timeout)

    async def cancel_playing_search(self, timeout: float = 1.0) -> bool:
        """Cancel a stuck playing search and wait briefly for its cleanup."""
        if not self.playing or not self.playing.is_waiting_for_move():
            return True
        self.playing.cancel()
        self.playing.abort()
        return await self.playing.wait_until_idle(timeout)

    async def discard_search_for_mame_reset(self) -> bool:
        """Discard an unwanted search before an explicit MAME new-game reset.

        Only a reset makes it safe to abandon the protocol exchange without a
        bestmove. A normal stop must still wait for the emulated move key.
        """
        if not self.is_mame or not self.engine:
            return True
        if not await self.stop_analysis():
            return False
        async with self.engine_lock:
            playing = self.playing
            if playing:
                playing._cancel_event.set()
            # python-chess cannot finish a NEW next_command with set_finished().
            # Detach it before finishing the active command, whose callback would
            # otherwise start it against the position we are about to reset.
            pending = self.engine.next_command
            self.engine.next_command = None
            if pending is not None:
                pending.result.cancel()
                pending.finished.cancel()
            command = self.engine.command
            if command is not None:
                command.set_finished()
            if playing and playing._task:
                try:
                    await asyncio.shield(playing._task)
                except CancelledError:
                    if not playing._task.cancelled():
                        raise
        return True

    def is_ready(self):
        """Engine waiting."""
        return True  # should not be needed any more

    async def send_terminal_position_to_mame(self, game: Board) -> bool:
        """Notify an idle MAME adapter of a user move that ended the game.

        This deliberately sends only ``position``.  There is no following
        ``go`` or ``isready`` because retro engines may use the position update
        to show their native end-of-game reaction and PicoChess must not wait
        for a reply.
        """
        if not self.engine or not self.is_mame:
            return False

        async with self.engine_lock:
            if self.playing and self.playing.is_waiting_for_move():
                # A Brain-mode ponder or a just-stopped search may still be
                # releasing python-chess's active command. Coordinate with
                # that earlier search, but never wait indefinitely. Once the
                # position is written below there is deliberately no response
                # wait of any kind.
                idle = await self.playing.wait_until_idle(timeout=2.5)
                if not idle:
                    logger.warning("MAME terminal position skipped because engine is still thinking")
                    return False

            logger.debug("sending terminal position to mame engine: %s", game.fen())
            self.engine._position(copy.deepcopy(game))
            return True

    async def newgame(
        self,
        game: Board,
        send_ucinewgame: bool = True,
        send_position_to_mame: bool = False,
    ):
        """Engine sometimes need this to setup internal values.
        parameter game will not change.

        ``send_position_to_mame`` is a narrow compatibility path for custom
        setup positions such as Position -> Scan and Position -> Set Pos.
        Picochess V3 sent the position to the engine as part of ``newgame()``
        and then waited for ``readyok``, while V4 normally leaves position
        transmission and readiness synchronization to the next python-chess
        search command.
        """
        if self.analyser and self.analyser.needs_recovery():
            recovered = await self._recover_from_failed_analyser_stop(
                "new game requested after analyser protocol failure"
            )
            if recovered and self.analyser:
                self.analyser.clear_failure()
        if self.engine:
            async with self.engine_lock:
                # as seen in issue #78 need to prevent simultaneous newgame and start analysis
                self.game_id += 1
                if self.analyser:
                    self.analyser.set_game_id(self.game_id)  # chess lib signals ucinewgame in next call to engine
                    await self.analyser.update_game(game)  # analysing sister starts from new game
                if self.playing:
                    self.playing.set_game_id(self.game_id)  # chess lib signals ucinewgame in next call to engine
                    self.playing.cancel()  # cancel any ongoing playing sister
                if self._keeps_fixed_engine_delays():
                    await asyncio.sleep(0.3)  # wait for analyser to stop
                elif self.playing:
                    # let a cancelled search settle before the next search command
                    if not await self.playing.wait_until_idle(timeout=0.3):
                        logger.warning("%s still searching 0.3 s after new game, continuing", self.whoami)
                # @todo we could wait for ping() isready here - but it could break pgn_engine logic
                # do not self.engine.send_line("ucinewgame"), see read_pgn_file in picochess.py
                # it will confuse the engine when switching between playing/non-playing modes
                # but: issue #72 at least mame engines need ucinewgame to be sent
                # we force it here and to avoid breaking read_pgn_file I added a default parameter
                # due to errors with readyok response crash issue #78 restrict to mame
                if (self.is_mame or "PGN Replay" in self.engine_name) and send_ucinewgame:
                    # most calls except read_pgn_file newgame, and load new engine
                    if "PGN Replay" in self.engine_name:
                        # Legacy pgn_engine expects isready to load games before ucinewgame.
                        try:
                            logger.debug("sending isready ping before ucinewgame")
                            await asyncio.wait_for(self.engine.ping(), timeout=2.0)
                        except (asyncio.TimeoutError, EngineTerminatedError, OSError, AssertionError) as exc:
                            logger.warning("engine isready ping failed before ucinewgame: %s", exc)
                    logger.debug("sending ucinewgame to engine")
                    if self.is_mame:
                        # Keep python-chess in sync with the ucinewgame that we
                        # send eagerly for MAME. Otherwise the next play() sees
                        # the incremented game id as unannounced and sends a
                        # second ucinewgame/isready before position/go.
                        self.engine._ucinewgame()
                        self.engine.game = self.game_id
                    else:
                        self.engine.send_line("ucinewgame")  # force ucinewgame to engine
                if self.is_mame and send_position_to_mame:
                    logger.debug("sending setup position to mame engine: %s", game.fen())
                    self.engine._position(copy.deepcopy(game))
                    try:
                        logger.debug("sending isready ping after mame setup position")
                        # Do not wrap this ping in wait_for(). Cancelling a
                        # python-chess ping leaves its protocol command active;
                        # a late readyok then corrupts the command state.
                        # V3 also waited until the MAME adapter was ready.
                        await self.engine.ping()
                    except (EngineTerminatedError, OSError, AssertionError) as exc:
                        logger.warning("mame engine isready ping failed after setup position: %s", exc)
        else:
            logger.error("newgame requested but no engine loaded")

    def set_mode(self, ponder: bool = True):
        """Set engine ponder mode for a playing engine"""
        self.pondering = ponder  # True in BRAIN mode = Ponder On menu
        self._analysis_allowed = True

    async def startup(self, options: dict, rating: Optional[Rating] = None) -> bool:
        """Startup engine. Returns True on success, False on invalid config."""
        # A level change re-runs startup() without a following set_mode().
        analysis_was_allowed = self._analysis_allowed
        self._analysis_allowed = False
        parser = configparser.ConfigParser()
        parser.optionxform = str  # type: ignore

        if not options:
            success = bool(parser.read(self.get_file() + ".uci"))
            if success:
                sections = parser.sections()
                if sections:
                    options = dict(parser[sections.pop()])
                else:
                    logger.warning("uci file has no sections: %s.uci", self.get_file())
                    return False

        self.level_support = bool(options)

        self.options = options.copy()

        # Name is a PicoChess display-name override, not an option for the UCI
        # engine. In .uci files it normally comes from the DEFAULT section and
        # is inherited by each level section.
        if "Name" in self.options:
            configured_name = str(self.options.pop("Name")).strip()
            if configured_name:
                self.engine_name_override = configured_name
                self.engine_name = configured_name

        # Extract PicoChess-specific Variant option (not sent to engine via configure())
        # This allows .uci files to specify a chess variant like "3check"
        if "Variant" in self.options:
            self.variant = self.options["Variant"]
            del self.options["Variant"]
            logger.info("Engine variant set to: %s", self.variant)
        else:
            self.variant = "chess"

        # Handle UCI_Variant separately - python-chess blocks this option in configure()
        # because it "automatically manages" it based on board type. We send it directly
        # to the engine before configure() is called. Store it in instance variable so
        # it can be re-sent when options change (e.g., level changes).
        if "UCI_Variant" in self.options:
            self.uci_variant = self.options["UCI_Variant"]
            del self.options["UCI_Variant"]
            logger.info("UCI_Variant will be sent directly to engine: %s", self.uci_variant)

        analysis_option = None
        if "Analysis" in self.options:
            analysis_option = self.options["Analysis"]
            del self.options["Analysis"]
        allow_analysis = self._parse_bool_flag(analysis_option) if analysis_option is not None else True
        self.legacy_analysis_mode = not allow_analysis
        self._engine_rating(rating)
        self._variant_sent = False  # (re-)starting engine config — allow UCI_Variant to be sent
        logger.debug("setting engine with options %s", self.options)
        await self.send()
        # A rejected option keeps the engine usable with its previous options.
        self._analysis_allowed = analysis_was_allowed
        self._apply_playing_mode_policy()

        logger.debug("Loaded engine [%s]", self.get_name())
        if self.is_mame:
            logger.info(
                "MAME capabilities [position=%s, edit=%s, info=%s]",
                self.mame_capabilities.position,
                self.mame_capabilities.edit,
                self.mame_capabilities.info,
            )
        logger.debug("Supported options [%s]", self.get_options())
        return True

    @staticmethod
    def _parse_bool_flag(value) -> bool:
        """Interpret PicoChess-specific boolean flags."""
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y")

    def _engine_rating(self, rating: Optional[Rating] = None):
        """
        Set engine_rating; replace UCI_Elo 'auto' value with rating.
        Delete UCI_Elo from the options if no rating is given.
        """
        uci_elo_option_string = None
        if UCI_ELO in self.options:
            uci_elo_option_string = UCI_ELO
        elif UCI_ELO_NON_STANDARD in self.options:
            uci_elo_option_string = UCI_ELO_NON_STANDARD
        elif UCI_ELO_NON_STANDARD2 in self.options:
            uci_elo_option_string = UCI_ELO_NON_STANDARD2
        if uci_elo_option_string is not None:
            uci_elo_option = self.options[uci_elo_option_string].strip()
            if uci_elo_option.lower() == "auto" and rating is not None:
                self._set_rating(self._round_engine_rating(int(rating.rating)))
            elif uci_elo_option.isnumeric():
                self.engine_rating = int(uci_elo_option)
            elif "auto" in uci_elo_option and rating is not None:
                uci_elo_with_rating = uci_elo_option.replace("auto", str(int(rating.rating)))
                try:
                    evaluated = safe_eval_elo(uci_elo_with_rating)
                    self._set_rating(evaluated)
                    self.uci_elo_eval_fn = uci_elo_option  # save evaluation function for updating engine ELO later
                except (ValueError, ZeroDivisionError) as e:
                    logger.error("invalid option set for %s=%s, exception=%s", uci_elo_option_string, uci_elo_with_rating, e)
                    del self.options[uci_elo_option_string]
            else:
                del self.options[uci_elo_option_string]

    def _set_rating(self, value: int):
        self.engine_rating = value
        self._set_uci_elo_to_engine_rating()
        self.is_adaptive = True

    def _round_engine_rating(self, value: int) -> int:
        """Round the value up to the next 50, minimum=500"""
        return max(500, int(value / 50 + 1) * 50)

    async def update_rating(self, rating: Rating, result: Result) -> Rating:
        """Send the new ELO value to the engine and save the ELO and rating deviation"""
        if not self.is_adaptive or result is None or self.engine_rating < 0:
            return rating
        new_rating = rating.rate(Rating(self.engine_rating, 0), result)
        if self.uci_elo_eval_fn is not None:
            # evaluation function instead of auto?
            uci_elo_with_rating = self.uci_elo_eval_fn.replace("auto", str(int(new_rating.rating)))
            try:
                self.engine_rating = safe_eval_elo(uci_elo_with_rating)
            except (ValueError, ArithmeticError) as e:
                logger.error("invalid UCI_Elo update expression=%s, exception=%s", uci_elo_with_rating, e)
                self.uci_elo_eval_fn = None
                self.engine_rating = self._round_engine_rating(int(new_rating.rating))
        else:
            self.engine_rating = self._round_engine_rating(int(new_rating.rating))
        self._save_rating(new_rating)
        self._set_uci_elo_to_engine_rating()
        await self.send()
        return new_rating

    def _set_uci_elo_to_engine_rating(self):
        if UCI_ELO in self.options:
            self.options[UCI_ELO] = str(int(self.engine_rating))
        elif UCI_ELO_NON_STANDARD in self.options:
            self.options[UCI_ELO_NON_STANDARD] = str(int(self.engine_rating))
        elif UCI_ELO_NON_STANDARD2 in self.options:
            self.options[UCI_ELO_NON_STANDARD2] = str(int(self.engine_rating))

    def _save_rating(self, new_rating: Rating):
        write_picochess_ini("pgn-elo", max(500, int(new_rating.rating)))
        write_picochess_ini("rating-deviation", int(new_rating.rating_deviation))

    async def handle_bestmove_0000(self, game: chess.Board, timeout: float = 2.0, variant_board=None) -> str:
        """
        Handle 'bestmove 0000' from a UCI engine using python-chess UciProtocol.

        Returns PGN-style result strings:
            "1-0"       → White wins (Black checkmated or resigned)
            "0-1"       → Black wins (White checkmated or resigned)
            "1/2-1/2"   → Stalemate or draw
            "*"         → Engine dead/unresponsive (game not yet decided)

        variant_board: optional variant-specific board (chess.variant.ThreeCheckBoard, AtomicBoard, etc.)
                       for detecting variant-specific game endings.
        """

        # --- Phase 0: Variant-specific terminal states ---
        if variant_board is not None:
            if hasattr(variant_board, "is_variant_end") and variant_board.is_variant_end():
                winner = variant_board.result()
                if winner == "1-0" or winner == "0-1":
                    return winner
                return "1/2-1/2"
            # For atomic: check if a king is missing (exploded)
            if hasattr(variant_board, "king"):
                if variant_board.king(chess.WHITE) is None:
                    return "0-1"
                if variant_board.king(chess.BLACK) is None:
                    return "1-0"

        # --- Phase 1: Legitimate terminal states ---
        if game.is_checkmate():
            return "0-1" if game.turn == chess.WHITE else "1-0"

        if (
            game.is_stalemate()
            or game.is_insufficient_material()
            or game.is_seventyfive_moves()
            or game.is_fivefold_repetition()
        ):
            return "1/2-1/2"

        # Some engines, notably dedicated computers running through MAME,
        # report ``bestmove 0000`` when they claim an optional draw. Do not
        # ping after that final answer, but still distinguish a protocol whose
        # process has demonstrably terminated from one that is merely silent.
        if game.can_claim_threefold_repetition() or game.can_claim_fifty_moves():
            return "1/2-1/2" if self._engine_process_alive() else "*"

        # --- Phase 2: No legal reason for 0000 → probe engine health ---
        try:
            if not self.engine:
                raise chess.engine.EngineTerminatedError("engine not available")
            await asyncio.wait_for(self.engine.ping(), timeout=timeout)
            logger.warning(
                "%s returned bestmove 0000 in non-terminal position %s; responsive engine interpreted as resignation",
                self.whoami,
                game.fen(),
            )
            return "0-1" if game.turn == chess.WHITE else "1-0"

        except (asyncio.TimeoutError, chess.engine.EngineTerminatedError, OSError):
            # Engine not responsive ⇒ crashed/hung
            return "*"
        except AssertionError as exc:
            logger.warning("engine ping failed with unexpected state: %s", exc)
            # Engine not responsive ⇒ crashed/hung
            return "*"
