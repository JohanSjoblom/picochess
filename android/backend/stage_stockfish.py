#!/usr/bin/env python3
"""Package a Stockfish for ProcessBuilder, so that a build never lacks an engine.

A verified Stockfish 19 is used when it is already in place or named in
PICOCHESS_STOCKFISH19_BINARY. Otherwise the publisher's Stockfish 18 ARMv8
executable is downloaded and verified.
"""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import struct
import tarfile
import tempfile
import urllib.request

URL = "https://github.com/official-stockfish/Stockfish/releases/download/sf_18/stockfish-android-armv8.tar"
SHA = "e2eca54b0e3189ec7de338133c2b34fa8f5cdec3d2473519b414a5cb6815e768"
PATH = Path(__file__).resolve().parents[1]
OUT = PATH / "app/src/main/jniLibs/arm64-v8a/libpico_stockfish.so"

SF19_SHA = "310cbf62524ff89fa88d48b7721219c20fa39dd25572611ccef494eb59c42073"

def is_sf19(path):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == SF19_SHA

def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if is_sf19(OUT):
        print("Verified Stockfish 19 already in place")
        return
    supplied = os.environ.get("PICOCHESS_STOCKFISH19_BINARY")
    if supplied:
        if not is_sf19(Path(supplied)):
            raise SystemExit("PICOCHESS_STOCKFISH19_BINARY is not the verified Stockfish 19 build")
        candidate = OUT.with_suffix(".tmp")
        shutil.copyfile(supplied, candidate)
        candidate.chmod(0o755)
        candidate.replace(OUT)
        print("Verified Stockfish 19 packaged")
        return
    with tempfile.TemporaryFile() as temp:
        digest = hashlib.sha256()
        with urllib.request.urlopen(URL, timeout=30) as f:
            for chunk in iter(lambda: f.read(1048576), b""):
                digest.update(chunk)
                temp.write(chunk)
        if digest.hexdigest() != SHA:
            raise OSError("Stockfish archive changed or was truncated")
        temp.seek(0)
        with tarfile.open(fileobj=temp, mode="r:") as archive:
            binary, = [m for m in archive.getmembers() if m.isfile() and m.name.split("/")[-1] == "stockfish-android-armv8"]
            with archive.extractfile(binary) as packaged:
                data = packaged.read()
        if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", data, 18)[0] != 183:
            raise ValueError("Unexpected Stockfish ABI")
        candidate = OUT.with_suffix(".tmp")
        candidate.write_bytes(data)
        candidate.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        candidate.replace(OUT)
    print(f"Verified AArch64 Stockfish 18 from official SHA-256, {OUT.stat().st_size:,} bytes -> {OUT}")

if __name__ == "__main__":
    main()
