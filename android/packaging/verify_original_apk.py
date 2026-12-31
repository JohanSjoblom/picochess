"""Reject an incomplete APK, including AGP's silent .gz asset-name rewriting."""
from io import BytesIO
from pathlib import Path
import json
import hashlib
import re
import sys
import argparse
from narrator_optional import OptionalNarratorAudit,OptionalNarratorError
import tarfile
from zipfile import ZipFile
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('apk',type=Path)
parser.add_argument('--optional-narrator',action='store_true',help='Explicit rights-filtered build; all included banks must match exact hash inventory')
parser.add_argument('--narrator-hashes',type=Path,help='Local JSON inventory: narrator-assets paths mapped to SHA256')
args=parser.parse_args()
if args.narrator_hashes and not args.optional_narrator:parser.error('--narrator-hashes requires --optional-narrator')
try:optional=OptionalNarratorAudit(json.loads(args.narrator_hashes.read_text()) if args.narrator_hashes else None) if args.optional_narrator else None
except (OSError,ValueError) as exc:raise SystemExit(str(exc))
apk=args.apk
with ZipFile(apk) as z:
    names=set(z.namelist())
    for name in ("lib/arm64-v8a/libpico_stockfish.so","lib/arm64-v8a/libpico_stockfish_classic.so","lib/arm64-v8a/libpico_scid.so","lib/arm64-v8a/libpython3.11.so",
                 "assets/chaquopy/app.imy","assets/picochess-core.payload", "assets/stockfish16-classical-source.payload",
                 "lib/arm64-v8a/libMAME4droid.so","lib/arm64-v8a/libmame4droid-jni.so",
                 "assets/retro/mame-support.zip","assets/retro/launch-profiles.json","assets/retro/parent-roms.json","assets/retro/picochessbridge/artwork_board.lua"):
        if name not in names:raise SystemExit("Fehlt in der APK: "+name)
    retro=json.loads(z.read("assets/retro/launch-profiles.json"))
    if retro.get("schema")!=2 or retro.get("mame")!="0.289" or len(retro.get("profiles",{}))!=433:
        raise SystemExit("Vollständiger originaler Retro-Katalog fehlt.")
    def private_retro_path(name):
        return bool({"roms", "artwork", "artworks"} & set(name.lower().split("/")))
    if any(private_retro_path(n) for n in names):
        raise SystemExit("ROM- oder Artwork-Verzeichnis darf nicht in der APK liegen.")
    with ZipFile(BytesIO(z.read("assets/retro/mame-support.zip"))) as support:
        if any(private_retro_path(n) for n in support.namelist()):
            raise SystemExit("ROMs oder Artworks im eingebetteten MAME-Paket.")
    with ZipFile(BytesIO(z.read("assets/chaquopy/app.imy"))) as code:
        for module in ("android_certabo_board", "android_millennium_board", "android_narrator", "android_pgn", "android_pgn_assets", "android_pgn_audio_sync"):
            if not any(n in code.namelist() for n in (module+".py", module+".pyc")):
                raise SystemExit("Android-Brettadapter fehlt in der APK: "+module)
    if z.testzip():raise SystemExit("APK/ZIP CRC stimmt nicht.")
    with z.open("assets/picochess-core.payload") as f, tarfile.open(fileobj=f,mode="r|gz") as t:
        wanted={"picochess.py","server.py","web/picoweb/templates/clock.html",
                "web/picoweb/static/js/app.js","talker/voices/voices.ini",
                "books/h-varied.bin","obooksrv/opening.data","GAMES-SOURCE.txt",
                "piconarrator.py","narrator_opening.py","narrator_board_motifs.py","commentator_bank.py","commentator_audio.py",
                "gamesdb/get_games.tcl","gamesdb/pico_android_games.tcl","gamesdb/tcl8.6/init.tcl",
                "gamesdb/games.sg4","gamesdb/games.si4","gamesdb/games.sn4"}
        commit=None
        book_sizes={}
        catalog=None
        source=None
        narrator_files={}
        narrator_banks={}
        voice_packs=False
        for m in t:
            if optional is not None and (m.name=="narrator-assets" or m.name.startswith("narrator-assets/")):
                try:optional.add(m,t)
                except OptionalNarratorError as exc:raise SystemExit(str(exc))
                continue
            if m.name.startswith("narrator-assets/"):
                parts=m.name.split("/")
                # Optional packs from stage_core.py --voice-packs.
                if parts[1]=="commentators" or parts[1:]==["nicole-clips","dialogue-manifest.json"]:
                    if (".." in parts or m.name in narrator_files or not m.isfile() or
                        not m.name.endswith((".ogg",".mp3",".json")) or not 1<=m.size<=2_000_000):
                        raise SystemExit("Ungültiger Eintrag im Stimmenpaket: "+m.name)
                    voice_packs=True
                    continue
                if (len(parts)!=3 or parts[1] not in ("nicole-clips","clips") or
                    m.name in narrator_files or not m.isfile() or not 1<=m.size<=1_000_000):
                    raise SystemExit("Ungültiger Narrator-Archiveintrag: "+m.name)
                body=t.extractfile(m).read()
                if parts[-1]=="manifest.json":
                    if parts[1] in narrator_banks:
                        raise SystemExit("Doppelter Narrator-Index: "+parts[1])
                    narrator_banks[parts[1]]=json.loads(body)
                elif parts[-1].endswith(".ogg") and body.startswith(b"OggS"):
                    narrator_files[m.name]=hashlib.sha256(body).hexdigest()
                else:
                    raise SystemExit("Nur fertige OGGs und der Index gehören in den Narrator-Payload.")
            if private_retro_path(m.name):
                raise SystemExit("ROM- oder Artwork-Verzeichnis im PicoChess-Kernpaket: "+m.name)
            wanted.discard(m.name)
            if m.name=="UPSTREAM-COMMIT.txt":commit=t.extractfile(m).read().decode().strip()
            if m.name=="BOOKS-SOURCE.txt":source=t.extractfile(m).read().decode().strip()
            if m.name=="books/books.ini":catalog=t.extractfile(m).read().decode("utf-8-sig")
            if m.name.startswith("books/") and m.name.endswith(".bin"):
                name=m.name.removeprefix("books/")
                if name in book_sizes or not m.isfile():
                    raise SystemExit("Ungültiger oder doppelter Bucheintrag: "+name)
                book_sizes[name]=m.size
        if optional is not None:
            try:print("Optional Narrator:",optional.finish(),"declared Ogg clips verified")
            except OptionalNarratorError as exc:raise SystemExit(str(exc))
        else:
            if set(narrator_banks)!={"nicole-clips","clips"}:
                raise SystemExit("Narrator-Indizes fehlen.")
            if not set(narrator_banks["clips"])<=set(narrator_banks["nicole-clips"]):
                raise SystemExit("Narrator-Motivlisten stimmen nicht überein.")
            narrator_expected={f"narrator-assets/{voice}/{row['file']}"
                               for voice,bank in narrator_banks.items()
                               for rows in bank.values() for row in rows}
            missing=narrator_expected-narrator_files.keys()
            surplus=narrator_files.keys()-narrator_expected
            if missing or (surplus and not voice_packs) or len(narrator_expected)<400:
                raise SystemExit("Narrator-Clips stimmen nicht mit den Indizes überein.")
        if wanted or not commit:raise SystemExit("Ungültiges Originalarchiv: "+str(wanted))
        names=set(re.findall(r"^\[([^\[\]\n]+)\]\s*$", catalog or "", re.M))
        if (not source or len(book_sizes)<2 or names!=book_sizes.keys()
                or book_sizes.get("a-nobook.bin")!=0
                or any(not size or size%16 for name,size in book_sizes.items() if name!="a-nobook.bin")):
            raise SystemExit("Offizielles Eröffnungsbücher-Paket fehlt oder ist unvollständig.")
    print("Original-PicoChess",commit,"| ARM64 CPython + Stockfish |",len(book_sizes)-1,"opening books |",apk.name)
