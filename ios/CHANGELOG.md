## 0.20.120 – direct E-board selection and automatic restart

- The original System > EBoard menu and footer shortcut show the actual supported browser transports and active board. Selecting a board no longer opens a second board-type selector; Evo WLAN still requests its IPv4 address.
- A confirmed change of board type restarts PicoChess once automatically. Ordinary cold starts, cancelled changes and connection failures preserve the normal start and recovery controls.
- Built on the same core c97c6c1; no native iOS wrapper or private assets are included.

## 0.20.119 – paper artwork recovery

- A stalled automatic paper-engine presentation cannot hold a finished best move indefinitely; intentional manual Step replay remains user-paced while its artwork is responsive.
- Switching to a MAME engine always starts a new game, as in the shared core. The app no longer changes this when the switch fails.
- Interim core-fix registration rejects mixed old/new and duplicate anchors instead of silently accepting partial upstream integration.

## 0.20.118 – steady artwork board, core pull requests

- The packed core also applies the open core pull requests #706 (node limit) and #707 (analysis on the old position) until the shared core has them.
- The Pionier artwork keeps its 64 squares and only updates the changed ones; a moved piece slides instead of the board flickering.

## 0.20.114 – artwork button first

- The footer shows the artwork button as the first quick control from the left, before sound and board colours.

## 0.20.112 – the engine decides when it moves

- The application no longer delays an engine's move for an artwork. An engine that wants its presentation to finish first waits itself, before it sends bestmove.

## 0.20.111 – E-board shortcut in the footer

- Tapping the board status in the footer opens the original System > EBoard menu. The Chessnut Evo WLAN board is added to that list and opens its address dialog.

## 0.20.110 – engines separated from the application

- The application no longer contains code for a particular engine. It speaks UCI and offers generic helpers for an artwork view, an engine page, a machine add-on and user-owned program files.
- Everything engine specific now lives in its own package under `app/packages/` and is referenced by the engine catalogue: Pionier, Cray Blitz, the animated scene of Pico Battle Chess, the original DOS programs, the Python engine families and the mechanical sounds of the Novag Robot Adversary.
- Build: the DOS ZIP library and the optional emulator are placed inside the DOS package. The layout of the build inputs is unchanged.

## 0.20.67 – updates from older installed releases complete again

- Fix the update from releases up to 0.20.52, whose page stayed at "is being prepared. Please wait…" with Reload disabled. Those pages only offer Reload once the new service worker controls them, so the new worker now activates at once when, and only when, the running worker is such an older release. Reload itself stays manual. Newer releases keep the coordinated waiting handover.
- Use a new cache prefix for prepared releases. The regular cleanup of older releases deleted every other cache with the previous prefix, including the one being prepared.
- Identify the installed predecessor by the build number of its cached start page when it reports no cache name, and ask a sleeping worker again before giving up.

Changes since 0.20.52, developed as 0.20.53 to 0.20.66:

Updates and offline use
- Verify every cached application file, repair from verified copies and keep the previous version playable if an update cannot be completed. Updates no longer interrupt a running game or import. Downloaded packs are carried over to their new revision and older revisions stay usable.
- Start from downloaded files when the Home Server does not answer, even if Wi-Fi is connected. Report a failed or stalled start and offer a retry.
- Allow only one PicoChess window at a time to run a game or to change packs.

Engines and play
- Limit the waiting time for engine start-up, Stop and timed searches. Infinite analysis, depth and node searches stay unlimited. Report crashed engines.
- Allow Mephisto MM V up to 12 seconds for a forced move. Wait for Super Mondial B to be ready before its level is set.
- PGN Replay: stay at the end of the game on repeated requests, and recognize its final position.

Artwork and retro computers
- Check every artwork move and setup request against the current game, position and engine at the moment PicoChess processes it. Requests from an outdated view are rejected.
- Honor Show Artwork and Overlay as explicit options for historical engines, also per level. A manually closed artwork stays closed.
- MAME: remember the selected view for each machine, open artwork with the board gesture, recover sound after an interruption and show clear error messages. Play on with the internal layout if the artwork is missing.
- Novag Robot Adversary: support the additional 3D arm view and continue without mechanical sound if its samples are missing.
- Load the optional DOS emulator only when a DOS engine is used.

Files, games and settings
- Save PGN archives without overwriting newer or unreadable existing data. Offer unsaved and conflicting games as recovery downloads.
- Check ZIP imports for damaged, duplicate or unsafe entries and limit unpacking to the declared size. Cancelled or failed engine imports keep the previous version.
- Use matching audio index files for imported PGN games with sound.
- Keep a selected voice, book, narrator or favorite that is temporarily unavailable, and save settings at once.
- Fix the PGN upload button in other languages and show import errors.
- Decode Ogg Vorbis voices on iPads without native support, with a bundled decoder (see vendor/VOICE-DECODER-NOTICES.txt).

