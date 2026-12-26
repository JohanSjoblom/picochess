# Picochess UCI Agent Notes

## UciEngine Boundary

`UciEngine` exists to isolate `picochess.py` and `picotutor.py` from direct
`python-chess` engine/protocol details. The main Picochess code should not need
to know how the underlying chess library starts analysis, stops analysis,
returns best moves, exposes info packets, handles protocol state, or requires
workarounds.

When updating `uci/engine.py`, preserve this boundary:

- Keep chess-library-specific mechanics inside `UciEngine`,
  `ContinuousAnalysis`, and `PlayingContinuousAnalysis`.
- Keep `picochess.py` focused on game mode policy, move flow, clock/web output,
  and tutor-versus-engine routing.
- Prefer adapting `UciEngine`'s API when the chess library changes instead of
  leaking new library behavior into Picochess main logic.

## Async Loop Rule

UCI engine work must preserve Picochess's single shared `asyncio` loop design.
Do not reintroduce threads or blocking waits in `uci/engine.py`.

- Engine searches, analysis streams, stop handling, force-move handling, and
  lease waiting must be async and must yield control to the shared event loop.
- Long-running UCI operations belong in background async tasks, as
  `ContinuousAnalysis` and `PlayingContinuousAnalysis` already do.
- Caller-facing methods should await async coordination or return cached state;
  they should not busy-wait or block the event loop while an engine thinks.
- Use `asyncio` primitives such as tasks, locks, events, queues, and sleeps for
  coordination with the rest of Picochess.

## Two Analysis Sisters

`uci/engine.py` intentionally has two sister classes for engine analysis:
`ContinuousAnalysis` and `PlayingContinuousAnalysis`. This is a deliberate
two-class design, not accidental duplication. Do not refactor them into one
class.

`ContinuousAnalysis` is the watching/analyser sister:

- It is the eternal analyser used when Picochess or PicoTutor wants analysis of
  a board position without asking the engine to play a move.
- It is started, updated, and stopped by the CPU-saving lifecycle logic in the
  root `AGENTS.md`: `picochess.py` controls the selected main engine analyser,
  and `picotutor.py` controls the tutor analyser.
- It caches the latest `InfoDict` list received from the chess engine so callers
  can poll the latest available analysis without triggering a new search.
- It supports position, depth, and multipv updates while preserving the idea of
  one long-running analysis worker.

`PlayingContinuousAnalysis` is the playing/thinking sister:

- It replaces the normal `python-chess` `play()` path for engines where
  Picochess needs live info while the engine is thinking about its move.
- The newer `python-chess` `play()` API does not provide the ongoing analysis
  stream Picochess needs for clock and web engine-thinking output.
- It therefore uses `engine.analysis()` as a timed, play-like search, keeps the
  latest thinking info cached, stops the analysis when time/force/cancel says
  the move should be chosen, then builds a `PlayResult` from the analysis
  `bestmove` result.
- From the rest of Picochess, this should behave like the engine is playing a
  move, while still exposing cached thinking analysis through
  `get_thinking_analysis()`.

### Ponder terminology

Do not treat V4's primary `PlayingContinuousAnalysis` path as a classic UCI
ponder/ponder-hit implementation.

- The normal modern-engine path calls `engine.analysis()` and never sends a
  later `ponderhit`. A returned ponder move may still be cached as continuation
  information, but that does not create a live ponder-hit lifecycle.
- The `ponder` argument currently reaches `engine.play()` only on the fallback
  path where the analysis info loop is disabled, that is for configured
  legacy-analysis engines. MAME engines use the info loop for their own search
  (the chessengine plugin sends live info lines) but still skip the engine
  analyser on the user's turn. This residual path must be audited before removing
  the argument or related state completely.
- Do not add new engine coordination, timeout, or MAME behavior that depends on
  `ponder_hit` being meaningful. Coordinate active searches through the
  existing async playing state and engine-lease lifecycle instead.

The two sisters must not be collapsed into a plain `play()` call, one generic
helper, a shared base class, or a mode-flagged combined analyser. Keep the
separate classes unless the project owner explicitly asks for an architecture
change. Small shared utility functions are acceptable only when they do not hide
or weaken the separation between watching analysis and playing analysis.

## UciEngine Analysis Contract

`UciEngine` provides cached analysis results to its callers. From the caller's
point of view, `get_analysis()` and `get_thinking_analysis()` read the latest
analysis information already received from the chess engine; they do not start a
new deep search and should not be treated as synchronous analysis requests.

Keep these rules intact when changing `uci/engine.py`:

