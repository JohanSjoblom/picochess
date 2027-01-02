# Android Games: Scid vs. PC headless worker

PicoChess's original `get_games.tcl`, Wapp/JSON support, and three SCID4
database files are unchanged. This adapter does not invent a separate game
database or open a second HTTP port. It replaces only Wapp's listener entry
point inside a dedicated Tcl subprocess. EOF closes the original database
and causes a normal exit.

## Runtime
- executable: `libpico_scid.so` (an Android arm64 PIE), fixed app-selected path;
- process cwd: trusted private `gamesdb` with original `get_games.tcl`,
  `wapp.tcl`, `json/`, `games.si4`, `games.sn4`, `games.sg4`;
- `TCL_LIBRARY=<gamesdb>/tcl8.6` from the attached strip-free Tcl script
  runtime (archive `tcl8.6.tar.gz`);
- sole argv: trusted `<gamesdb>/pico-scid-worker.tcl`;
- stdout: marker `PICO_SCID_READY`, then one base64 UTF-8 JSON result line per
  base64 UTF-8 FEN input line. Initialization diagnostics and original searches
  log to stderr. A malformed frame returns `{"data":[]}`. No TCP listener.

## Source and build
- Scid vs. PC 4.26, official project source archive, GPL license in
  `COPYING.Scid-vs-PC`:
  https://downloads.sourceforge.net/project/scidvspc/source/scid_vs_pc-4.26.tgz
  SHA256 `386eda599c058c3da9fef64de2f5248d51204e00715b94babeb09976c36afa87`.
- Tcl core 8.6.16, official mirror tag and Tcl license (`LICENSE.Tcl`):
  https://codeload.github.com/tcltk/tcl/tar.gz/refs/tags/core-8-6-16
  SHA256 `05c061cca79a17efc61ef7c1cd873227a02a7c1fdc114aa6a4ecdd33ecf167f4`.
- Build with official Android NDK r27d, AArch64 API 24. Tcl is statically linked
  (no Tk GUI, no Tcl binary extension load). Scid's original tcscid target
  links only Android platform libs; no code fork for game searching.
- Original PicoChess gamesdb resources are from the deployed upstream source,
  not from Scid/Tcl archives. Wapp includes a BSD-2-Clause copyright notice and
  JSON files identify their originating Tcllib license. For distribution keep
  the corresponding original resources, source notices and build script.

```sh
bash build-scid.sh /tmp/tcl-core-8-6-16 /tmp/scid_vs_pc-4.26 \
  /path/to/ndk/toolchains/llvm/prebuilt/darwin-x86_64/bin /tmp/libpico_scid.so
COPYFILE_DISABLE=1 tar -czf tcl8.6.tar.gz -s ',^library,tcl8.6,' \
  -C /tmp/tcl-core-8-6-16 library  # macOS/BSD tar
```

Local integration verified using the installed Scid vs. Mac tcscid and the
real PicoChess database: standard position after e2e4 returns actual PGN
results, invalid framing returns an empty result, and stdout carries only
the specified protocol. That test does not substitute for the APK/Evo test
of the native Android runner.
