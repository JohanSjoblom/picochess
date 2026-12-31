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
