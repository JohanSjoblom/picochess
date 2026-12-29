# PicoChess for iPad (experimental PWA)

Dirk Mollmann's iPad port of PicoChess. It is a web app that is added to the
Home Screen from Safari. There is no App Store app and nothing to sign.

## How it works

The original PicoChess Python code runs on the iPad itself, in Pyodide
(Python compiled to WebAssembly). The existing PicoChess web client is the user
interface. Engines are WebAssembly workers. Once the app has loaded, a game
needs no server.

A small home server on a Mac in the same network delivers the app over HTTPS
and, if you want, your own library: engine packs, MAME ROMs and artwork,
opening books, voices and PGN audio. The iPad stores what you download.
Nothing from such a library is in this repository.

## The core stays Johan's

`backend/build_pwa.py` takes the core, the templates, the web client, the
standard voice and Stockfish Lite from this repository when it builds the app.
All 98 packed core files are byte-identical to `master`. The Narrator changes to
`mainloop.py`, `picotalker.py`, `picotutor.py`, `settings.html` and `app.js` are
kept in `packaging/narrator/core.patch`. The patch must apply without fuzz, or
the build stops.

| Directory | Purpose |
| --- | --- |
| `app/` | Browser adapters: Python start-up, engine transport, audio, storage, boards, service worker |
| `packaging/narrator/` | Narrator modules and the patch for the core |
| `retro-runtime/` | MAME bridge, Lua plugins, patches and build notes for the WebAssembly build |
| `backend/` | Build script and list of packed core files |
| `server/` | Home server for a Mac |
| `tests/` | Access rules of the home server |

## Build

Needs Python 3.11 or newer, `patch` and `ffmpeg` (Safari needs MP3 copies of the
Ogg voice).

```sh
python3 ios/backend/build_pwa.py --inputs ios/inputs
```

### Build inputs

These files are not in the repository. Put them into `ios/inputs`:

- `pyodide/`: the core files of the official Pyodide release for Python 3.13 with
  the `ssl`, `lzma` and `openssl` packages.
- `python-chess.zip`: the `chess` package of python-chess 1.11.2.
- `dependencies.zip`: the pure-Python packages from `requirements.txt` that
  PicoChess imports, such as Tornado, Flask, Requests and pyserial.

This gives an app with Stockfish 18 Lite as opponent and Tutor. More engines are
optional: put self-built WebAssembly engines into a folder and pass it with
`--engines`. They appear in the menu only when their files are there. Paths and
levels are in `app/engine-catalog.json`.

## Home server

`server/server.py` serves `ios/dist` on port 8453. It needs a TLS certificate for
the host name in `dist/zertifikate/server.crt` and `server.key`. The iPad must
trust it. The server listens on the local computer only, until
`dist/private-lan-mode.json` contains `{"enabled":true,"interface":"en0"}`. Then
it also serves devices in the same private network. Set `PICO_IOS_HOST` when the
name in the certificate differs from the computer name. macOS only at present.

The start page groups engines into three packs: Retro, Modern and Special. The field
`category` in the catalogue selects the pack (`retro`, `modern`, anything else is
Special). `manufacturer` is a free text for the subgroup in the menu.

To unlock a private library on a device, run `python3 ios/server/pair-private-library.py`
and enter the code in the app.

## Not included

ROMs, MAME artwork, DOS programs, historical engines, opening books, additional
voices, PGN audio, neural networks and compiled engines. Users supply their own.

## Open points

- The download lists for a home-server library are empty here. A documented
  format, so that every user can build such a library, is still missing.
- Local files: one DOS ZIP, retro ROM ZIPs and MAME artwork ZIPs can be chosen on the
  start page, but only with the checksums in the catalogue. Importing the other pack
  types and own versions from files is planned.
- Stable shared interfaces should replace the run-time adapters in
  `app/browser_boot.py` and `app/browser_platform.py` where that makes sense.
- Physical e-boards are limited. Safari has no Web Bluetooth or Web Serial.
