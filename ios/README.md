# PicoChess for iPad (experimental PWA)

Dirk Mollmann's iPad port of PicoChess. It is a web app that is added to the
Home Screen from Safari. There is no App Store app and nothing to sign.

## How it works

The original PicoChess Python code runs on the iPad itself, in Pyodide
(Python compiled to WebAssembly). The existing PicoChess web client is the user
interface. Engines run in browser Web Workers: JavaScript or WebAssembly engines have a
text UCI interface; supported Python engines have a Pyodide adapter. Once the
app and selected engine have loaded, a local game needs no server.

A small home server on a Mac in the same network delivers the app over HTTPS
and, if you want, your own library: engine packs, MAME ROMs and artwork,
opening books, voices and PGN audio. The iPad stores what you download.
Nothing from such a library is in this repository.

## Engine packages

The application knows no particular engine. It handles an engine through UCI and
these optional fields of `app/engine-catalog.json`:

| Field | Meaning |
| --- | --- |
| `view` | Page of a package that draws the artwork of this engine (`package-view.js`) |
| `engineFrame` | Page of a package that provides the engine itself (`package-engine.js`) |
| `engineInView` | Engine and artwork are the same program inside the view |
| `machineAddon` | Script that the MAME bridge loads for one machine |
| `userFile` | Original program file that the user imports for this engine |

New engine specific code belongs into `app/packages/<name>/`, never into the
application files.

## The core stays Johan's

`backend/build_pwa.py` takes the core, the templates, the web client, the
standard voice and Stockfish Lite from this repository when it builds the app.
The packed core files are byte-identical to this repository, except for interim
fixes in `mainloop.py`, `uci/engine.py`, `configuration.py` and `app.js`. They are
listed in `backend/core_fixes.py`, change the packed copy only and can go once the
shared core has its own solution. The Narrator changes to
`mainloop.py`, `picotalker.py`, `picotutor.py`, `settings.html` and `app.js` are
kept in `packaging/narrator/core.patch`. The patch must apply without fuzz, or
the build stops.

The optional knight-and-gear shortcut in the bottom toolbar opens the currently
loaded engine's own level picker. It uses the engine file identity from the
original core, does not select or restart an engine when opened, and falls back
to current Engine Info when there are no levels. The portable
`backend/engine_level_shortcut.py` applies a strictly anchored extension to
`clock.html`; the normal Engine menu and upstream core remain independent.

| Directory | Purpose |
| --- | --- |
| `app/` | Browser adapters: Python start-up, engine transport, audio, storage, boards, service worker |
| `app/packages/` | One folder per special engine or machine: artwork view, adapter, add-on |
| `packaging/narrator/` | Narrator modules and the patch for the core |
| `retro-runtime/` | MAME bridge, Lua plugins, patches and build notes for the WebAssembly build |
| `backend/` | Build script and list of packed core files |
| `server/` | Home server for a Mac |
| `tests/` | Access rules of the home server |

## Build

Needs Python 3.11 or newer, `patch` and `ffmpeg` (Safari needs MP3 copies of the
Ogg voice).

```sh
python3 ios/backend/build_pwa.py --inputs ios/inputs --input-manifest input-manifest.json
```

### Build inputs

These files are not in the repository. Put them into `ios/inputs`:

- `pyodide/`: the core files of the official Pyodide release for Python 3.13 with
  the `ssl`, `lzma` and `openssl` packages.
- `python-chess.zip`: the `chess` package of python-chess 1.11.2.
- `dependencies.zip`: the pure-Python packages from `requirements.txt` that
  PicoChess imports, such as Tornado, Flask, Requests and pyserial.
- `dos-runtime/fflate.js` and `dos-runtime/FFLATE-LICENSE`: the MIT-licensed ZIP
  library fflate. The DOS emulator files are optional.

`input-manifest.json` pins these files by size and SHA-256, so that a changed or
missing input stops the build. `backend/pwa_inputs.py` shows the expected fields.

