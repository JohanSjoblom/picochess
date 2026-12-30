"""Stage only the two pinned native libraries, never MAME's app, ROMs or art."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
pin = json.loads((root / "packaging/mame-native-pin.json").read_text())
folder = root / "Aktuelle MAME-Installation"
candidate = None
for apk in folder.glob("*.apk"):
    h = sha256()
    with apk.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    if h.hexdigest() == pin["sha256"]:
        candidate = apk
        break
if candidate is None:
    raise SystemExit(f"Geprüfte MAME4droid-APK {pin['version']} fehlt im Ordner {folder.name}. Ungeprüfte APKs werden nicht übernommen.")
destination = root / "app/src/main/jniLibs/arm64-v8a"
destination.mkdir(parents=True, exist_ok=True)
with ZipFile(candidate) as apk:
    for name in ("libMAME4droid.so", "libmame4droid-jni.so"):
        item = apk.getinfo("lib/arm64-v8a/" + name)
        if not 8192 <= item.file_size <= 600_000_000:
            raise SystemExit("Unerwartete Größe der MAME-Bibliothek")
        with apk.open(item) as src:
            elf = src.read(20)
            if elf[:6] != b"\x7fELF\x02\x01" or int.from_bytes(elf[18:20], "little") != 183:
                raise SystemExit("Die APK enthält keine gültige ARM64-MAME-Bibliothek")
            tmp = tempfile.NamedTemporaryFile(dir=destination, delete=False)
            try:
                with tmp:
                    tmp.write(elf)
                    shutil.copyfileobj(src, tmp, 1048576)
                Path(tmp.name).replace(destination / name)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
# Only first-party support resources, not artwork, sample packs or ROMs.
asset = root / "app/src/main/assets/retro/mame-support.zip"
allowed = {"ini", "hash", "language", "ctrlr", "shaders", "folders"}
loose = {"COPYING", "shaders.cfg", "ui.ini.bak", "uismall.bdf", "unifont.bdc", "unifont.bdf"}
with ZipFile(candidate) as apk, ZipFile(BytesIO(apk.read("res/raw/files.zip"))) as donor:
    tmp = tempfile.NamedTemporaryFile(dir=asset.parent, delete=False)
    tmp.close()
    try:
        with ZipFile(tmp.name, "w", compression=ZIP_DEFLATED) as out:
            out.writestr("DONOR.pin", pin["sha256"])
            for item in donor.infolist():
                parts = item.filename.split("/")
                if item.is_dir() or any(x in (".", "..", "") for x in parts):
                    continue
                if parts[0] not in allowed and item.filename not in loose:
                    continue
                if item.file_size <= 16_000_000:
                    out.writestr(item.filename, donor.read(item))
        Path(tmp.name).replace(asset)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
print("Pinned Android ARM64 MAME4droid", pin["version"])
