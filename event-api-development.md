# Build an observer for the PicoChess Event API

A narrator, animated board or streaming overlay can follow a game through a
read-only WebSocket on the machine running PicoChess. PicoChess owns the game,
clocks and engine searches. Your application owns its display, commentary,
settings and lifecycle. Several observers can follow the same game at once.

## See the first event

[Enable the API](event-api.md#enable-the-event-api) and use the configured web port.
In your own directory, install Tornado with `python3 -m pip install tornado` in a
virtual environment. Save this as `observe.py` and run `python3 observe.py`.

```python
import asyncio
import json
from tornado.websocket import websocket_connect

async def observe():
    ws = await websocket_connect("ws://127.0.0.1:8080/api/v1/events")
    try:
        while raw := await ws.read_message():
            msg = json.loads(raw)
            if msg["version"] != 1:
                raise ValueError("Unsupported Event API version")
            print(msg["event"], msg["data"], flush=True)
    finally:
        ws.close()

asyncio.run(observe())
```

Connect during a game. The first message is a complete snapshot. Play a move
and look for `game.move`. For connection recovery, restart this script through
a [service manager](event-api.md#start-observers-automatically-on-raspberry-pi-or-linux)
or reconnect in your application with a short delay.

## Choose a starting point

- For a narrator, copy [commentator.py](examples/event_api/commentator.py) and install
  `python-chess` alongside Tornado. Add patterns to `describe_move`. To recognise a
  capture, apply the UCI move to the board described by `fen_before`. For en passant
  the captured pawn occupies a different square from the destination.
- For artwork, copy [board.py](examples/event_api/board.py) and
  [board.html](examples/event_api/board.html) together. Replace `render` with your
  own renderer. Animate a confirmed move from `fen_before` and finish at `fen`.
  Castling moves two pieces and promotion can change the moving piece.

PicoChess accepts loopback connections. Browsers also send an Origin header.
A page served on port 8765 that opens a WebSocket directly on port 8080 can
receive HTTP 403. The board example uses a local Python process to open the
WebSocket and forwards events to its own page over `EventSource("/events")`.
A page served by PicoChess itself can use a same-origin WebSocket.

## Follow one game

Read each JSON envelope's `event` and dispatch on its name. The fields for that
event live under `data`. The examples below form one stream with illustrative
Watcher and analysis values. Each JSON block below represents one WebSocket message.

### Connect and subscribe

You receive every topic by default. To filter the stream, send a JSON text frame
like the following one. A board can use just `game.*`.

```json
{"action":"subscribe","topics":["game.*","tutor.evaluation"]}
```

Each request replaces the previous selection. Use exact names or a namespace
wildcard such as `analysis.*`. An empty list selects zero ongoing events.
The server sends another full snapshot after each subscription. Apply it even
if it repeats the current sequence. The examples below use the default subscription.

- `version` identifies the experimental protocol. Handle extra fields and skip unknown event names.
- `sequence` counts events across all topics. Filtering can leave gaps. A snapshot
  covers everything through its sequence. Discard local history and pending work
  when reconnecting and rebuild from the new snapshot.
- `game_id` advances on `game.started`. `position_id` identifies a particular
  visit to a position. A takeback can restore an identical FEN with a fresh ID.
  Both counters belong to the running server and can repeat after restart.

### Synchronise the board

A connection during startup can have a null `fen`. Wait for a position before
drawing pieces. On a mid-game connection draw `fen` immediately. To recover
history, start at `initial_fen` and replay `moves` in UCI order. A custom root
can have an empty history. Keep `pending_move` separate from the confirmed moves.
The `analysis` object caches the latest lines by source. Check each entry's FEN.

```json
{
  "version": 1,
  "event": "state.snapshot",
  "sequence": 0,
  "game_id": 0,
  "position_id": 0,
  "data": {
    "fen": null,
    "initial_fen": null,
    "moves": [],
    "pending_move": null,
    "analysis": {},
    "result": null
  }
}
```

```json
{
  "version": 1,
  "event": "game.started",
  "sequence": 1,
  "game_id": 1,
  "position_id": 1,
  "data": {
    "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "initial_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "moves": [],
    "pending_move": null,
    "analysis": {},
    "result": null
  }
}
```

### Comment on a confirmed move

`uci` gives the origin and destination squares plus an optional promotion piece.
`san` is the move in standard algebraic notation. The two FENs describe the
position before and after the move. Opening name and ECO code can be null.

```json
{
  "version": 1,
  "event": "game.move",
  "sequence": 2,
  "game_id": 1,
  "position_id": 2,
  "data": {
    "uci": "f2f3",
    "san": "f3",
    "fen_before": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "fen": "rnbqkbnr/pppppppp/8/8/8/5P2/PPPPP1PP/RNBQKBNR b KQkq - 0 1",
    "opening": null,
    "eco": null
  }
}
```

```json
{
  "version": 1,
  "event": "tutor.evaluation",
  "sequence": 3,
  "game_id": 1,
  "position_id": 2,
  "data": {
    "uci": "f2f3",
    "nag": 6,
    "depth": 16,
    "centipawn_loss": 85,
    "best_move_san": "e4"
  }
}
```

Match a verdict to the move using `game_id`, `position_id` and `data.uci`.
Discard delayed commentary when the position changes. A move can receive no
verdict. Watcher settings, analysis depth and which annotations PicoTutor stores
all affect availability. Proceed with board-based commentary immediately.

`nag` is a numeric annotation glyph. Values 0 through 6 correspond to an
unmarked move, `!`, `?`, `!!`, `??`, `!?` and `?!` respectively. `depth` is in plies.
`centipawn_loss` measures the difference from the best move for the mover. Zero
is valid. Treat null measurements as unavailable. `best_move_san` names the
preferred move. Explaining a particular tactical loss needs the continuation
for the played move. Issue #671 tracks that extension.

### Preview an engine reply

On a physical board, highlight an announcement while the player places the
pieces. Its FEN is the position **before** the engine move. If the player asks
for an alternative, remove the first highlight and show the replacement.
Animate once when the confirmed move arrives. A reconnect during this interval
restores the highlight from `pending_move`.

```json
{
  "version": 1,
  "event": "game.move_announced",
  "sequence": 4,
  "game_id": 1,
  "position_id": 2,
  "data": {
    "uci": "c7c5",
    "fen": "rnbqkbnr/pppppppp/8/8/8/5P2/PPPPP1PP/RNBQKBNR b KQkq - 0 1"
  }
}
```

```json
{
  "version": 1,
  "event": "game.move_cancelled",
  "sequence": 5,
  "game_id": 1,
  "position_id": 2,
  "data": {
    "uci": "c7c5"
  }
}
```

```json
{
  "version": 1,
  "event": "game.move_announced",
  "sequence": 6,
  "game_id": 1,
  "position_id": 2,
  "data": {
    "uci": "e7e5",
    "fen": "rnbqkbnr/pppppppp/8/8/8/5P2/PPPPP1PP/RNBQKBNR b KQkq - 0 1"
  }
}
```

```json
{
  "version": 1,
  "event": "game.move",
  "sequence": 7,
  "game_id": 1,
  "position_id": 3,
  "data": {
    "uci": "e7e5",
    "san": "e5",
    "fen_before": "rnbqkbnr/pppppppp/8/8/8/5P2/PPPPP1PP/RNBQKBNR b KQkq - 0 1",
    "fen": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
    "opening": null,
    "eco": null
  }
}
```

### Display live analysis

Cache each update by `source` (`engine` or `tutor`). Match `data.fen` before
displaying a line. Tutor can already be evaluating the position after a pending
move. A live line describes a candidate at that FEN. The played move may be
absent from the lines.

```json
{
  "version": 1,
  "event": "analysis.updated",
  "sequence": 8,
  "game_id": 1,
  "position_id": 3,
  "data": {
    "source": "tutor",
    "fen": "rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
    "score_pov": "white",
    "lines": [
      {
        "depth": 18,
        "score_cp": -60,
        "mate": null,
        "pv_san": [
          "e4",
          "Nf6"
        ]
      }
    ]
  }
}
```

```json
{
  "version": 1,
  "event": "analysis.cleared",
  "sequence": 9,
  "game_id": 1,
  "position_id": 3,
  "data": {
    "source": "tutor"
  }
}
```

Read each `pv_san` from the analysed position. PicoChess can fall back to UCI
when SAN conversion fails. Scores use White's perspective. A positive `score_cp`
favours White and 100 centipawns equal one pawn. A negative `mate` means Black
can force mate. For example, `mate: -3` means Black mates in three moves.
When the server supplies a mate distance, `score_cp` is null. Clear the indicated
source on `analysis.cleared` and clear all sources when `source` is null.

### Restore a position and finish the game

Use the complete state on takeback, position setup and game end. A position
setup can replace several moves at once. Here the player takes back ...e5 and
then restores a longer line. The final snapshot includes the mating move.
A game can end while an engine move is pending, so always read the final FEN.
The result describes the ending, for example `mate`, `stalemate`, `win_white`,
`win_black`, `draw` or `abort`. It can be null while play continues.

```json
{
  "version": 1,
  "event": "game.takeback",
  "sequence": 10,
  "game_id": 1,
  "position_id": 4,
  "data": {
    "fen": "rnbqkbnr/pppppppp/8/8/8/5P2/PPPPP1PP/RNBQKBNR b KQkq - 0 1",
    "initial_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "moves": [
      "f2f3"
    ],
    "pending_move": null,
    "analysis": {},
    "result": null
  }
}
```

```json
{
  "version": 1,
  "event": "game.position_set",
  "sequence": 11,
  "game_id": 1,
  "position_id": 5,
  "data": {
    "fen": "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
    "initial_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "moves": [
      "f2f3",
      "e7e5",
      "g2g4"
    ],
    "pending_move": null,
    "analysis": {},
    "result": null
  }
}
```

```json
{
  "version": 1,
  "event": "game.ended",
  "sequence": 12,
  "game_id": 1,
  "position_id": 6,
  "data": {
    "fen": "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3",
    "initial_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "moves": [
      "f2f3",
      "e7e5",
      "g2g4",
      "d8h4"
    ],
    "pending_move": null,
    "analysis": {},
    "result": "mate"
  }
}
```

## Handle disconnects

Read events promptly and run long animations or commentary in a separate task.
The server closes a slow connection with code `1013` when its 32-message queue
fills. Reconnect, renew your subscriptions and use the snapshot to resume.
Code `1008` indicates an invalid subscription request. Check the JSON and topic
list before retrying.

## Give an AI assistant a starting point

Supply this guide and the relevant example files with your request. Adapt either
prompt to your project.

> Create a standalone Python chess commentator using the PicoChess Event API
> and python-chess. Use only the documented WebSocket protocol. Recognise
> knight forks from confirmed moves. Add Watcher feedback when available.
> Cancel stale comments on takebacks and game changes. Test Fool's Mate,
> a quiet move with no evaluation and reconnecting mid-game.

> Create a local animated chessboard using the board example and my own
> artwork. Preview pending moves and animate each confirmed move once.
> Restore snapshots immediately. Test a replaced engine move, castling,
> en passant, promotion and a takeback. Keep the application read-only.
> Include instructions for running it independently on a Raspberry Pi.

Version 1 targets local observers. The examples assume standard chess.
The snapshot lacks an explicit variant field. If your renderer only supports
standard chess, document that assumption and handle unsupported positions gracefully.
