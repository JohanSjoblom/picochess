#!/usr/bin/env bash
# Build the classical-only Android edition of official Stockfish 16.
set -euo pipefail
if (( $# < 3 || $# > 4 )); then
  echo "Usage: $0 STOCKFISH_OFFICIAL_ANDROID_ARMV8_TAR NDK_LLVM_BIN OUTPUT_ELF [OUTPUT_CORRESPONDING_SOURCE_TGZ]" >&2
  exit 2
fi
archive="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
toolchain="$(cd "$2" && pwd)"
binary="$(cd "$(dirname "$3")" && pwd)/$(basename "$3")"
bundled_source=""
if [[ -n ${4:-} ]]; then bundled_source="$(cd "$(dirname "$4")" && pwd)/$(basename "$4")"; fi
[[ "$(shasum -a256 "$archive" | awk '{print $1}')" == 20cd4814b889180dbebce81f30cdaacd6a88bfa5fb8b4264d48196456dae1d18 ]]
[[ -x "$toolchain/aarch64-linux-android21-clang++" && -x "$toolchain/llvm-strip" ]]
root="$(cd "$(dirname "$0")" && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
tar -xf "$archive" stockfish/src stockfish/AUTHORS stockfish/Copying.txt stockfish/README.md
python3 "$root/prepare.py" stockfish/src
cp "$root/"{build.sh,prepare.py,README.md} stockfish/
if [[ -n "$bundled_source" ]]; then
  tar -czf "$bundled_source" stockfish
fi
cd stockfish/src
export PATH="$toolchain:$PATH"
make -j"${JOBS:-4}" ARCH=armv8 COMP=ndk KERNEL=Linux OS=Android    EXTRACXXFLAGS="-DNNUE_EMBEDDING_OFF" EXTRALDFLAGS="-Wl,-z,max-page-size=16384" all
"$toolchain/llvm-strip" stockfish
"$toolchain/llvm-readelf" -h -l -d stockfish
install -m 755 stockfish "$binary"
shasum -a256 "$binary"