This gives an app with Stockfish 18 Lite as opponent and Tutor. More engines are
optional: put browser-ready engine families into a folder and pass it with `--engines`.
They appear in the menu only when their registered worker files are there. Paths
and levels are in `app/engine-catalog.json`. Use `--with-library` if users load
registered historical engines, Retro or DOS packs: it keeps those entries in
the menu. This flag does not download, compile or create a library.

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

## Publishing without a server

The built folder `dist/www` is a static web site. It runs in any folder of an HTTPS address, for example
`https://name.github.io/picochess/`, and needs no special HTTP headers. GitHub Pages can therefore deliver
the app and its updates. The app itself is about 50 MB. Users load their packs from files, or enter the address
of their own home server on the start page. ROMs, artwork and other private files do not belong on the web site.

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

### Browser engine formats and UCI transport

An iPad PWA does **not** execute a Raspberry Pi/Linux executable, Android OEX
APK, macOS binary or Windows EXE. The engine is loaded by a browser Web Worker.
The chess algorithm stays in the engine; PicoChess communicates over UCI.

| Engine source | Browser executable format |
| --- | --- |
| C/C++ (including Stockfish) | WebAssembly (`.wasm`) plus JavaScript loader/worker (`.js`), matching helper files, split WASM parts and any required redistributable net/model files. |
| JavaScript | A self-contained UCI `.js` worker or a worker and its local dependencies; WASM is not mandatory. |
| Go | WebAssembly built for `GOOS=js GOARCH=wasm`, matching Go `wasm_exec.js` and browser UCI worker. |
| Python | Pyodide runs portable `.py` source through a compatible worker and adapter. Native extensions, OS subprocesses and desktop threads/stdin are not automatically supported. |
| MAME/DOS | Dedicated existing emulation worker/adapter; not a native executable loaded directly. |

For normal JS/WASM engines the host uses a **classic Web Worker**
(`new Worker('./'+entry.worker)`). `onmessage` / `event.data` receives a complete
UCI command as a string, and the worker answers via `postMessage` with UCI text
(one line per message; the host also splits newline-separated lines). Implement
`uci` and real `id` / `option` lines followed by `uciok`, `isready` → `readyok`,
`setoption`, `ucinewgame`, `position startpos ...` and `position fen ...`,
`go`/search limits → legal `bestmove`, interruptible `stop`/analysis/ponder and
`searchmoves` where supported. No stale `bestmove` may escape after replacing a
position or search. The host can terminate the worker when the engine is closed.
A JSON object such as `{bestmove: 'e7e5'}` is not the text UCI contract.

For existing registered Python engines, `app/historic-worker.js` and
`app/historic/adapter.py` use `kind: "python"`, `pythonSource`, a known `adapter`
(e.g. `paper`), optionally `packages`, input `{channel, line, key, files}` and
output `{type: 'line', channel, line}`. The historical adapter supports specific
source interfaces, not arbitrary desktop Python scripts. A raw `.py` import must
match a registered catalog entry. To put an arbitrary Python engine in an own
`engine.json` pack, supply its own browser/Pyodide worker exposing the normal
string UCI interface. Alternatively register a compatible Python adapter in the
integration source.

### Building browser engines

Start with the exact publicly available source revision and its licence. C/C++
engines normally use Emscripten and an engine-specific browser build. Reuse an
upstream WASM target where possible. `emcc` cannot automatically turn a blocking
desktop UCI console into a browser worker: adapt stdin/stdout to messages, keep
searches interruptible and replace OS-only file access with local browser assets
or the virtual filesystem. Go engines can use the Go WASM compiler with its
matching browser runtime and a similar adapter. Keep the actual chess algorithm;
the adapter must not supply substitute moves.

Start with **single-threaded** WASM for Safari/static-host compatibility.
Threaded WASM additionally requires SharedArrayBuffer and cross-origin isolation
(COOP/COEP). The app's service worker supplies isolation headers for controlled
routes; verify `crossOriginIsolated` and actual Safari behaviour before using
threads. Include all relative dependencies, normal JavaScript/WASM MIME types,
and verify the actual worker. The PWA build script packages the supplied files;
it is not a native-engine compiler.

