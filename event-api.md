# Experimental PicoChess Event API

Start PicoChess with `--web-server 8080 --event-api`. Connect on the same machine at
`ws://127.0.0.1:8080/api/v1/events`. The endpoint uses the selected web port.
Each connection starts with `state.snapshot` followed by all events.
A null FEN means startup is still in progress.

The only accepted request replaces the connection's subscriptions and returns a fresh snapshot.

```json
{"action":"subscribe","topics":["game.*","tutor.evaluation"]}
```

Every JSON message contains `version`, `event`, `sequence`, `game_id`, `position_id` and `data`.
Sequence numbers increase across all topics, so filtered streams can have gaps.
The snapshot includes all changes through its sequence. Replace local state on
reconnect. IDs are local to the running server. A takeback gets a fresh position ID.

- `state.snapshot`, `game.started`, `game.position_set`, `game.takeback` and
  `game.ended` supply the complete position, initial FEN, UCI move history,
  pending move, cached analysis and result.
- `game.move_announced` and `game.move_cancelled` describe a pending engine move.
  Advance the board on `game.move`, which carries UCI, SAN, both FENs and opening information.
- `tutor.evaluation` supplies the available Watcher verdict for the played move.
  A zero centipawn loss is a valid measurement. Missing values are null.
- `analysis.updated` carries engine or Tutor lines in SAN with White's score
  in centipawns or mate. Match the analysis FEN to the position being evaluated.
  `analysis.cleared` clears the specified source or both when the source is null.

## Run the reference observers

Start PicoChess with `--web-server 8080 --event-api`. Run each example in its own
terminal from the repository root using the PicoChess virtual environment. For a
different web port, pass the full WebSocket URL as the last argument to either script.

### Text commentary

```sh
venv/bin/python examples/event_api/commentator.py
```

The [commentator](examples/event_api/commentator.py) uses python-chess to recognise
captures, castling, promotions, royal forks and mate from the positions before and
after a move. Try 1. f3 e5 2. g4 Qh4# to see mate recognition. When Watcher
supplies a verdict, the observer matches it by game, position and move.
The current API can omit unmarked moves from Tutor feedback. A live analysis
line may describe a different move from the one played.

### Animated board

```sh
venv/bin/python examples/event_api/board.py
```

Open [the board](http://127.0.0.1:8765/) on the same machine. The
[local server](examples/event_api/board.py) subscribes to game events over WebSocket
and forwards them to the [browser](examples/event_api/board.html) using EventSource.
A dashed outline marks the pending engine move. Confirm the move on the physical
board to see the piece move. Try a takeback or reload the page mid-game.
The board redraws from the supplied FEN, so the browser can recover the current
position without replaying past animations.

Both examples target standard chess and run as independent processes. They use
the public protocol and can be copied to a separate directory. The commentator
needs Tornado and python-chess. The board needs Tornado and the adjacent HTML file.
