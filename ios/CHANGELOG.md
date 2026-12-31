# PicoChess iOS Changelog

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
