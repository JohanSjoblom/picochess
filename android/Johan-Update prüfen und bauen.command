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
project=$PWD
upstream="${PICOCHESS_UPSTREAM_REPO:-$HOME/PicoChess Mac Test}"
export PICOCHESS_UPSTREAM_REPO="$upstream"
export PICOCHESS_RESOURCE_DIR="${PICOCHESS_RESOURCE_DIR:-$upstream}"
python="$HOME/PicoChess Mac Test/venv/bin/python"
[ -x "$python" ] || python="$(command -v python3.11)"
mode="${1:-}"
case "$mode" in ""|--check-only|--check-latest|--build-latest) ;; *) echo "Aufruf: $0 [--check-only|--check-latest|--build-latest]" >&2; exit 2;; esac
scratch="$(mktemp -d /tmp/picochess-upstream.XXXXXX)"
trap 'rm -rf "$scratch"' EXIT
# Source-first neutral tree: keep generated files in a retained, separate
# build source. Do not rely on .gitignore to protect the public export.
neutral_output=""
if [ "$(basename "$(dirname "$(dirname "$project")")")" = "Quellcode" ]; then
    workspace="$(dirname "$(dirname "$(dirname "$project")")")"
    mkdir -p "$workspace/Build-Quellen/android"
    neutral_output="$(mktemp -d "$workspace/Build-Quellen/android/latest.XXXXXXXX")"
    log="$neutral_output/Johan-Update.log"
else
    log="$project/Johan-Update.log"
fi