- `start_analysis()` owns the lifecycle of `ContinuousAnalysis`. If analysis is
  already running for the same position and configuration, it keeps the
  existing analyser. A position change updates the running analyser; a depth or
  effective MultiPV change cleanly stops and restarts it so the new search
  command receives the requested configuration. Treat `multipv=None` and
  `multipv=1` as equivalent.
- `ContinuousAnalysis` stores the latest received `InfoDict` list in
  `_analysis_data` while its background task consumes engine analysis output.
- For an unchanged game and position, allow one retry after a watching search
  finishes naturally, regardless of the info received. Release the lease before
  waiting and retain the first snapshot if the retry is silent. Stops and
  preemption do not count as completions. Reaching the requested depth still
  ends the search without a retry. Only a real depth limit sets `limit_reached`.
- `ContinuousAnalysis.get_analysis()` returns a deep-copied snapshot of that
  cached data, the final best move if available, the FEN and the game id.
- `UciEngine.get_analysis()` normalises the copy for MainLoop and PicoTutor.
  Preserve reported depths. Fill missing depths from PV1's depth or, if absent,
  its length in plies. With no PV, a legal final move can supply a one-move
  line with depth zero if no depth was reported. Never infer a score or book
  origin. Keep these fallbacks out of the raw cache and depth-limit checks.
- `UciEngine.get_analysis(game)` should return cached analyser data only when
  analysis is allowed, the analyser is running, and the analyser FEN matches the
  caller's board. For stale or unavailable analysis it should return an empty
  result rather than starting a new search.
- `UciEngine.get_thinking_analysis(game)` reads cached information from
  `PlayingContinuousAnalysis` while the playing engine is thinking. It is the
  engine-turn counterpart to `get_analysis()`.
- `stop_analysis()` must wait for the background analyser to release the engine
  lease before returning. This prevents later UCI commands from racing an
  in-flight analysis stop or `bestmove` exchange.
- A readiness poll timeout does not make python-chess's active `ping()` command
  safe to abandon. Poll it in short intervals while retaining the engine lease;
  no `configure()`, `analysis()`, or `play()` command may use the same protocol
  until the ping completes or that protocol has been retired.
- The current readiness timing uses 0.5-second polls and a separate 5-second
  definitive deadline. The short poll keeps the shared loop responsive; the
  longer deadline tolerates a loaded Raspberry Pi without allowing a missing
  `readyok` to block a playing search indefinitely.
- An ordinary analyser stop while that ping is pending continues waiting for
  `readyok` up to the same definitive deadline. Do not restart a healthy but
  loaded engine merely because the usual one-second analyser-stop window
  elapsed.
- When the definitive readiness deadline expires, retire the old protocol
  before releasing the lease. `UciProtocol.quit()` is suitable because
  python-chess 1.11.2 sends `quit` directly rather than dispatching another
  command. If the engine ignores it, escalate through transport terminate/kill.
- Forced analyser cancellation currently allows up to 10 seconds for the
  bounded shutdown/restart transaction. This exceeds the normal 3-second quit,
  2-second terminate, and 1-second kill windows and leaves time to start and
  configure the replacement. Lease release remains an unconditional final step,
  including when cancellation propagates after recovery.
- Keep timeout/pending distinct from readiness failure. A pending poll retains
  the command and lease; protocol-state errors enter recovery, while engine
  termination ends the worker. `stop_analysis()` returns `False` for an
  incomplete stop/recovery transaction; callers that would issue another
  engine command must abort that operation rather than silently continuing.
- Keep the incomplete-stop boolean and `_last_analyser_stop_was_forced`
  distinct but related: the boolean says whether the complete stop/recovery
  transaction finished, while the existing flag says whether successful
  completion required task cancellation. Do not add another persistent failure
  flag.
- Handle every `stop_analysis()` result according to its caller:
  - `UciEngine.quit()` may continue with direct `quit` and transport shutdown,
    which do not dispatch a competing `communicate()` command.
  - `UciEngine.stop()` must not force the playing search after a failed
    analyser stop.
  - `UciEngine.start_analysis()` must not start replacement analysis after a
    failed stop.
  - The main-loop checkpoint restore and loaded-game transition must abort
    before changing position or issuing later engine commands.
  - Main-loop analyser-policy reconciliation may only log the failure because
    that stop branch issues no follow-up command.
  - PicoTutor must defer its option/configuration change after a failed stop.

The main Picochess and PicoTutor policy layers decide when analysis should run.
Do not move mode, tutor, clock, or web display routing policy into `UciEngine`.

## Engine `.uci` Options

Each chess engine has its own `.uci` config file. `UciEngine.startup()` reads
that config when no options dict is supplied, takes the selected section, and
stores a copy in `self.options`. Callers can also pass an options dict directly,
for example when changing levels or engines.

Keep these option rules intact:

