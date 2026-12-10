# Testing PicoChess in Docker

`Dockerfile` and `compose.yaml` run PicoChess with `board-type = noeboard` in a
Linux container, for manual testing in a browser and integration testing with
the MCP server in [`mcp-server/`](mcp-server/README.md). It is a test setup, not
an installation method: it has no e-board, clock, Bluetooth, audio or display.

Both supported Linux architectures have a service:

| Service | Platform | Web client |
|---|---|---|
| `aarch64` | `linux/arm64`, as on a Raspberry Pi | http://localhost:8080 |
| `x86_64` | `linux/amd64` | http://localhost:8081 |

On Apple Silicon (OrbStack or Docker Desktop) and on a Raspberry Pi, `aarch64`
runs natively and `x86_64` runs under emulation, which is slower. On an x86_64
Linux host it is the other way round. Emulating the other architecture on
Linux needs QEMU binfmt support, for example
`docker run --privileged --rm tonistiigi/binfmt --install all`.

Both services have been tested: `aarch64` natively on Apple Silicon and
`x86_64` natively on x86_64 Linux in an LXC container, with the unit tests,
lint, type checks and an MCP scenario that covers every tool and every engine
level of the small packs.

The ports listen only on the Docker host's loopback interface, because anyone
who can reach them can use the test login below to change settings. When
Docker runs on another machine, publish them on all interfaces with a
`compose.override.yaml` next to `compose.yaml`, which Compose reads
automatically (`!override` needs Compose 2.24.4 or later):

```yaml
services:
  aarch64:
    ports: !override ["8080:80"]
  x86_64:
    ports: !override ["8081:80"]
```

Then open the web client at `http://<host>:8080` or `:8081`, and use that
address as `PICOCHESS_URL` for the MCP server. Do this only on a trusted
network.

## Build and run

From the PicoChess folder:

```bash
docker compose up --build aarch64
```

```bash
docker compose up --build x86_64
```

`docker compose up --build` without a service name starts both. Stop with
Ctrl+C or `docker compose down`.

The first build downloads about 750 MB per architecture from the upstream
release: the small engine pack (`install-engines.sh small`, Stockfish and LC0),
the 590 MB LC0 weights, script engines, books and opening data. Each image
takes about 2 GB on disk. Rebuild only when `requirements.txt`,
`test-requirements.txt` or the installers change; the image does not contain
the PicoChess code.

The image is based on Debian 13 (Trixie), like current Raspberry Pi OS. To
check compatibility with Raspberry Pi OS Bookworm, build with
`docker compose build --build-arg DEBIAN=bookworm aarch64`. On Bookworm,
StockfishNN 19 from the aarch64 small pack and Lc0 from the x86_64 small pack
do not start: they need glibc 2.38.

## Unit tests

The image also has the test requirements and Node.js, so the whole unit suite
runs, including the browser JavaScript tests. A command after the service name
runs in the container's copy of the checkout instead of PicoChess:

```bash
docker compose run --rm aarch64 python -m unittest
```

## What the container does

- The checkout is mounted read-only at `/src`. At every start the entrypoint
  (`docker/entrypoint.sh`) copies it into `/opt/picochess`, so a code change
  needs only a restart: `docker compose restart aarch64`. Nothing is written
  into the checkout. Generated folders (`dist/`, `release-assets/`, folders
  under `build/`) and archives in the top folder are not copied.
- Engines, books and the Python packages come from the image.
- `picochess.ini`, saved games and logs live in a named volume per service and
  per checkout (`state-aarch64`, `state-x86_64`). On first start
  `picochess.ini` is created from `picochess.ini.example-web-aarch64` or
  `-x86_64`, which already use `board-type = noeboard` and port 80 inside the
  container. Menu changes are saved there and survive restarts.
- `SDL_AUDIODRIVER=dummy` keeps audio from blocking startup.

Useful commands:

```bash
docker compose exec aarch64 tail -f logs/picochess.log
```

```bash
docker compose exec aarch64 cat games/last_game.pgn
```

The image has no text editor. To edit `picochess.ini`, copy it out and back,
then restart:

