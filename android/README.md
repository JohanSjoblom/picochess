# PicoChess for Android (experimental port)

Dirk Mollmann's Android developer snapshot, originally version 0.1.132
(versionCode 133), imported for development on branch `666-android`. The
current source version is 0.1.219 (versionCode 223). The repository contains
the source only, not a released APK.
The prepared Android runtime is based on the PicoChess 4.4.2 master
commit `c97c6c195d02dcfc4f1124078c7de9155002a113`. Registered temporary core
corrections are applied while the app is built, see
[backend/UPSTREAM-FIXES.md](backend/UPSTREAM-FIXES.md). The original 0.1.132
import was based on `22952c90f9c893bbf44c055992be5ee399e2a23b`.

## Architecture

The Android app embeds CPython 3.11 using Chaquopy. A private Android service
runs the original PicoChess backend and Tornado server on an authenticated
loopback connection. A WebView presents the existing PicoChess web client.
The phone or tablet runs the game and engines itself, including when a
physical board is connected.

| Directory | Purpose |
| --- | --- |
| `app/src/main/java`, `aidl` and `res` | Android app, services, WebView, board transports, native engines and artwork |
| `app/src/main/python` | Adapters for the PicoChess runtime, engine transport, board events, clock, audio, games and app lifecycle |
| `backend/` | Stage a pinned upstream Git commit and official resources, plus native engine preparation |
| `packaging/`, `advanced-profiles/` | Android-specific patches, engine options, Narrator and APK verification |
| `retro-bridge/` | MAME profile catalog and Lua bridge staging |
| `Tests/` | Python fixtures, Java probes, browser and device tests |
| `handoff/` | Original developer guide, upstream diff, source references and optional OEX experiments |

