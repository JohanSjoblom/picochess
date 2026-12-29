# Focused MAME 0.289 WebAssembly build (Mephisto MM II / IV / V)

Actual MAME git commit `f34f02505e32c1993c6a782b6814232cbfc74e36` (`mame0289` tag). Emscripten SDK official **6.0.2**, available under `emsdk`. Only public emulator source downloaded; no commercial ROMs. `src/mame/hegenerglaser/mm2.cpp` includes `mm5` 5.1 and `mm5a` 5.0, with internal `layout_mephisto_mm5`. The actual generated target includes Lua interpreter, Lua libraries, and frontend `luaengine`, `luaengine_input`, `luaengine_mem`, `luaengine_render` and `luaengine_debug` objects.

First build is running; inspect `logs/mame-build.log` and `find upstream/build -name '*.o' | wc -l` before restarting. With ~1,060 units on 5 jobs, allow substantial compile time. Build dependencies zlib, freetype, harfbuzz, SDL3 and SDL3_ttf already built. Reuse SDK and incremental build files.

```
source emsdk/emsdk_env.sh
cd upstream
emmake make -j5 SUBTARGET=mmchess SOURCES=src/mame/hegenerglaser/mm2.cpp REGENIE=1 WEBASSEMBLY=1 OPTIMIZE=1 SYMBOLS=0 TOOLS=0 NOWERROR=1 NO_USE_MIDI=1 NO_USE_PORTAUDIO=1 NO_USE_PULSEAUDIO=1 NO_USE_PIPEWIRE=1
```

## Next: browser loader and transport

Export `FS` and `callMain` in `scripts/genie.lua` Emscripten configuration's `EXPORTED_RUNTIME_METHODS` (original only `cwrap`); use regenerated project/reference link options. Actual MAME will need canvas. Configure `Module.noInitialRun=true`, `Module.canvas=...`; after `Module.onRuntimeInitialized`, use `Module.callMain(['-listfull','mm5'])` for ROM-free driver listing. If satisfactory, use user's provided local `mm5.zip` via JS file input and virtual `FS`, never fetch/distribute proprietary ROM data. The real Android plugin under `android-bridge/picochessbridge` already has an atomic numbered file-mailbox channel compatible with Emscripten FS; from JavaScript emit `in-000001` etc by draft and rename, consume `out-000001` etc. Copy `upstream/plugins/boot.lua` + the full matching user plugin into virtual `/session/plugins`, use `-pluginspath /session/plugins -plugin picochessbridge`, maintain `/session/lease`, handle `/session/closed`. Verified isolated proof lives at `transport-proof/` and specifically executes the original Android Lua transport, no simulated or fake chess moves.

`diagnostic/mm5diag.patch` and `diagnostic/roms/mm5diag.zip` are optional original synthetic 65C02 diagnostic: three alternating status LEDs, interrupt handler, no chess algorithm and no historical firmware. Apply patch to the upstream MAME sources after initial build, regenerate driver list, then run `mm5diag` with the synthetic ZIP. Never label this as a Mephisto chess game; it only proves execution/rendering of emulated hardware on a clean ROM. Actual move testing requires original user ROM import.

## Verified runtime build and exact fixes

MAME 0.289 WebAssembly compilation and link succeeded for 23 focused drivers. Emscripten 6.0.2.
Apply `mame-export-fs-and-lua-eh.patch` and `mame-sdl3soft-browser.patch` to the pristine tagged MAME source before running the build command above. The former exposes FS/callMain and allows Lua's protected-call exception handler; the latter correctly registers SDL3 software rendering in the browser rather than a disabled SDL1 stub.

Apply `mame-js-resizable-buffer.patch` to generated JS after linking. It avoids Chrome's TextDecoder rejection of resizable ArrayBuffers. Split the WASM into three files with `split -b 16M -d -a 2 mmchess.wasm mmchess.wasm.part-` in the browser directory. The supplied HTML instantiates concatenated chunks via Module.instantiateWasm. Emscripten 6 ignores Module.wasmBinary in this generated runtime.

Tests with our authorized privately imported original Mephisto MM V ROM:
- Full WASM on Node dummy SDL, original Android PicoChess Lua plugin: uciok, readyok, 1.e4 -> c7c6; exit 0.
- Full WASM with the corrected SDL3 software renderer and original plugin: uciok, readyok, 1.e4 -> e7e5; exit 0.
- Actual Chrome browser display with internal MAME piece artwork, real emulated CPU and devices, original plugin returns identity/Level/Speed/uciok. Browser readyok and bestmove have not yet been verified; desktop browser startup was slow.
- No iPad or Safari test yet. No ROMs nor private external artwork are included in this directory.

The UI now offers a local-only IndexedDB cache for selected ROM and artwork ZIPs. Cache is optional and user-visible, and can be cleared without touching original files. The local artwork ZIP should have default.lay and corresponding images at ZIP root. Caching and optional external artwork are implemented but not yet browser-tested. The website contains only redistributable upstream chess SVGs with their source README; imported private ROMs/artwork never get sent to the server.

MAME license: see MAME-COPYING.txt and upstream complete corresponding source at https://github.com/mamedev/mame/tree/mame0289 (exact commit f34f02505e32c1993c6a782b6814232cbfc74e36); accompanying source patches reproduce our changes. Android picochessbridge plugin source is included, BSD-3-Clause. Lua documentation and source part of MAME. Emscripten SDK source: https://github.com/emscripten-core/emscripten/tree/6.0.2 .
