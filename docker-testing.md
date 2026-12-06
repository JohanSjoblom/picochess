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

The `x86_64` service has also been tested natively on x86_64 Linux in an LXC
container. When Docker runs on another machine, open the web client at
`http://<host>:8080` or `:8081` instead of `localhost`, and use that address
as `PICOCHESS_URL` for the MCP server.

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
takes about 2 GB on disk. Rebuild only when `requirements.txt` or the
installers change; the image does not contain the PicoChess code.

## What the container does

- The checkout is mounted read-only at `/src`. At every start the entrypoint
  (`docker/entrypoint.sh`) copies it into `/opt/picochess`, so a code change
  needs only a restart: `docker compose restart aarch64`. Nothing is written
  into the checkout.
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

For `x86_64` use `http://localhost:8081`. All tools work over HTTP except
`list_saved_games`, which reads the `games` folder of the checkout on the host
rather than the container's volume. For the same reason `load_game` may refuse
a slot as empty when the host has a `games` folder without that slot.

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

## Limits

- No DGT or other e-board, no DGT clock or DGTPi, no Bluetooth. Moves are made
  in the web client or through the MCP server.
- No physical gestures: the Coach king lift, lift-and-return artwork switching
  and other board-only flows cannot be tested.
- No MAME artwork window and no display; the small pack has no MAME engines.
- Audio is off. PicoTalker runs with SDL's dummy driver; web speech in the
  browser still works.
- The Games tab has no database results: the Scid games helper on port 7778 is
  not started.
- Engines under emulation think much more slowly, and timing is not
  representative of real hardware. Use
  `aarch64` on Apple Silicon or a Pi host for timing-sensitive checks, and test
  clock behaviour on real hardware.