The packaged core was checked against the pinned Git commit. Of the 695
packaged files tracked in PicoChess, 685 are byte-identical and ten have
Android adaptations or registered corrections. The ten are `configuration.py`,
`dgt/display.py`, `mainloop.py`, `picotalker.py`, `picotutor.py`, `server.py`,
`uci/engine.py`, `web/picoweb/static/js/app.js`,
`web/picoweb/templates/clock.html` and `web/picoweb/templates/settings.html`.
The payload also includes resources and eight additional Narrator modules.
See [Dirk's original upstream diff](handoff/UPSTREAM-CHANGES.diff) for the
0.1.132 changes and the [0.1.134 update guide](handoff/START%20HERE%20-%20update%20from%200.1.132.md)
for the subsequent WebView select popup fix. `backend/stage_core.py`
is the canonical way to generate the Android runtime from the shared
repository.

## Supported scope of the snapshot

- ARM64 Android, minimum API 24, target API 35.
- Stockfish 19 (with Stockfish 18 fallback for builds lacking the verified binary) and Stockfish 16 Classical, with Android OEX engine discovery.
- Embedded MAME4droid Current 1.41.2 and the PicoChess Lua/UCI bridge.
- Chessnut Go BLE, native Chessnut Evo AIDL, DGT Bluetooth Classic,
  Millennium ChessLink BLE, Certabo USB and software board mode.
- Local PGN, opening books, Games/Scid, Tutor and WebAudio.
- App background/foreground handling, including pausing clocks and searches.

These are implemented paths in the source. Dirk reports device testing on
Chessnut Evo and BOOX tablets, as detailed in his
[technical notes](Android%20%E2%80%93%20%C3%84nderungen%20und%20Wartung.md).
Millennium and Certabo have protocol tests and still require physical-board
validation. SSH engines, desktop system integration and external browser
access are outside this early Android profile.

## Build the imported snapshot

The developer ZIP supplies the prepared ARM64 libraries, the staged core and
MAME support, local Python wheels and private Narrator voice clips. These are
available locally in the imported directory. Large build inputs and private
media are excluded by `android/.gitignore`; a new checkout needs the
matching prepared inputs or a separately reproduced build. The optional OEX
experiments are independent packages kept locally under `handoff/`.

Install JDK 17 or newer, Android SDK platform 35 and build-tools 35.0.0,
Gradle 8.13, and Python 3.11. Configure `ANDROID_HOME` and `JAVA_HOME`, and
make `python3.11` available on PATH.

From the repository root:

```sh
cd android
gradle --no-daemon :app:assembleDebug --console=plain
python3.11 packaging/verify_original_apk.py app/build/outputs/apk/debug/app-debug.apk
```

The debug APK is written to `app/build/outputs/apk/debug/`. Use a separate
signing key for independent testing. The original Mac `.command` scripts
contain Dirk's machine-specific paths. See the [developer handoff](handoff/START%20HERE%20-%20AI%20developer%20guide.md)
for resource preparation, signing and the candidate update process.

The host regression suite can be run with the Python test dependencies and
Java installed:

```sh
python3.11 Tests/android_regression.py --host
```

Use `--apk` with a built APK to include the APK verification. Physical board,
clock, MAME and lifecycle checks are described in the
[test suite guide](Tests/Android-Pr%C3%BCfsuite.md).

### MAME4droid (needed for the Retro engines)

MAME is part of the built app, but not of this repository. The app also builds
without it. Only the Retro chess computers need it: without the MAME libraries
they cannot start. `packaging/verify_original_apk.py` then reports the missing
files, because it checks a complete app.

1. Download the APK of MAME4droid-Current 1.41.2 from its
   [release page](https://github.com/seleuco/MAME4droid-Current/releases/tag/v1.41.2).
2. Create the folder `Aktuelle MAME-Installation` inside `android/` and put the
   APK there. The file name does not matter.
3. Run this in `android/`, then build as described above:

```sh
python3 packaging/stage_mame_native.py
```

The script accepts only the APK whose SHA-256 is pinned in
`packaging/mame-native-pin.json`. It copies the two ARM64 libraries to
`app/src/main/jniLibs/arm64-v8a/` and the support files to
`app/src/main/assets/retro/mame-support.zip`. It takes no ROMs and no artwork.

**Android packaging and installation rationale.** The primary reason for
bundling the MAME libraries and Lua plugins in the Android APK is that the
separately installed MAME4droid app pauses in the background. The original
external-app approach could therefore not reliably preserve calculation and
seamless artwork switching. Android also restricts access to another app's
private data folders. This is a distribution and lifecycle decision, not a
merger of the software architectures: MAME remains an independent emulator
component behind the Retro/UCI adapter, separate from the generic PicoChess
core. End users do not need to install MAME4droid separately; their own ROMs
and optional artworks remain external and are selected in the Retro menu.
Another MAME version has to be tested with the bridge first; then change the
version and checksum in the pin file.

MAME4droid-Current is licensed under GPL-2.0-or-later. Its source code is in the
[MAME4droid-Current repository](https://github.com/seleuco/MAME4droid-Current/tree/v1.41.2).
Anyone who passes on a built APK also has to provide the license text and the
corresponding source.

**Lua scripts:** the scripts in `app/src/main/assets/retro/picochessbridge/` come
from [RandyR99/chessengine](https://github.com/RandyR99/chessengine), merged with
our Android changes. Updated in 0.1.203: `init.lua`, `artwork_board.lua`,
`interfaces/emirage.lua`, `interfaces/feagv4.lua` and `interfaces/robotadv.lua`.

## Initial integration review

This is a strong candidate for the initial native Android platform port.
The architecture shares the same Python backend and browser client as Linux,
Windows and macOS. The Android layer is already substantial, including
native hardware and engine support, and has an explicit upstream update
process. The initial import preserves the upstream application files and
Dirk's implementation in this platform directory.

Before an official Android release:

1. Reproduce the baseline APK with a documented, portable toolchain and
   reproducible instructions for all native build inputs. The developer ZIP
   currently provides several prebuilt third-party binaries.
2. Review and gradually replace fragile runtime monkey-patching and textual
   staging patches with stable shared interfaces where appropriate. Preserve
   the common asyncio loop, engine search ownership, board event timing and
   Tutor/analysis policy. Candidate updates currently validate text anchors,
   which is a reasonable starting approach but requires maintenance as the
   shared core evolves.
3. Run the existing Android fixtures, the upstream unit suite, APK checks and
   device tests, especially board reconnection, real clock/search pause and
   resume, MAME lifecycle, audio ordering and stale search results.
4. Review the licensing and corresponding-source availability for the
   bundled native libraries, Lua bridge, third-party resources and optional
   Narrator assets with Dirk. The supplied package is a private developer
   handoff. Preserve attribution and agree on publication before distribution.

### Local verification on the branch

- All 1,052 archive entries were extracted with their paths checked and
  verified by ZIP CRC during reading. The prepared runtime was independently
  compared against the exact upstream Git snapshot.
- The 48 supplied Python fixtures were exercised against the staged Python
  core. Running modules individually, 46 passed, one native Stockfish
  fixture was skipped because its Mac-specific executable was absent, and
  the startup audio assertion passed but Python hung in asyncio runner
  teardown. The combined regression invocation timed out after 75 seconds.
  A standalone `asyncio.run(asyncio.to_thread(...))` also timed out in this
  host test environment, without importing PicoChess or the Android code.
- Java probes and an APK build require the Android SDK, Gradle and a JDK, which
  are absent in this test environment. No Android device was used for this review.

The source was imported from `PicoChess Android - Randy Developer Package.zip`
(SHA-256 `7a76ac531cd937541479064f6a10ec9ed5f5baffca2a915fbc82a3dc5b526ff6`).
The complete original ZIP remains the baseline for reproducing the import.

### 0.1.219 update

- The shared core is now `c97c6c1`. The corrections for #700, #701, #706 and
  #707 are kept in `backend/upstream-fixes.json`. The build stops if one of
  them no longer fits the selected core.
- Questions from the web interface appear in a native Android dialog.
- Artwork views of engine packages run on their own local address with their
  own session. Packages without this protocol keep working as before.
- The DOS browser runtime and the special cases for single engine packages were
  removed from the app. This replaces the DOS notes in the older sections below.
- Artworks can take board moves, use the common back button and open a file
  chosen by the user.
- Clock messages and moves scale to fit.
- Leaving PicoChess through its menu closes the app cleanly.

### 0.1.207 update

The current-engine footer shortcut still opens only the active engine levels. Back now follows the exact ordinary engine category and manufacturer hierarchy. Opening or browsing the shortcut does not select or restart an engine; explicitly selecting a different level uses the existing selection path. No clock or game-loop changes are involved.

### 0.1.205 update

- Remove the artwork-specific WebVr clock coupling. Artwork snapshots use only
  the existing generic TimeControl state and do not alter the PicoChess clock.
  Depth and node limits remain untimed; real timed levels remain available.
- Keep the existing interim #700/#701 fixes. No new clock hooks are installed
  in the Android host or staged PicoChess core.

### 0.1.203 update

- **Interim core fixes**, applied by `backend/stage_core.py` while the core is
  staged. They can go as soon as the shared core has its own solution:
  - #700: a computer move that was only announced is no longer played into the
    new position after New Game, a take-back or an engine change.
  - #701: after an engine change, the display and New Game show the name of the
    engine that is really loaded, not the previous one.
- **Clocks in engine artwork** use the same whole seconds as the main clock,
  also with a fixed time per move and with a flipped board.
- **Depth and node levels** show `--:--` (or a stopped clock) in engine artwork
  instead of the core's internal marker of 11:11. Real 671-second levels are
  unchanged.
- **Long traces** no longer freeze depth, nodes, time and score in engine
  artwork. The collected engine output stays bounded.
- **Engine settings in the footer:** the shortcut now has a chip-and-pawn icon
  and sits between board status and the other controls. The engine name appears
  only when it fits completely.
- **Artwork on request:** an engine package can offer levels with and without
  artwork. Artwork from an engine package opens when the level switches on both
  artwork (`Show Artwork`, `Graphics` or `Artwork`) and `Overlay`. Pure UCI play
  has no artwork and no extra waiting time.
- **Interactive historical artworks** of installed engine packages can show
  their own state and controls. The chess turk package can also show its own
  move first and announce it to the physical board afterwards. Without these
  packages nothing changes; no engine and no artwork is part of the source.
- **Retro computers without an e-board:** moves can be entered on the board
  that newer MAME artworks draw beside the computer. The original views and
  the computer's own keys keep working.
- **Retro Lua plugin:** preferred start view per computer, move entry on that
  board, and corrections for Mirage, Fidelity Elite Avant Garde and Novag Robot
  Adversary.

### 0.1.174 update

- **Engine level shortcut:** the compact knight-and-gear footer control opens
  the exact currently loaded engine's level picker. Opening or cancelling
  does not change the engine or level; missing/ambiguous identity safely
  falls back to the normal engine selector. The footer stays compact on
  narrow displays and e-ink devices.
- Engine artwork and historical boards now display an announced, legal
  engine move immediately, even when a physical e-board still awaits its
  placement. Authoritative game state and physical move validation remain
  unchanged; the placement acknowledgment does not replay the animation.
- A heritage viewer receives the full move history, initial position,
  clocks and independent Graphics/Overlay state. No private artwork is
  included in this repository update.
- An explicitly enabled native UCI `OwnBook` check takes precedence over
  a selected external opening book. The PGN Book Training exception and
  the ordinary book behavior of other engines are preserved.
- Accepted Narrator commentary and dialogue can finish across the matching
  engine reply. Ordinary move announcements remain queued; new game,
  takeback, voice/mode changes or critical clock time still cancel stale
  audio. A new move owner is still required for new commentary.
- Recognizes the standalone, same-signer Pionier artwork provider for the
  same two typed historical-model and safety-net options as the existing
  provider; no new generic trust or option access.
- The source-only build permits wholly absent optional private audio packs;
  incomplete local packs still fail validation. The generic PGN replay
  engine remains available, with local games and audio loaded only from
  the user’s own library, not from embedded personal examples. No private
  recordings, engines, models, ROMs, APKs or personal configuration are uploaded.

### 0.1.169 update

- A new game starts at once while a Retro engine is still thinking (#686, #687).
- The Retro Lua plugin includes the latest machine scripts from RandyR99/chessengine, merged with our Android changes.
- The Retro menu also lists a machine whose ROMs are in its parent's ZIP. The app compares the ZIP's
  checksums with `retro/parent-roms.json`, which was generated from MAME 0.289, so a machine with missing
  ROMs stays hidden. A parent archive in 7z format cannot be checked; its clones still need their own archive.

### 0.1.167 update

This replaces the 0.1.145 source. It adds the artwork galleries for OEX
engines, provider level presets, the DOS engine bridge, the PGN Replay & Guess
engine 1.2, more Narrator voices, the Danny & Nicole and Yasser & John
duos with short dialogues, Narrator text output, per-clip loudness, 433 Retro launch profiles and Novag Robot
support. The build uses our verified Stockfish 19 when supplied and otherwise
downloads the official Stockfish 18, so an engine is always built in.

Not in the repository, but part of the APK: `dos-browser.payload` (js-dos and
Pyodide runtime), the Novag Robot sounds, native libraries, the staged core and
the voice recordings. DOS programs, ROMs and engine packages are never
included; users import their own. The app starts without the DOS runtime, the
Novag sounds and the extra voices.

The Narrator changes to core files are in `packaging/narrator/dialogue.patch`.
`backend/stage_core.py` applies it when the core is packed; the core files in
this repository stay unchanged. `narrator_text_index.json` only holds the texts
written for the generated Nicole and HAL clips, no transcripts of recordings.
Additional voices can be built in with `backend/stage_core.py --voice-packs`.

The PGN engine 1.2 is an Android-only difference from the PicoChess core: it
adds time marks that keep the moves in step with the audio. The core still
uses its own version in `engines/pgn_engine`, which is unchanged.

### 0.1.134 update

The update fixes the Chessnut Evo WebView native select popup crash by using
an in-page single-choice dialog for Android. The staging script applies it
to both clock and settings templates. For the existing local 0.1.132
payload, `python3.11 apply_prepared_payload.py` applies the exact patch
after checking the template hashes and preserves the previous payload.

The local update verified all 2,094 payload member hashes against the
previous payload; only `clock.html` and `settings.html` changed. Dirk’s
`select-popup` browser regression passed with native Linux x86_64 Stockfish
and Chromium using temporary host-specific test paths. It exercised real
pointer input, changing a setting, cancel, save and reload. The APK and
physical Evo verification are reported by Dirk in the update guide.


### Independent review candidate after 0.1.208

This source candidate is based on the verified 0.1.208/code212 common host.
It is not a new signed APK; device acceptance is required separately. Optional
local package and ROM discovery is bounded and cannot delay built-in gameplay
indefinitely. Failed background transitions keep the game and clock paused,
offer an explicit retry and never restart an unverified search automatically.
PGN imports use a rollback journal before replacing any local collection, and
existing local replacements survive startup. Old generated core assets are
reclaimed only after successful startup and migration; unknown or modified
files, configurations and user data remain under app-private retired-cores.
MAME's abandoned scratch sessions are removed only when no worker is active;
the persistent Retro directories are untouched. Signed generic provider
metadata may declare closed live UCI variants and generated-level replacement,
while old package identities remain solely as explicitly bounded declarative
legacy compatibility rules. Rejected preset names and reasons are exposed in
the engine management list. No change to package signing or support claims.

Run the new neutral review fixture repeatedly with the pinned core and Python
3.11 dependencies, in addition to the complete existing suite:
```sh
PYTHONPATH=/path/to/pinned-core python3.11 -B Tests/test_android_independent_review_fixes.py
```