```bash
docker compose cp aarch64:/state/picochess.ini /tmp/picochess.ini
```

```bash
docker compose cp /tmp/picochess.ini aarch64:/state/picochess.ini && docker compose restart aarch64
```

The log shows warnings from PicoTalker about failed audio playback on every
clip; they are expected with audio off. To start again from the example ini
and empty game slots, remove the volumes:

```bash
docker compose down -v
```

## Login for settings changes

The host browser and the MCP server reach PicoChess through Docker's port
forwarding, so PicoChess treats them as remote clients. As on a Pi reached over
the network, changing engine, time control, mode or PicoTutor settings asks for
a system login. The image has a test user for this: user `pi`, password
`picochess`. Use it only in this local test container.

## MCP server

Set up `mcp-server/.venv` as described in its README, then register the
server with the container's address and the test login, for example for
`aarch64`:

```bash
claude mcp add picochess -e PICOCHESS_URL=http://localhost:8080 -e PICOCHESS_USER=pi -e PICOCHESS_PASSWORD=picochess -- "$PWD/mcp-server/.venv/bin/python" "$PWD/mcp-server/picochess_mcp.py"
```

For `x86_64` use `http://localhost:8081`. All tools work over HTTP, with one
exception: `list_saved_games` and `load_game` read the `games` folder next to
the MCP server, not the container's volume. `list_saved_games` therefore does
not show the container's slots. `load_game` may refuse a slot as empty when
the host has a `games` folder without that slot. Without a `games` folder it
returns before PicoChess has finished loading, which takes a few seconds;
call `get_game` again to see the loaded game.

## Chess variants

The small engine packs do not contain Fairy-Stockfish, which Atomic, 3check and
the other variants need. To test variants, add Fairy-Stockfish as described in
the README's "Playing chess variants" section, inside the container:

```bash
docker compose exec aarch64 sh
```

Changes inside the container are lost with `docker compose down`. To keep
them, build an image with the large pack instead: change
`install-engines.sh small` to `large` in `Dockerfile` locally.

## What can be tested

- The unit suite, including the browser JavaScript tests, on both
  architectures. Lint and type checks (`pylama`, `mypy`) also run in the image.
- The web client in a browser: moves, menus, clock display, ANALYSES, Tutor,
  Book and PGN tabs, Set Pos, game slots and settings.
- Everything the MCP server reaches over HTTP and WebSocket without an e-board:
  play with fixed time, game clock or depth, Move now, playing Black, takeback,
  analysis mode and return to the game, PicoTutor Watcher, Coach and Explorer,
  hints, evaluation, top moves, save and load slots, Set Pos, checkmate,
  resignation and Set Result.
- Every engine of the small packs and each of its levels: Stockfish,
  StockfishNN, all LC0 levels on the CPU and the PGN Replay engine as packed.
- Remote-client behaviour, including the login for settings changes.
- Restarts with the same `picochess.ini`, and engine compatibility with
  Bookworm.

## What cannot be tested

- DGT and other e-boards, the DGT clock and DGTPi, Bluetooth. `scan_board` and
  `request_alternative_move` are refused, as without an e-board.
- Physical gestures: the Coach king lift, lift-and-return artwork switching
  and other board-only flows.
- MAME engines and their artwork windows: the small pack has none, and there is
  no display or X11/Wayland window control.
- Audio. PicoTalker runs with SDL's dummy driver; web speech in the browser
  still works.
- Chess variants, unless Fairy-Stockfish is added (see above).
- The Games tab database: the Scid games helper on port 7778 is not started.
- Requests from `localhost`: the host is a remote client. Local-only behaviour
  can be reached from inside the container, for example with
  `docker compose exec aarch64 curl http://localhost/...`.
- The installers apart from the engine and book downloads, systemd services,
  kiosk mode, email, Wi-Fi onboarding and system updates.
- Speed and timing of real hardware. Engines under emulation think much more
  slowly. Use `aarch64` on Apple Silicon or a Pi host for timing-sensitive
  checks, and test clock behaviour on real hardware.
