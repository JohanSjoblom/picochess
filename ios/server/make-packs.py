#!/usr/bin/env python3
"""Turns the library of this home server into pack files that the app can load without a server.

    python3 make-packs.py <target folder> [Retro] [Modern] [Special] [Books] [Voices]

Without names all five are written. Copy the ZIP files to the iPad (Files app, USB stick) and
choose them on the start page under "Load packs from files on this device".
"""

import json, re, sys, zipfile  # noqa: E401
from pathlib import Path
import server

ALL = ("Retro", "Modern", "Special", "Books", "Voices")
target = Path(sys.argv[1]).expanduser()
wanted = [a.capitalize() for a in sys.argv[2:]] or list(ALL)
if set(wanted) - set(ALL):
    sys.exit("Known packs: " + ", ".join(ALL))
target.mkdir(parents=True, exist_ok=True)
catalog = json.loads((server.WWW / "engine-catalog.json").read_text())
family = lambda path: "/".join(path.split("/")[:2])
packs = {name: {} for name in ALL}  # pack -> name in ZIP -> file
owner = {}
for e in catalog:
    pack = {"retro": "Retro", "modern": "Modern"}.get(e["category"], "Special")
    if e.get("privatePreview"):
        owner.setdefault(pack, set()).add(family(e["worker"].removeprefix("private-preview/")))
    if e["kind"] == "python" and "/private-historic/" + e.get("pythonSource", "") in server.PRIVATE_PATHS:
        packs[pack]["historic/" + e["pythonSource"]] = server.PRIVATE_PATHS["/private-historic/" + e["pythonSource"]]
    if e["kind"] == "retro":
        for n in e["romArchives"]:
            packs["Retro"]["roms/" + n] = server.PRIVATE_PATHS["/private-mame/roms/" + n]
        n = e.get("artworkArchive")
        if n and "/private-mame/artwork/" + n in server.PRIVATE_PATHS:
            packs["Retro"]["artwork/" + n] = server.PRIVATE_PATHS["/private-mame/artwork/" + n]
# An engine may use files of its neighbour, for example ../maia3/chess.js. Both belong into the pack.
families = {family(p) for p in server.PRIVATE_PREVIEW}
uses = {}
for path in server.PRIVATE_PREVIEW:
    if path.startswith("engine/") and path.endswith((".js", ".mjs")):
        text = (server.PRIVATE_PREVIEW_ROOT / path).read_text(errors="ignore")
        uses.setdefault(family(path), set()).update(
            "engine/" + m
            for m in re.findall(r"(?:\.\./|private-preview/engine/)([A-Za-z0-9._-]+)/", text)
            if "engine/" + m in families
        )
for pack, mine in owner.items():
    todo = list(mine)
    while todo:
        for f in uses.get(todo.pop(), ()):
            if f not in mine:
                mine.add(f)
                todo.append(f)
used = set().union(*owner.values()) if owner else set()
for path in server.PRIVATE_PREVIEW:
    f = family(path)
    file = server.PRIVATE_PREVIEW_ROOT / path
    if path.startswith("narrator/"):
        packs["Voices"][path] = file
    elif path.startswith("retro-"):
        packs["Retro"][path] = file
    else:
        for pack in [p for p, s in owner.items() if f in s] or ["Special"]:
            packs[pack][path] = file
for dos_id, entry in server.DOS_MANIFEST.items():
    packs["Special"]["dos/" + dos_id + ".zip"] = server.DOS_ROOT / entry["file"]
for path, file in server.PRIVATE_PATHS.items():
    if path.startswith("/private-books/"):
        packs["Books"]["books/" + Path(path).name] = file
    elif path.startswith("/private-voices/"):
        packs["Voices"]["voices/" + Path(path).name] = file
    elif path.startswith("/private-battle/"):
        packs["Special"]["battle/" + Path(path).name] = file
    elif path.startswith("/private-pgn/"):
        # Safari plays MP3; the server keeps a converted copy.
        copy = server.compatible_pgn_cache(file) if "/audio/" in path and file.is_file() else None
        packs["Special"]["pgn/" + path.removeprefix("/private-pgn/")] = copy or file
index = server.BASE / "Private-PGN-Indexes"
if index.is_dir():
    for f in index.glob("*.json"):
        packs["Special"]["pgn/indexes/" + f.name] = f
STORED = {".zip", ".mp3", ".ogg", ".jpg", ".png", ".webp", ".gz", ".onnx"}
for pack in wanted:
    files = {n: f for n, f in packs[pack].items() if f.is_file()}
    missing = len(packs[pack]) - len(files)
    if not files:
        print(pack + ": nothing in the library")
        continue
    part = target / (pack + ".zip.part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=False) as z:
        for n, f in sorted(files.items()):
            z.write(f, pack + "/" + n, zipfile.ZIP_STORED if f.suffix.lower() in STORED else zipfile.ZIP_DEFLATED)
    part.replace(target / (pack + ".zip"))
    print(
        f'{pack}.zip: {len(files)} files, {(target/(pack+".zip")).stat().st_size/1e6:.0f} MB'  # noqa: E226
        + (f", {missing} missing files left out" if missing else "")
    )