- `self.options` is the stored Picochess view of the configured engine options.
  `get_pgn_options()` returns this stored dict for PGN/header and restart use.
- `send()` must not blindly send every key in `self.options` to the chess
  engine. It filters options against `self.engine.options` before calling
  `engine.configure()`.
- Some `.uci` entries are Picochess control values, not normal UCI engine
  options. Current examples include `Variant`, `Analysis`, `UCI_Variant`,
  `PicoDepth`, and `PicoNode`.
- `Variant` is stored in `self.variant` and is not sent through
  `engine.configure()`.
- `Analysis` controls legacy analysis handling and is removed from
  `self.options`.
- `UCI_Variant` is stored in `self.uci_variant` and sent directly with
  `send_line()` because `python-chess` blocks it in `configure()`.
- `PicoDepth` and `PicoNode` are deliberate pseudo-UCI settings. They may come
  from the engine `.uci` file and stay in `self.options`, but they are not real
  engine options. They are applied by `get_engine_uci_options()` to the
  `chess.engine.Limit` passed into the two analysis sisters / play-like search.
- `PicoDepth` and `PicoNode` have priority over time-control `depth` / `node`
  values, and they are treated as a pair so Picochess does not mix `.uci` and
  runtime sources.
- User menu overrides can remove these pseudo-options with
  `drop_engine_uci_option()`, allowing runtime depth/node values to take over.

## MAME New-Game And Position Synchronization

MAME adapters are timing-sensitive and require a compatibility path that is
deliberately narrower than normal python-chess engine handling.

- An explicit New Game discards the obsolete MAME playing search before the
  ordinary force-move paths run. No bestmove is needed because `ucinewgame`
  resets the emulated computer. Invalidate old search results, stop watching
  analysis, detach pending python-chess commands, and finish the old playing
  worker before resetting. This command abandonment is safe only for reset;
  ordinary forced moves still require a bestmove exchange.
  Follow the root [Engine Search Result Ownership](../AGENTS.md#engine-search-result-ownership)
  rules when consuming the discarded result, including `None`.
- Forced moves default to 5 seconds for MAME and 2 seconds for other engines.
  A force watchdog belongs to its original search task and must never cancel
  a later search or a replacement engine.

- Issue #72 established that MAME needs an eager `ucinewgame`. Waiting for
  python-chess to send it with the first search is too late for these adapters.
- Send the eager command through python-chess's protocol state and synchronize
  its recorded game identifier. Otherwise the next `play()` or `analysis()`
  sees an unannounced game id and sends a duplicate `ucinewgame`/`isready`.
- Scan, MAME Set Pos, and normal Read Game with MAME must send the resulting
  position immediately after the eager new-game command and then await
  `ping()` / `readyok` before continuing.
- Do not wrap the post-position MAME `ping()` in `asyncio.wait_for()`. Cancelling
  a python-chess ping leaves its protocol command active; a late `readyok` can
  then corrupt command state and break the following lever/switch-sides search.
- Preserve Set Pos and Read Game history only when the MAME Lua interface
  reports `edit`. With `pos` but without `edit`, calculate the requested final
  position and use its FEN as a fresh live game root so later normal moves
  remain incremental. Scan remains a fresh, stackless position naturally
  because an eboard placement has no move history.
- Keep `send_position_to_mame` and eager `send_ucinewgame` opt-in. These
  workarounds must not alter modern UCI engines or the built-in PGN Replay
  workflow.
- Preserve the command order: eager `ucinewgame`, `position`, then `isready` /
  `readyok`. Do not start analysis or a playing search concurrently with this
  setup sequence.
- Apply the same eager sequence after reopening a crashed MAME playing engine.
  An `edit` interface receives the retained root and move stack. A `pos`-only
  interface receives the current final FEN as a fresh root; Picochess defers
  clearing its live stack until the pending automatic takeback has had an
  opportunity to consume the expected move, and always clears it before the
  next search.

## Legacy PGN Replay Engine

The `"PGN Replay"` engine is a special historical UCI engine. It is not a normal
analysing chess engine.

- It returns moves from a configured PGN file and may send `ABORT` /
  `bestmove 0000` when the PGN game is over.
- It does not provide normal analysis output. Do not make `UciEngine` analysis
  assumptions that require this engine to behave like Stockfish.
- `newgame()` has a special `"PGN Replay"` branch that pings before sending
  `ucinewgame`; the legacy engine expects that ordering while loading games.
- `handle_bestmove_0000()` must continue to distinguish real terminal positions,
  resignations, and dead/unresponsive engines. Picochess relies on this when a
  replay-like engine returns no move.
- Keep PGN replay-engine compatibility in mind when changing engine startup,
  `ucinewgame`, `isready`, stop, or bestmove handling.
