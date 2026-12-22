# Stockfish 16 Classical for Android ARM64

This is Stockfish 16 (GPLv3, official release tag `sf_16`, commit
`68e1e9b`), not a new official Stockfish release. Original authors and
licence accompany the modified corresponding source archive.
The program always uses Stockfish 16's classical evaluation; no neural-network
file is loaded, embedded or required. It does not expose Use NNUE/EvalFile.
UCI identifies it as Stockfish 16 Classical. No other chess logic is modified.

Upstream: https://github.com/official-stockfish/Stockfish/releases/tag/sf_16
Official release archive:
https://github.com/official-stockfish/Stockfish/releases/download/sf_16/stockfish-android-armv8.tar
SHA-256 of archive used:
`20cd4814b889180dbebce81f30cdaacd6a88bfa5fb8b4264d48196456dae1d18`.

Build dependency: official Android NDK r27d. On macOS mounted from
`https://dl.google.com/android/repository/android-ndk-r27d-darwin.dmg`,
published SHA1 `80f11292080fab4e869799f1d23caa88dcf3c709`.
Pass NDK's `toolchains/llvm/prebuilt/darwin-x86_64/bin` or the appropriate
host toolchain path to the script. It uses API 21 AArch64 PIE, and 16 KiB
segment alignment. Requires python3, make and an existing destination directory.

```sh
bash build.sh /path/stockfish-android-armv8.tar /path/ndk/llvm/bin \
    /path/libpico_stockfish_classic.so /path/stockfish16-classical-source.tar.gz
```

The optional source archive contains the full modified `src`, original GPLv3
license and authors, and this recipe. From that already modified `src` tree,
run with the same NDK commands on PATH:

```sh
make -j4 ARCH=armv8 COMP=ndk KERNEL=Linux OS=Android EXTRACXXFLAGS=-DNNUE_EMBEDDING_OFF \
    EXTRALDFLAGS=-Wl,-z,max-page-size=16384 all
llvm-strip stockfish
```

Do not use the original `make build` target here: it would download the
default NNUE file even though this build doesn't use it. If distributing the
APK, distribute the matching complete source archive with it.
