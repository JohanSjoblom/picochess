# PicoChess Android – developer handoff for Randy

## 1. Start here

This is Dirk's private development snapshot of the Android test build 0.1.132 (Android versionCode 133, Gradle versionName 0.1.132-session-pause-test), based on Johan Sjöblom's official PicoChess 4.4.1 commit 22952c90f9c893bbf44c055992be5ee399e2a23b. It is not an official release or repository fork. You are welcome to investigate, fix and test it independently; proposed general improvements can later be discussed with Johan.

The companion installation ZIP contains the signed APKs, MAME support and artwork/ROM data. This developer ZIP intentionally contains no personal game history, signing key, device settings, ROM archives, old APKs or build caches. The supplied native ARM64 binaries and staged runtime payload are the actual build inputs, not replacements for the third-party source repositories. The supplied source references and licences identify their origin.

## 2. Give this prompt to your coding AI

Open the extracted project directory, read this file, Original-Port/AGENTS.md and the maintenance/pause/update notes. Inspect the exact existing implementation and the upstream reference before proposing changes. Reuse existing menus, options, engine protocols, settings, icons and mechanisms. Do not invent a parallel implementation or add hardcoded engine exceptions. Keep Android-only changes in this port, not in Johan's source tree. Make a separate Git branch or working copy for every candidate. Reproduce the reported issue first, make the smallest fix that satisfies it, add a focused regression test, and verify the actual UI / device behavior where possible. Distinguish protocol or simulated tests from real board tests; never claim an untested device behavior works. Report the exact changed files, tests run and limitations. Do not install, erase, share or publish anything unless Randy explicitly asks; do not overwrite working app data.

## 3. Build the prepared snapshot independently (first build)

Install the standard Android SDK platform 35, build-tools 35.0.0, Gradle 8.13 and a JDK compatible with Android Gradle Plugin 8.13.2 (the original Mac used JDK 20; JDK 17+ supported by the plugin); Python 3.11 executable on PATH. The Gradle project uses Chaquopy 17.2.0 and requires internet access to its Maven/Python package dependencies on a fresh machine. It builds ARM64 Android, minimum API 24. Use your own debugging/signing key, never Dirk's.

In a shell, cd into Original-Port (NOT the installation ZIP). Set ANDROID_HOME (or ANDROID_SDK_ROOT) to your SDK, JAVA_HOME to your JDK, and verify python3.11 and gradle are available. Then run:

    gradle --version
    gradle --no-daemon :app:assembleDebug --console=plain

The APK is app/build/outputs/apk/debug/app-debug.apk. Use your SDK's apksigner verify and, with Python 3.11, packaging/verify_original_apk.py against it. Python dependency installation may need the bundled local wheels, already referred to by app/build.gradle. The prepared PicoChess core and native libraries are already included, so this first build does not depend on Dirk's Mac checkout or the standalone MAME donor APK. The old .command scripts are retained as the exact reference to Dirk's workflow but contain Mac-specific paths and must not be blindly executed on another computer. Adapt those paths and use an ordinary cp instead of macOS cp -c outside APFS.

Android APK updates require the same package ID AND signing key. A Randy-signed APK cannot simply overwrite Dirk-signed installation; export/back up the app's data first, or use an isolated test applicationId after carefully checking all authorities and bridge identifiers. Never casually uninstall a working build. Keep the package ID and same Randy key for future self-built updates.

## 4. Architecture and modified upstream code

- Upstream source: https://github.com/JohanSjoblom/picochess ; pin in backend/stage_core.py. The app runs real PicoChess locally with embedded CPython and Tornado through a protected loopback connection. No Raspberry Pi.
- backend/stage_core.py takes ONLY the pinned Git snapshot and official checksum-verified books/Games resources, then applies Android adaptation seams. It is the canonical procedure for reapplying changes. packaging/android_*.py/.js and advanced-profiles contain the patch routines. The supplied document UPSTREAM-CHANGES.diff records actual text differences between the packaged core and original committed upstream files. It is a review aid, NOT a patch to apply blindly to a newer version.
- Java/AIDL Android layer: app/src/main/java, app/src/main/aidl, AndroidManifest.xml – BLE Chessnut Go/Millennium, classic DGT Bluetooth, USB Certabo, Evo's local board, access permissions, UI, native child process/engine lifecycle and app-background pause/resume.
- app/src/main/python – Android adapters for board data, clocks, OEX, engine presets, subprocesses, local game database, audio, Retro, and the original core. app/src/main/assets/picochess-core.payload is a gzip tar of the patched upstream runtime. To inspect, extract into a temporary directory, not into the Git checkout. Permanent upstream adaptations belong in staging scripts so they survive subsequent updates.
- OEX handles separately installed original engines plus custom level profiles. Preserve the existing generic Overlay = true UCI-level metadata; do not invent another flag. The internal artwork viewer and MAME overlays must not pause/restart the game. A real external app switch pauses the game and should retain connections/session where Android permits. Test Home/return, standby, active calculation and physical move/LED state. MAME is an embedded native integration with Lua/UCI bridge, not an OEX engine.
- PicoNarrator: packaging/narrator contains Python, existing motif logic and both sets of prepared clips; voice selection via INI. No replacement of standard move announcements or tutor analysis. Reuse actual game/evaluation data rather than generating invented comments.
- UI footer: E-board quick selector, board color, audio, artwork control, compact version labels. Keep native controls and consistent symbols, no redundant UI.
- Read the German technical notes for historical detail; they are part of the working documentation, not all claims refer to the current exact version. Use the actual source plus current test results as the authority.

