#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
# Use the existing source-first guard when building inside its workspace.
if [ -z "${PICOCHESS_SOURCE_GUARD:-}" ]; then
    search="$PWD"
    while [ "$search" != "/" ]; do
        if [ -f "$search/source_guard.py" ] && [ -d "$search/Quellcode/android/android" ]; then
            export PICOCHESS_SOURCE_GUARD="$search/source_guard.py"
            break
        fi
        search="$(dirname "$search")"
    done
fi
# The normal entry always checks official master first. The update worker
# invokes this same builder only inside its isolated candidate, with a guard.
if [ "${PICOCHESS_UPSTREAM_UPDATE_IN_PROGRESS:-0}" != "1" ]; then
    exec './Johan-Update prüfen und bauen.command' --build-latest
fi
buildtools="$HOME/Library/Android/picochess-buildtools"
if [ ! -d "$buildtools" ]; then buildtools="/tmp/molli-pico-android-buildtools"; fi
export JAVA_HOME="${JAVA_HOME:-/Library/Java/JavaVirtualMachines/jdk-20.jdk/Contents/Home}"
export ANDROID_HOME="${ANDROID_HOME:-$buildtools/sdk}"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$buildtools/gradle-home}"
export PATH="$HOME/PicoChess Mac Test/venv/bin:$JAVA_HOME/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
gradle="$(command -v gradle || true)"
if [ -x ./gradlew ]; then gradle=./gradlew
elif [ -x "$buildtools/gradle-8.13/bin/gradle" ]; then gradle="$buildtools/gradle-8.13/bin/gradle"; fi
if [ -z "$gradle" ] || [ ! -x "$ANDROID_HOME/build-tools/35.0.0/apksigner" ]; then
    printf '%s\n' 'Gradle 8.13 und Android-SDK 35 fehlen. Siehe START HIER.md.'
    exit 2
fi
upstream="${PICOCHESS_UPSTREAM_REPO:-$HOME/PicoChess Mac Test}"
resources="${PICOCHESS_RESOURCE_DIR:-$upstream}"
python3 packaging/stage_mame_native.py
python3 backend/stage_core.py "$upstream" --resource-dir "$resources"
classic_source="backend/stockfish16-classical/stockfish16-classical-source.tar.gz"
source_asset="app/src/main/assets/stockfish16-classical-source.payload"
if ! cmp -s "$classic_source" "$source_asset"; then cp "$classic_source" "$source_asset"; fi
source_fingerprint=""
if [ -n "${PICOCHESS_SOURCE_GUARD:-}" ]; then
    source_fingerprint="$(python3 "$PICOCHESS_SOURCE_GUARD" build-fingerprint android --root "$PWD")"
fi
"$gradle" --no-daemon :app:assembleDebug --console=plain
apk="app/build/outputs/apk/debug/app-debug.apk"
"$ANDROID_HOME/build-tools/35.0.0/apksigner" verify "$apk"
python3 packaging/verify_original_apk.py "$apk"
if [ -n "$source_fingerprint" ]; then
    python3 "$PICOCHESS_SOURCE_GUARD" bind-build android --root "$PWD" --artifact "$apk" --before "$source_fingerprint"
fi
mkdir -p Testbuilds
stage_dir="$(mktemp -d Testbuilds/.pico-build.XXXXXXXX)"
temp="$stage_dir/export.apk"
trap 'rm -f "$temp"; rmdir "$stage_dir"' EXIT
# On macOS, APFS can duplicate the signed artifact without another full disk copy.
cp -c "$apk" "$temp"
version="$("$ANDROID_HOME/build-tools/35.0.0/aapt" dump badging "$apk" | sed -n "1s/.*versionName='\([^']*\)'.*/\1/p")"
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9-]+)?$ ]]; then
    printf '%s\n' 'Unerwartete Version im APK-Manifest.' >&2
    exit 3
fi
label="$version"
case "$version" in
    *-ui-test) label="${version%-ui-test}-UI-Test";;
    *-tutor-test) label="${version%-tutor-test}-Tutor-Test";;
    *-books-test) label="${version%-books-test}-Books-Test";;
    *-retro-test) label="${version%-retro-test}-Retro-Test";;
    *-board-test) label="${version%-board-test}-Board-Test";;
    *-voice-test) label="${version%-voice-test}-Voice-Test";;
    *-oex-test) label="${version%-oex-test}-OEX-Test";;
esac
out="Testbuilds/PicoChess-Original-Android-$label.apk"
mv "$temp" "$out"
printf 'APK: %s\n' "$PWD/$out"