Build
- `backend/core_fixes.py` now also carries the Mephisto MM V and artwork gesture fixes for the packed core. The shared core files are unchanged.
- Require pinned build inputs and identify the app by the core archives it runs.
- Remove PGN presets that need files outside this repository.

## 0.20.52 – package-declared engine capabilities and clearer cleanup status

- Consolidate previously separate browser-host implementations into one common code path. Engine identity is no longer used as a host-side selector for interactive artwork, renderer/worker dispatch, historical telemetry, DOS transport, PGN media import, or the default opponent/tutor roles. Package catalogues declare versioned capabilities and installed resources; the host resolves only trusted, pre-registered adapters, not arbitrary catalogue-supplied scripts or URLs.
- Keep native UCI option definitions and types unchanged. Interactive artwork is explicitly opt-in; host-only options are exposed only when actually supported. Preserve legacy Graphics/Artwork aliases and established static-history overlay behavior without allowing unknown or malformed capability declarations to grant an interactive viewer. Pure UCI remains usable without an artwork window.
- Preserve existing engines, levels, favourites, legal moves, existing installable provider adapters and normal PicoChess play. Historic presentation order uses an authenticated legal result, matching position/search generation and a bounded host deadline, with clock safeguards and fail-open release on timeout, stop or renderer failure. No provider can hold an engine reply indefinitely.
- Separate optional engine-specific telemetry adapters and hash-checked support modules from the common Python transport. Keep DOS asset/protocol binding and PGN replay/media directories, optional media and archived-game filenames as package data. Edition-specific narrator defaults and download text are configuration, not duplicated host logic.
- Share service-worker boot/runtime across installations; generate separate version/cache/pinned manifest data and keep the ordinary offline catalogue and app available. Standard opponent/tutor fallback selection is declared in package metadata and verified during packaging.
- Harden optional obsolete managed-file cleanup: verify fresh network-only version/catalogue/asset-index proof (without changing ordinary cached catalogue access), recheck SHA-256 inside one locked IndexedDB transaction, and roll back all changes on a same-size concurrent replacement, mismatch, storage error or timeout. Explicitly distinguish verified zero obsolete files, no known local entries while the Home Server is unavailable, potential entries requiring server verification, invalid server proof, and local storage failure. Never confirm or delete without verified current proof. Own files, voices, books, ROMs and other media stay untouched.
- Neutral PWA build and actual browser tests: original core, service worker, offline start and legal moves, independent post-freeze registered engine/artwork on/off without stale viewers, exact cleanup and concurrent-substitution rollback. Private installation/optional provider data are not included. Native iPad GUI gameplay and every optional engine/provider combination are not asserted by these browser tests.


## 0.20.50

- Keep the focused current-engine level shortcut and restore the actual engine catalogue Back path (manufacturer/model, category, Engine, main menu). Opening and browsing never change the active engine or level.

## 0.20.49

- Add optional registered MAME artwork board input and explicit position setup through the existing PicoChess move/position APIs. Guard physical-board, hidden, stale and duplicate intents; require provider support.
- Honor per-level explicit Artwork/Overlay opt-in for registered artwork; plain engines stay headless.
- Synchronize 24 generic Randy MAME interface updates.

## 0.20.48

- Remove the decorative Pionier 0.7 game-clock cells; keep the last move and actual engine search diagnostics. The normal PicoChess clock is unchanged.

## 0.20.47

- Remove special artwork clock coupling to the shared core display device. Generic browser state continues to expose ordinary time-control values; depth and node levels remain untimed. The normal PicoChess clock and UCI search limits are unchanged.

## 0.20.46

- Artwork no longer shows the core's internal marker of 11:11 as a clock on depth and node levels. Real 671-second levels are unchanged.

## 0.20.45

- Show the main clock’s white and black times in artwork, including seconds per move, pauses, increments, and reversed boards.
- Interim core fixes, applied to the packed core by `backend/core_fixes.py` until the shared core has its own: no announced computer move is played into a new position after New Game, take-back or engine change (#700), and New Game shows the name of the engine that is really loaded (#701).

## 0.20.41

- Added a one-tap Engine Level shortcut (knight and gear) to the responsive footer. It opens the currently loaded engine's exact level picker; opening or cancelling never changes the engine, and choosing its existing level is a no-op. The normal Engine menu is unchanged.

## 0.20.44 (generic public-source update)

- Center the engine settings shortcut in the actual gap between e-board status and the right-hand controls, using the chip-and-pawn icon. Show the complete current engine name only when it fits; keep the existing controls and level picker intact.
- Show registered artwork in the full app viewport, hiding the underlying interface without changing the game. Keep Back and History controls clear of the artwork and account for safe-area insets.

## 0.20.43 (generic public-source update)

- Show a legal announced engine reply immediately in registered artwork and history views, without committing the physical-board move twice.
- Use the existing physical-board lift/return gesture for supported registered views. Clear History / Engine Artwork navigation labels.
- Honor an explicitly enabled, advertised UCI OwnBook option rather than overriding the engine book with the host book; PGN book-training keeps its existing behavior.
- Private engine packages and artwork collections are not included.
