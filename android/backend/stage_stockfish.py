#!/usr/bin/env python3
"""Package the publisher's ARMv8 baseline Android executable for ProcessBuilder."""
import hashlib
from pathlib import Path
import stat
import struct
import tarfile
import tempfile
import urllib.request

URL = "https://github.com/official-stockfish/Stockfish/releases/download/sf_18/stockfish-android-armv8.tar"
SHA = "e2eca54b0e3189ec7de338133c2b34fa8f5cdec3d2473519b414a5cb6815e768"
PATH = Path(__file__).resolve().parents[1]
OUT = PATH / "app/src/main/jniLibs/arm64-v8a/libpico_stockfish.so"

def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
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
