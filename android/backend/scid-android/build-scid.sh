#!/usr/bin/env bash
# Usage: build-scid.sh TCL_DIR SCID_DIR NDK_LLVM_BIN OUTPUT_ELF
set -euo pipefail
[[ $# == 4 ]]
T="$(cd "$1" && pwd)"
S="$(cd "$2" && pwd)"
N="$(cd "$3" && pwd)"
output="$(cd "$(dirname "$4")" && pwd)/$(basename "$4")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/target-tools" "$work/tcl-build" "$work/scid"
cat > "$work/target-tools/uname" <<'SCRIPT'
#!/bin/sh
case "$1" in
-s) echo Linux;;
-r) echo 5.10.0;;
-m) echo aarch64;;
*) exec /usr/bin/uname "$@";;
esac
SCRIPT
chmod +x "$work/target-tools/uname"
HOST_BUILD="${HOST_BUILD:-$(cc -dumpmachine)}"
export PATH="$work/target-tools:$N:$PATH"
cd "$work/tcl-build"
CC=aarch64-linux-android24-clang AR=llvm-ar RANLIB=llvm-ranlib \
    tcl_cv_sys_version=Linux-5.10.0 "$T/unix/configure" \
    --build="$HOST_BUILD" --host=aarch64-linux-android \
    --disable-shared --disable-symbols --disable-load --prefix=/no-install
make -j"${JOBS:-5}" libtcl8.6.a
cd "$work/scid"
cp -R "$S/src" "$S/Makefile.macOS" .
find src -type f -name '*.o' -delete
make -f Makefile.macOS -j"${JOBS:-5}" tcscid \
    CXX=aarch64-linux-android24-clang++ CC=aarch64-linux-android24-clang \
    'LINK=aarch64-linux-android24-clang++' 'TB=' \
    'CXXFLAGS=-std=c++11 -DTCL_ONLY -O2 -fno-exceptions -fPIE' 'CFLAGS=-O2 -fPIE' \
    'LDFLAGS=-pie -static-libstdc++ -Wl,-z,max-page-size=16384' \
    "TCL_INCLUDE=-I$T/generic" "TCL_LIBRARY=$work/tcl-build/libtcl8.6.a -ldl -lm -lz" \
    'ZLIB=-lz'
llvm-strip tcscid
llvm-readelf -h -l -d tcscid
install -m 755 tcscid "$output"
