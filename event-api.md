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

## Python commentator

Run with Python and Tornado installed.

```python
import asyncio
import json
from tornado.websocket import websocket_connect

async def observe():
    ws = await websocket_connect("ws://127.0.0.1:8080/api/v1/events")
    while raw := await ws.read_message():
        event = json.loads(raw)
        data = event["data"]
        if event["event"] == "game.move":
            print(data["san"], data["opening"] or "")
        elif event["event"] == "tutor.evaluation":
            print(data["uci"], "NAG", data["nag"], "centipawn loss", data["centipawn_loss"])

asyncio.run(observe())
```

## Browser board

Run in the console of a local PicoChess page. The board appears above the page.

```js
const board = document.createElement("pre")
document.body.prepend(board)
board.style.font = "36px monospace"
const socket = new WebSocket("ws://" + location.host + "/api/v1/events")
socket.onmessage = ({data}) => {
    const {event, data: state} = JSON.parse(data)
    if (!state.fen || event.startsWith("analysis.")) return
    const pieces = "KQRBNPkqrbnp"
    board.textContent = state.fen.split(" ")[0].replaceAll("/", "\n")
        .replace(/[1-8]/g, n => "·".repeat(Number(n)))
        .replace(/[a-z]/gi, p => String.fromCodePoint(0x2654 + pieces.indexOf(p)))
}
```