run_update() {
    local old new
    old="$(sed -nE 's/^PIN = "([0-9a-f]{40})"$/\1/p' "$project/backend/stage_core.py")"
    [ "${#old}" -eq 40 ]
    if [ "$mode" = "--check-only" ]; then
        new="$old"
        echo "Testlauf: Prüft den bereits gewählten Stand $new; veröffentlicht nichts."
    else
        echo "Lade Johans offiziellen master-Stand, ohne die Mac-Arbeitskopie umzuschalten…"
        git -C "$upstream" fetch --no-tags https://github.com/JohanSjoblom/picochess.git refs/heads/master
        new="$(git -C "$upstream" rev-parse 'FETCH_HEAD^{commit}')"
        if [ "$old" = "$new" ] && [ "$mode" != "--check-latest" ] && [ "$mode" != "--build-latest" ]; then
            echo "Keine neuere Änderung: Der Android-Port verwendet bereits $old."
            return
        fi
        git -C "$upstream" log -1 --format='Prüfe %h · %s' "$new"
    fi

    mkdir -p "$scratch/project"
    rsync -a --exclude='/app/build/' --exclude='/app/.cxx/' --exclude='/build/' \
        --exclude='/.gradle/' --exclude='/Testbuilds/' --exclude='/.git/' \
        --exclude='/Johan-Update.log' --exclude='/Tests/Pruefberichte/' --exclude='__pycache__/' \
        --exclude='/app/src/main/assets/picochess-core.payload' "$project/" "$scratch/project/"
    cp "$project/backend/stage_core.py" "$scratch/stage.before"
    cp "$project/app/build.gradle" "$scratch/gradle.before"
    cd "$scratch/project"
    "$python" - "$old" "$new" <<'PY'
from pathlib import Path
import re,sys
old,new=sys.argv[1:]
if not re.fullmatch(r"[a-f0-9]{40}",new):
    raise SystemExit("Unerwartete Git-Referenz.")
p=Path("backend/stage_core.py")
s=p.read_text()
needle=f'PIN = "{old}"'
assert s.count(needle)==1
p.write_text(s.replace(needle,f'PIN = "{new}"'))
p=Path("app/build.gradle")
s=p.read_text()
c=re.search(r"^\s*versionCode (\d+)$",s,re.M)
v=re.search(r"^\s*versionName '(\d+)\.(\d+)\.(\d+)(?:-[A-Za-z0-9-]+)?'$",s,re.M)
if not (c and v):
    raise SystemExit("APK-Versionsformat hat sich geändert.")
s=s.replace(f"versionCode {c[1]}",f"versionCode {int(c[1])+1}",1)
s=s.replace(v[0],f"        versionName '{v[1]}.{v[2]}.{int(v[3])+1}-upstream-test'",1)
p.write_text(s)
PY
    "$python" backend/stage_core.py "$upstream" --resource-dir "$PICOCHESS_RESOURCE_DIR"
    local embedded
    embedded="$(tar -xOzf app/src/main/assets/picochess-core.payload UPSTREAM-COMMIT.txt)"
    [ "$embedded" = "$new" ]
    for test in PICO_VERIFY_ANDROID_TOOLBAR PICO_VERIFY_ANDROID_VIEWPORT PICO_VERIFY_ANDROID_DGT PICO_VERIFY_ANDROID_GO PICO_VERIFY_ANDROID_EBOARDS PICO_VERIFY_CUSTOM PICO_VERIFY_RETRO_START PICO_VERIFY_RETRO_BOOT_AUDIO PICO_VERIFY_RETRO_BOOT_FAILURE; do
        env "$test=1" "$python" Tests/original-oex-browser.py
    done
    if [ -x /Applications/ScidvsMac.app/Contents/MacOS/tcscid ]; then
        PICO_VERIFY_ANDROID_GAMES=/Applications/ScidvsMac.app/Contents/MacOS/tcscid \
            "$python" Tests/original-oex-browser.py
    else
        echo "Hinweis: Scid-Mac-Referenz fehlt; Games benötigt noch einen Gerätetest."
    fi
    PICOCHESS_UPSTREAM_UPDATE_IN_PROGRESS=1 ./'Original-APK bauen.command'
    local -a candidates=(Testbuilds/*.apk)
    [ "${#candidates[@]}" -eq 1 ] && [ -f "${candidates[0]}" ]
    "$python" Tests/android_regression.py --host --apk "${candidates[0]}"
    unzip -p "${candidates[0]}" assets/picochess-core.payload > "$scratch/verified-core.payload"
    unzip -p "${candidates[0]}" assets/chaquopy/app.imy > "$scratch/verified-app.imy"
    PICO_ANDROID_TEST_PAYLOAD="$scratch/verified-core.payload" PICO_ANDROID_TEST_MODULES="$scratch/verified-app.imy" \
        PICO_VERIFY_ANDROID_NARRATOR=1 "$python" Tests/original-oex-browser.py
    [ -z "$mode" ] || [ "$mode" = "--build-latest" ] || { echo "Alle Prüfungen bestanden; Projekt und Evo wurden nicht geändert."; return; }
    cmp -s "$scratch/stage.before" "$project/backend/stage_core.py"
    cmp -s "$scratch/gradle.before" "$project/app/build.gradle"
    if [ -n "$neutral_output" ]; then
        # Retain exactly the tested source and its generated files for auditing.
        cd "$scratch"
        mv project "$neutral_output/android"
        cd "$neutral_output/android"
    fi
    "$python" - "$project" "$neutral_output" <<'PY'
from pathlib import Path
import os, re, shutil, sys, tempfile
project=Path(sys.argv[1])
apk,=Path("Testbuilds").glob("*.apk")
neutral_output = sys.argv[2]
published = apk.resolve() if neutral_output else project/"Testbuilds"/apk.name
plan=[(Path("backend/stage_core.py"),project/"backend/stage_core.py"),
      (Path("app/build.gradle"),project/"app/build.gradle")]
if not neutral_output:
    if published.exists():
        raise SystemExit("Diese APK-Version existiert bereits; nichts wurde überschrieben.")
    published.parent.mkdir(parents=True, exist_ok=True)
    # Preserve the actual Gradle output as the build-evidence input for
    # source_guard. The scratch checkout must not be its only copy.
    raw = Path("app/build/outputs/apk/debug/app-debug.apk")
    raw_dest = project/raw
    raw_dest.parent.mkdir(parents=True, exist_ok=True)
    plan += [(Path("app/src/main/assets/picochess-core.payload"),project/"app/src/main/assets/picochess-core.payload"),
             (raw,raw_dest),(apk,published)]
    proof = raw.with_suffix(".source-proof.json")
    if os.environ.get("PICOCHESS_SOURCE_GUARD"):
        if not proof.is_file(): raise SystemExit("Bauzeit-Nachweis fehlt; keine Promotion.")
        plan += [(proof,raw_dest.with_suffix(".source-proof.json"))]
previous={}
staging=[]
restored=[]
def temp(dest):
    fd,name=tempfile.mkstemp(prefix=".update-",dir=dest.parent)
    os.close(fd)
    return Path(name)
try:
    for source,dest in plan:
        new=temp(dest)
        staging.append((new,dest))
        shutil.copy2(source,new)
        if dest.exists():
            backup=temp(dest)
            previous[dest]=backup
            shutil.copy2(dest,backup)
    for new,dest in staging:
        os.replace(new,dest)
        restored.append(dest)
except BaseException:
    for dest in reversed(restored):
        if dest in previous:
            os.replace(previous[dest],dest)
        else:
            dest.unlink(missing_ok=True)
    raise
finally:
    for p,_ in staging:
        p.unlink(missing_ok=True)
    for p in previous.values():
        p.unlink(missing_ok=True)
print(f"Neue signierte Test-APK: {published}")
PY
}
# The worker keeps errexit enabled; do not call it as an if-condition.
set +e
( set -e; run_update ) 2>&1 | tee "$log"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
    echo "Fertig. Nichts wurde auf dem Evo installiert."
else
    echo "Update abgebrochen. Details stehen in $log." >&2
    exit 1
fi
