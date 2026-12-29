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
levels are in `app/engine-catalog.json`. Use `--with-library` if users load historical engines, Retro or
DOS packs: it keeps those entries in the menu.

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

## Packs from files

Everything the home server offers can also be loaded without a server. On the start page open
"Load packs from files on this device" and choose one or more files. The app recognises:

| File | Contents |
| --- | --- |
| Pack ZIP | Any mixture of the folders below, with or without a top folder |
| `mm5.zip` in `roms/`, or chosen directly | MAME ROM set with its MAME name |
| ZIP with a `.lay` file, or in `artwork/` | MAME artwork, named like the driver |
| `.bin`, or in `books/` | Polyglot opening book |
| ZIP with `<language>/<name>/*.ogg` or `*.mp3` | Voice |
| `.py`, or in `historic/` | Historical engine from the catalogue |
| `.pgn` and `.mp3`/`.ogg` with the same name, or `pgn/games`, `pgn/audio`, `pgn/indexes` | Games for the PGN Replay engine |
| ZIP with the original program, or `dos/` | One of the six DOS programs |

Own versions do not need the checksums of a home server. Two limits are technical: a DOS program must
be the exact release its adapter was written for, because the adapter reads that program's memory. A
MAME machine must be part of the MAME build in the app.

### Your own engine packs

The app has three packs: Retro, Modern and Special. An engine is a folder with an `engine.json`. Folders
between the pack and the engine become its group in the menu. They are optional, use any names you like:

```
Modern.zip
  Modern/
    PlainFish/                    no group
      engine.json
      worker.js
      plainfish.wasm
    My favourites/                group "My favourites"
      OtherFish/
        engine.json
        worker.js
```

```json
{
  "name": "Plain Fish",
  "worker": "worker.js",
  "elo": "2400",
  "level": "Strong",
  "levels": { "Easy": { "Skill Level": "1" }, "Strong": { "Skill Level": "20" } }
}
```

Only `name` is required. The worker receives UCI commands with `postMessage` and answers one line per
message. A chess computer uses `"driver": "mm5"`, `"roms": ["mm5.zip"]` and optionally
`"artwork": "mm5.zip"` instead of `worker`. The driver must have an interface in `retro-runtime/`.

`python3 make-packs.py <folder>` in the server folder turns the library of a home server into such pack
files.

## Settings of one installation

`app/config.js` holds everything that differs between installations: the packs on the start page, the
address of the home server (`libraryUrl`) and a new address for the app (`movedTo`). The home server
address can also be entered on the start page. To let an app from another address use a home server, list
that address in `dist/allowed-origins.json` on the server, for example `["https://chess.example.org"]`.
Both sides need HTTPS certificates that the iPad trusts. App updates always come from the address the app
was installed from. `movedTo` shows a link to the new one.

## Not included

ROMs, MAME artwork, DOS programs, historical engines, opening books, additional
voices, PGN audio, neural networks and compiled engines. Users supply their own.

## Open points

- The download lists for a home-server library are empty here. A documented
  format, so that every user can build such a library, is still missing.
- Stable shared interfaces should replace the run-time adapters in
  `app/browser_boot.py` and `app/browser_platform.py` where that makes sense.
- Physical e-boards are limited. Safari has no Web Bluetooth or Web Serial.