A tested public starting point is [Stockfish.js](https://github.com/nmrugg/stockfish.js).
Its [v19.0.2 source](https://github.com/nmrugg/stockfish.js/tree/v19.0.2) already
implements the browser UCI worker. Rebuilding that pinned release uses its
specified Emscripten 6.0.9 and `npm run build-single-lite` (see `build.js --help`
for other variants). For an unchanged engine, the published npm package already
contains the corresponding loader and WASM. To build the public engine rather
than using its release binaries, after installing and activating the specified
Emscripten SDK:

```sh
git clone --branch v19.0.2 --depth 1 https://github.com/nmrugg/stockfish.js.git
cd stockfish.js
npm run build-single-lite
```

The upstream build writes browser files in `src/`. Use the matching loader and
WASM from that one build. For another open-source engine, use its own build
instructions and adapt its UCI console as described above; one common compiler
command cannot build every source tree.

### Your own engine packs (minimal working example)

The app has three groups: Retro, Modern and Special. An engine is a folder with
`engine.json`; folders between the named pack and engine become its menu
subgroup (or use `group` in the manifest). Own engines get a generated unique ID.
They are new selectable entries, not automatic replacements for existing A–H
shortcuts.

This example uses only the public Stockfish.js 19.0.2 release. On a development
computer with Node/npm, `tar` and `zip`:

```sh
mkdir pwa-engine-example
cd pwa-engine-example
npm pack stockfish@19.0.2
tar -xzf stockfish-19.0.2.tgz package/bin/stockfish-19-lite-single.js \
  package/bin/stockfish-19-lite-single.wasm package/Copying.txt
mkdir -p Pack/Modern/Examples/Stockfish19Lite
cp package/bin/stockfish-19-lite-single.js Pack/Modern/Examples/Stockfish19Lite/
cp package/bin/stockfish-19-lite-single.wasm Pack/Modern/Examples/Stockfish19Lite/
cp package/Copying.txt Pack/Modern/Examples/Stockfish19Lite/
```

Create `Pack/Modern/Examples/Stockfish19Lite/engine.json`:

```json
{
  "name": "Stockfish 19 Lite Example",
  "worker": "stockfish-19-lite-single.js",
  "elo": "0",
  "level": "Easy",
  "levels": {
    "Easy": {"Skill Level": "5", "Hash": "16"},
    "Full": {"Skill Level": "20", "Hash": "32"}
  }
}
```

`name` is mandatory; `worker` defaults to `worker.js` if omitted. `levels` maps
friendly labels to actual UCI options declared by the engine; use exact option
names and supported values. `level` selects the starting preset, and `elo` is
optional display metadata, not a measured rating. The importer defaults
`Analysis` to `false` for own profiles. Keep the loader's original filename if it
derives the WASM filename from its own name.

Stockfish.js is GPLv3. If distributing a pack provide its licence and complete
corresponding source and your modifications as required by the licence. The
following local test includes a source notice (the exact public release is linked
above); do not use private or commercial engine binaries for the example.

```sh
printf '%s\n' 'Stockfish.js 19.0.2 (GPL-3.0). Corresponding source:' \
  'https://github.com/nmrugg/stockfish.js/tree/v19.0.2' \
  > Pack/Modern/Examples/Stockfish19Lite/SOURCE.txt
(cd Pack && zip -r ../Modern-example.zip Modern)
```

On the PWA start page choose **Load packs from files on this device**, import
`Modern-example.zip` and select Modern → Examples → Stockfish 19 Lite Example.
The importer stores the files and generated catalog entry in local IndexedDB;
the controlled service worker serves the engine worker and WASM from there. No
Home Server or catalog edit is needed for this route. The real neutral importer,
IndexedDB and service worker were verified in Chromium with the example: one
new engine, two presets, `uciok`, `readyok`, and a legal genuine engine reply.
This is not a certification of every engine or physical iPad.

For a smoke test send `uci`, then `isready`, set a declared option, send
`position startpos moves e2e4` and `go depth 4`; expect a legal Black reply.
Also test new game, replaced positions, `go infinite`/`stop`, level switching,
worker close and cold offline reload after import. Test Safari/iPad in addition
to desktop browsers. A retro custom folder can specify a supported MAME
`driver`, `roms`, and optional `artwork` instead of `worker`; the user supplies
lawful ROMs.

### Standard catalog and Home Server packs

For an engine under an **existing registered ID** rather than an own entry,
use `app/engine-catalog.json`. A normal entry has `id`, `file` (stable PicoChess
identity), `name`, `large`, `medium`, `small`, `elo`, `kind: "wasm"`,
`worker: "engine/example/worker.js"`, `category: "modern"`, optional `manufacturer`
(menu subgroup), `level`, and `profiles` (the same mapping as own `levels`).
The `--engines` directory is copied inside the built `dist/www/engine/`; its
relative worker and sibling file paths must match the catalog. `build_pwa.py`
filters unavailable entries in an app-only build and generates the static file
list and SHA-256 integrity map. Own `engine.json` uses `levels`, not `profiles`. For example, after putting the
registered workers and their assets under `engine-builds/`:

```sh
python3 ios/backend/build_pwa.py --inputs ios/inputs \
  --engines engine-builds --output ios/dist-custom
```

For a configured optional server library, the implementation serves files
from `dist/Private-Preview/` outside `dist/www`, under
`/private-preview/<relative-path>`. The server's
`dist/private-preview-manifest.json` is an object keyed by relative filenames
(e.g. `engine/example/worker.js`), each with `size` (bytes) and `sha256` (64 hex
characters). The app `private-preview-index.json` uses the same relative keys
plus `mime`, and the service worker's `PRIVATE_PREVIEW` integrity map uses
`/private-preview/`-prefixed keys. Generate these maps from the same actual files.
Keep owner's library configuration in a separate local build, not in the neutral
source upload. The neutral build intentionally starts with empty library maps;
`--with-library` retains entries but does not populate them. Generate final
static integrity hashes after adding local maps; do not hand-edit a built,
hash-pinned page afterward. The own-pack ZIP route above works without any of
this optional Home Server configuration.

From the repository root, `python3 ios/server/make-packs.py <target-folder> Modern Special`
exports selected registered files from an already configured Home Server library
as pack ZIPs, preserving relative worker dependencies. Omit the pack names to
export Retro, Modern, Special, Books and Voices. This tool bundles existing
files; it does not compile native engines. Keep each non-ZIP64 ZIP below 4 GB
and individual files at most 512 MB; split large packs. Do not redistribute
commercial executables, ROMs, proprietary models/voices or user data without
appropriate rights and fulfil applicable corresponding-source requirements.

**Johan can build/generate the browser engines from their public source and use
these same formats. Dirk will provide a separately prepared standard engine pack
so Johan need not rebuild the ordinary engines just to try the PWA.** The GitHub
source upload deliberately does not include that pack or a private collection.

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

- The neutral download lists for a home-server library are intentionally empty.
  The own-engine ZIP format is documented above; automating local server-library
  manifest generation for arbitrary engines remains an open improvement.
- Stable shared interfaces should replace the run-time adapters in
  `app/browser_boot.py` and `app/browser_platform.py` where that makes sense.
- Physical e-boards are limited. Safari has no Web Bluetooth or Web Serial.

### Optional engine artwork and opening books

Registered engine artwork and historical information may be switched without changing the authoritative game state. A physical single-piece lift and return uses PicoChess’s existing board-event arbitration; it is enabled for a registered compatible view unless the engine advertises an Overlay option set to false. No additional UCI option is invented. History cards and their images belong to an optional owner-supplied library, not the public source distribution. A history viewer at `heritage-artwork/index.html` can expose the existing `PicoHeritageGallery` interface; the host handles missing viewers without interrupting play. If the selected profile explicitly enables the engine’s advertised boolean `OwnBook` option, the host does not substitute its external book moves. PGN book training remains an exception.