## 5. Updating from Johan's GitHub (reapply, don't replace)

Clone upstream into its own separate folder; never clone over this port. Keep the original snapshot and the latest working APK intact. Fetch master, compare the pinned commit with the new candidate (git diff old..new). Read the current stage_core.py and change/assertion anchors in packaging. In a separate copy of the port, run:

    python3.11 backend/stage_core.py /absolute/path/to/upstream --commit <approved-candidate-sha>

The script downloads the official resource archives associated with that commit and checks their hashes; optional verified local archive switches are documented in --help. It stops on a changed anchor rather than silently dropping a feature. If it fails, inspect the new upstream code and adapt only the affected patch, preserving functionality. Review the resulting payload against the previous one. Once successful, set the pin to the candidate commit in stage_core.py and increment versionCode/versionName in app/build.gradle. For native MAME upgrades independently obtain the exact official MAME4droid APK, compare licences and SHA256, place it in Aktuelle MAME-Installation, update the version/hash pin only after review, and run packaging/stage_mame_native.py. Do not arbitrarily mix MAME libraries or change ROM directories.

Use Johan-Update prüfen und bauen.command as the detailed reference workflow (candidate build and test gate before promotion); adapt Mac-specific paths to Randy's host, do not overwrite originals. The already-prepared payload supports a normal first Gradle build without re-staging. For a permanent update, always regenerate payload from staging; never edit a generated payload alone. Stockfish 18 and 16 Classical are separate native executables; see backend/stage_stockfish.py, backend/stockfish16-classical and their source references.

## 6. Tests and verification

Run the exact packaged verification, then the host regression suite (Tests/android_regression.py --help; --host --apk <apk>), selected tests/test_android_*.py as appropriate, and the original-browser/OEX tests. Read Tests/Android-Prüfsuite.md and the lifecycle document. The test scripts use Python packages and platform-specific tools where noted (e.g. Chromium/Playwright, Java, adb); adapt host paths, do not waive failing assertions. The tests have deliberately separate physical-hardware checks: Evo AIDL and BLE board/LEDs, DGT, Millennium/Certabo where hardware available, two-way engine artwork switch by button and piece lift, correct clock/position, OEX option import and saving levels, MAME start/restart/ROM, audio/settings, real app switching and return. This is a private test build; not every e-board was physically tested.

## 7. Optional OEX engines

The second directory contains our own Cray Blitz and Pico Battle Chess OEX bridge source (current install packages 0.8 / 0.6). They are independent app packages, not hardcoded in PicoChess. Their original build scripts have Dirk's machine-specific NDK, runtime, original-asset and toolchain paths. The actual ARM64 native dependencies and prepared viewer assets are already in the matching APKs in the installation ZIP; extract only needed build inputs from those APKs, preserving licences and attribution. Cray Blitz uses the separately provided native UCI engine and an Artwork viewer, not a reverse-engineered copy of another executable. The Cray donor portrait APK and upstream sources for third-party engines are separate dependencies, not asserted to be ours. Battle Chess's wrapper source includes the snapshot used to build the OEX package. For graphics corrections, preserve its original 3D assets, sounds and options, with no separate analysis commentator. For complete native wrapper rebuilds install NDK r27c and obtain the pinned Chaquopy Python ARM64 runtime. Read OEX build.sh, replace hardcoded paths with your local SDK/NDK and inputs, use your own signing key and verify actual Android discovery/UCI/graphics switch. These auxiliary build scripts have not been independently built on Randy's computer.

## 8. Sources and distribution

PicoChess https://github.com/JohanSjoblom/picochess ; MAME4droid Current 1.41.2 https://github.com/seleuco/MAME4droid-Current/releases/tag/v1.41.2 ; Stockfish 18 https://github.com/official-stockfish/Stockfish/releases/tag/sf_18 . Stockfish 16 Classical corresponding source included under backend/stockfish16-classical. Observe all upstream licences, attribution and matching-source obligations. The package is for private compatibility testing. Do not redistribute proprietary ROM or artwork/voice/third-party assets publicly without the appropriate permissions. 
