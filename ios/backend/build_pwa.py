#!/usr/bin/env python3
"""Build the PicoChess web app for iPad from this repository.

The PicoChess core, web client files, standard voice and Stockfish Lite come
from the repository. The iPad engine-level shortcut is applied to clock.html. Only ios/app, ios/retro-runtime and
ios/packaging are iPad-specific. Patches must apply cleanly or the build stops.

Third-party runtime files are not in the repository. Pass a folder with them
as --inputs; see "Build inputs" in ios/README.md.
"""

import argparse, hashlib, io, json, re, shutil, subprocess, sys, tempfile, zipfile  # noqa: E401, F401
from pathlib import Path
from core_fixes import FIXES, patch_core
from engine_level_shortcut import patch_clock
from pwa_inputs import verify_inputs, verify_selected, verify_startup_refs

IOS = Path(__file__).resolve().parent.parent
REPO = IOS.parent
CORE = [l for l in (IOS / "backend/core-files.txt").read_text().splitlines() if l]  # noqa: E741
PATCHED = ("mainloop.py", "picotalker.py", "picotutor.py")
SETTINGS = "web/picoweb/templates/settings.html"
APP_JS = "web/picoweb/static/js/app.js"
INPUTS = ("pyodide", "python-chess.zip", "dependencies.zip")
STAMP = (2026, 1, 1, 0, 0, 0)


def archive(path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name, STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)


def patched_core(work):
    for name in (*PATCHED, SETTINGS, APP_JS):
        target = work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, target)
    subprocess.run(
        ["patch", "-p1", "--fuzz=0", "-s", "-d", str(work), "-i", str(IOS / "packaging/narrator/core.patch")],
        check=True,
    )
    for name in ("mainloop.py", APP_JS):
        (work / name).write_text(patch_core(name, (work / name).read_text()))


def core_file(name):
    data = (REPO / name).read_bytes()
    return patch_core(name, data.decode()).encode() if name in FIXES else data


