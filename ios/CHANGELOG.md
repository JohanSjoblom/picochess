# PicoChess iOS Changelog

## 0.20.41

- Added a one-tap Engine Level shortcut (knight and gear) to the responsive footer. It opens the currently loaded engine's exact level picker; opening or cancelling never changes the engine, and choosing its existing level is a no-op. The normal Engine menu is unchanged.

## 0.20.43 (generic public-source update)

- Show a legal announced engine reply immediately in registered artwork and history views, without committing the physical-board move twice.
- Use the existing physical-board lift/return gesture for supported registered views. Clear History / Engine Artwork navigation labels.
- Honor an explicitly enabled, advertised UCI OwnBook option rather than overriding the engine book with the host book; PGN book-training keeps its existing behavior.
- Private engine packages and artwork collections are not included.