def voice(work, ffmpeg):
    source = REPO / "talker/voices/en/christina"
    clips = sorted(source.glob("*.ogg"))
    if not clips:
        sys.exit("Standard voice en/christina is missing in the repository")
    if not ffmpeg:
        sys.exit("ffmpeg is required: Safari needs MP3 copies of the standard voice")
    ogg, mp3 = [], []
    for clip in clips:
        out = work / (clip.stem + ".mp3")
        subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(clip), "-codec:a", "libmp3lame", "-q:a", "4", str(out)],
            check=True,
        )
        base = "talker/voices/en/christina/"
        ogg.append((base + clip.name, clip.read_bytes()))
        mp3.append((base + out.name, out.read_bytes()))
    return ogg, mp3


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--input-manifest", type=Path, required=True, help="Reviewed exact runtime/engine input and dependency closure pins")
    p.add_argument("--engines", type=Path, help="Optional folder with self-built WebAssembly engines")
    p.add_argument(
        "--with-library",
        action="store_true",
        help="Keep catalogue entries whose files come from the home server library",
    )
    p.add_argument("--output", type=Path, default=IOS / "dist")
    p.add_argument("--ffmpeg", default=shutil.which("ffmpeg"))
    a = p.parse_args()
    missing = [n for n in INPUTS if not (a.inputs / n).exists()]
    if missing:
        sys.exit("Missing build inputs: " + ", ".join(missing))
    input_manifest = verify_inputs(a.inputs,a.engines,json.loads(a.input_manifest.read_text()))
    www = a.output / "www"
    if www.exists():
        sys.exit(f"{www} already exists; choose a new --output")
    shutil.copytree(IOS / "app", www)
    shutil.copytree(IOS / "retro-runtime", www / "retro-runtime")
    for name in INPUTS:
        src = a.inputs / name
        (shutil.copytree if src.is_dir() else shutil.copyfile)(src, www / name)
    # The ZIP library and the optional emulator belong to the DOS package.
    for rel in input_manifest["startup_assets"]:
        dst=www/"packages/dos/runtime"/rel.removeprefix("dos-runtime/")
        dst.parent.mkdir(parents=True,exist_ok=True)
        if dst.exists():
            if dst.read_bytes()!=(a.inputs/rel).read_bytes():sys.exit("Conflicting pinned startup runtime: "+rel)
        else:shutil.copyfile(a.inputs/rel,dst)
    shutil.copytree(REPO / "web/picoweb/static", www / "static")
    engine = www / "engine"
    engine.mkdir(exist_ok=True)
    if a.engines:
        shutil.copytree(a.engines, engine, dirs_exist_ok=True)
    for name in ("stockfish.js", "stockfish.wasm"):
        shutil.copyfile(REPO / "web/picoweb/static/js" / name, engine / name)
    shutil.copyfile(REPO / "LICENSE", www / "LICENSE")

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        patched_core(work)
        archive(www / "upstream-core.zip", [(n, core_file(n)) for n in CORE])
        archive(
            www / "templates.zip",
            [
                (
                    str(f.relative_to(REPO)),
                    patch_clock(f.read_text()).encode() if f.name == "clock.html" else f.read_bytes(),
                )
                for f in sorted((REPO / "web/picoweb/templates").glob("*.html"))
            ],
        )
        modules = sorted((IOS / "packaging/narrator").glob("*.py"))
        archive(
            www / "narrator-overlay.zip",
            [(m.name, m.read_bytes()) for m in modules] + [(n, (work / n).read_bytes()) for n in PATCHED],
        )
        archive(www / "narrator-template.zip", [(SETTINGS, (work / SETTINGS).read_bytes())])
        shutil.copyfile(work / APP_JS, www / "static/js/app.js")
        ogg, mp3 = voice(work, a.ffmpeg)
        archive(www / "christina-original.zip", ogg)
        archive(www / "christina-compatible.zip", mp3)

    def engine_asset(path):
        return isinstance(path, str) and path.startswith("engine/") and ".." not in Path(path).parts and (www / path).resolve().is_relative_to((www / "engine").resolve()) and (www / path).is_file()

    catalog = []
    for e in json.loads((www / "engine-catalog.json").read_text()):
        fallback = e.get("buildFallback")
        if isinstance(fallback, dict) and not engine_asset(e["worker"]):
            if set(fallback) != {"worker", "name", "large", "medium", "small"} or not engine_asset(fallback["worker"]):
                sys.exit("Invalid required engine fallback")
            e.update(fallback)
        optional = e.get("omitWhenFallbackWorkerPresent")
        if optional and not engine_asset(optional):
            continue  # duplicate fallback engine; already provided by common default
        if e.get("buildAlwaysRequired") and not engine_asset(e["worker"]):
            sys.exit("Required packaged engine unavailable")
        # Optional engines appear in the menu only when their files were supplied.
        if a.with_library:
            catalog.append(e)
            continue
        if e.get("engineInView"):
            # The engine lives in its own view; it needs the optional emulator.
            if not (www / "packages/dos/runtime/wdosbox.wasm").is_file():
                continue
        elif e["kind"] == "wasm" and not engine_asset(e["worker"]):
            continue
        if e["kind"] == "retro" and not (www / "retro-runtime/mmchess.js").is_file():
            continue
        if e["kind"] == "python" and e.get("id") != "pgn_engine":
            continue  # optional historical engines come from the home server
        catalog.append(e)
    verify_selected(www,catalog,input_manifest,a.with_library)
    (www / "engine-catalog.json").write_text(json.dumps(catalog, ensure_ascii=False))

    files = sorted(str(f.relative_to(www)) for f in www.rglob("*") if f.is_file())
    # The service worker cannot check itself or the version file used for updates.
    cached = [f for f in files if f not in ("sw.js", "sw-config.js", "version.json")]
    verify_startup_refs(www,cached)
    hashes = {"/" + f: hashlib.sha256((www / f).read_bytes()).hexdigest() for f in cached}
    version = json.loads((www / "version.json").read_text())["version"]
    sw = (www / "sw-config.js").read_text()
    for key, value in {"@FILES@": ["/" + f for f in cached], "@HASHES@": hashes}.items():
        if sw.count(key) != 1:
            sys.exit(f"sw-config.js placeholder {key} not found")
        sw = sw.replace(key, json.dumps(value))
    if f"const VERSION = '{version}'" not in sw or f'content="{version}"' not in (www / "index.html").read_text():
        sys.exit("Version differs between version.json, index.html and sw-config.js")
    (www / "sw-config.js").write_text(sw)
    (a.output / "public-assets.json").write_text(json.dumps(files, indent=1))
    size = sum(f.stat().st_size for f in www.rglob("*") if f.is_file())
    print(f"PicoChess {version} for iPad: {len(files)} files, {size / 1e6:.0f} MB, {len(catalog)} engines -> {www}")


if __name__ == "__main__":
    main()
