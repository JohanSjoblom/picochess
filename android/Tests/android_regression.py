#!/usr/bin/env python3
"""PicoChess Android regression gate and read-only device smoke test (no install)."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
JAVAROOT = ROOT / "app/src/main/java/de/molli/picochess/original"
PERSISTENT_SDK = Path.home() / "Library/Android/picochess-buildtools/sdk"
SDK = Path(os.environ.get("ANDROID_HOME", str(PERSISTENT_SDK if PERSISTENT_SDK.is_dir() else Path("/tmp/molli-pico-android-buildtools/sdk"))))
PAYLOAD = Path(os.environ.get("PICOCHESS_TEST_CORE_PAYLOAD", ROOT / "app/src/main/assets/picochess-core.payload"))
SDK_FALLBACK = Path("/tmp/molli-pico-android-buildtools/sdk")
PKG = "de.molli.picochess.original"
VERSION_RE = re.compile(r"^PicoChess-Original-Android-(\d+)\.(\d+)\.(\d+).+\.apk$")
MANUAL = (
    "Chessnut Go (BLE): echter Zug, LED für den Gegenzug, Trennen und Wiederverbinden.",
    "DGT (Bluetooth Classic; USB nur mit unterstütztem Gerät/Build): echte Stellung und Zugübermittlung, Trennen und Wiederverbinden.",
    "Millennium / Certabo: unterstütztes Modell und Verbindungsart notieren; koppeln, Stellung/Zug empfangen und Wiederverbindung prüfen.",
    "OEX: einen bekannten importierten Gegner mit gespeichertem Level auswählen und Gegenzug prüfen.",
    "Retro am Gerät: Boris mit Artwork starten, Hinweis ggf. bestätigen, auf UCI-Bereitschaft warten und Artwork → PicoChess → Artwork prüfen.",
    "Retro am Gerät: Nach einigen Zügen auf einem verbundenen Brett eine MAME-Engine wählen und die Figuren stehen lassen. Set Pieces muss in der PicoChess-Uhr erscheinen und nach Aufbau der Startstellung verschwinden.",
    "Retro am Gerät: Im SELBEN PicoChess-Prozess Boris → Stockfish → Boris wechseln und jedes Mal eine bereite Engine prüfen. Ein einmaliger Kaltstart reicht nicht.",
    "Retro am Gerät: Bei ausgeschaltetem Artwork Boris starten und einen Gegenzug prüfen; zusätzlich ein anderes verfügbares ROM testen. Nicht als bestanden melden, wenn nur die Ordner erkannt werden.",
    "Android-Lebenszyklus: echte Partie und laufende Uhr, Wechsel zu Home/anderer App, Standby/Aufwecken; Prozess-IDs und FEN unverändert, Uhr pausiert, E-Board verbunden. Tests/session-pause-device.py. Danach Artwork-Wechsel und bewusstes Beenden/Wegwischen prüfen.",
    "Sprachausgabe/Tutor: Aufnahme und Tastentöne tatsächlich hören; Variante/Kommentar eines bekannten Fehlzugs prüfen.",
)

class Skip(Exception):
    pass

class Report:
    def __init__(self):
        self.rows = []
        self.metadata = {}
    def run(self, name, test):
        start = time.monotonic()
        try:
            detail = test() or ""
            status = "OK"
        except Skip as exc:
            detail, status = str(exc), "NICHT GEPRÜFT"
        except Exception as exc:
            detail, status = str(exc), "FEHLER"
        elapsed = round(time.monotonic() - start, 2)
        print(f"[{status}] {name} ({elapsed}s)" + (f": {detail}" if detail else ""), flush=True)
        self.rows.append(dict(test=name, status=status, seconds=elapsed, detail=detail))
    def write(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        report = {"utc":datetime.now(timezone.utc).isoformat(), "scope":self.metadata,
                  "checks":self.rows, "manual_checks_not_covered":MANUAL}
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def tool(name, fallbacks=()):
    for p in (shutil.which(name), *fallbacks):
        if p and os.access(p, os.X_OK):
            return str(p)
    raise RuntimeError(f"{name} nicht gefunden")

def run(*argv, timeout=30, env=None):
    result = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True, timeout=timeout, env=env)
    if result.returncode:
        raise RuntimeError((result.stdout + result.stderr).strip()[-3200:] or f"Exit {result.returncode}")
    return result.stdout.strip()

def python_fixtures():
    # Certabo uses the real upstream driver. Import it from the pinned staged
    # payload, never the independent Mac checkout or an installed Python module.
    with tempfile.TemporaryDirectory(prefix="pico-android-upstream-tests-") as tmp:
        dest=Path(tmp)
        with tarfile.open(PAYLOAD, mode="r|gz") as payload:
            for member in payload:
                parts=PurePosixPath(member.name)
                if not member.isfile() or parts.suffix!=".py":
                    continue
                if parts.is_absolute() or ".." in parts.parts or member.size>4_000_000:
                    raise RuntimeError("Unerwartete Python-Datei im PicoChess-Quellpaket")
                name=dest.joinpath(*parts.parts)
                name.parent.mkdir(parents=True,exist_ok=True)
                with payload.extractfile(member) as f:
                    name.write_bytes(f.read())
        report_path=dest/"eboard/certabo/protocol.py"
        if not report_path.is_file():
            raise RuntimeError("Gepinnter Certabo-Originaltreiber fehlt im Quellpaket; Build vorbereiten.")
        env={**os.environ,"PYTHONPATH":tmp}
        result = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover",
                                 "-s", "Tests", "-p", "test_android_*.py"], cwd=ROOT,env=env,
                                text=True, capture_output=True, timeout=75, check=False)
    out = result.stdout + result.stderr
    count = re.search(r"Ran ([1-9]\d*) tests?", out)
    if result.returncode or not count:
        raise RuntimeError(out[-3200:])
    skipped=re.search(r"skipped=(\d+)",out)
    return f"{count.group(1)} Tests" + (f", davon {skipped.group(1)} übersprungen" if skipped else "")

def java_fixtures(report):
    probes = {"ChessnutLedProbe":"ChessnutWire", "DgtWireProbe":"DgtWire",
              "EngineRevisionProbe":"EngineRevision", "SessionLeaseProbe":"SessionLease",
              "AndroidIndependentReviewProbe":"VendorTransactionGate"}
    for fixture in sorted((ROOT/"Tests").glob("*Probe.java")):
        if fixture.stem not in probes:
            probes[fixture.stem] = fixture.stem.removesuffix("Probe")
    jab = Path(os.environ.get("JAVA_HOME", "/Library/Java/JavaVirtualMachines/jdk-20.jdk/Contents/Home"))/"bin"
    with tempfile.TemporaryDirectory(prefix="pico-android-probes-") as tmp:
        for probe, source in probes.items():
            def work():
                javac, java = (tool(k, (jab/k,)) for k in ("javac", "java"))
                dependencies=[str(JAVAROOT/"EngineRevision.java")] if probe=="ViewerCapabilitiesProbe" else []
                if probe=="AndroidIndependentReviewProbe":
                    dependencies=[str(JAVAROOT/name) for name in ("RetroScratch.java","BoundedArchiveCopy.java","VerifiedPayloadCache.java")]
                run(javac, "-d", tmp, str(JAVAROOT / f"{source}.java"), *dependencies,
                    str(ROOT / "Tests" / f"{probe}.java"), timeout=35)
                return run(java, "-cp", tmp, f"{PKG}.{probe}")
            report.run(probe, work)

def installed_apk():
    versions = [(tuple(map(int,m.groups())), p) for p in (ROOT/"Testbuilds").glob("*.apk")
                if (m:=VERSION_RE.fullmatch(p.name))]
    if not versions:
        raise RuntimeError("Keine gebaute PicoChess-APK unter Testbuilds; --apk PFAD angeben")
    top = max(x[0] for x in versions)
    candidates = [p for v,p in versions if v==top]
    if len(candidates) != 1:
        raise RuntimeError("Mehrere APKs der neuesten Versionsnummer; --apk PFAD angeben")
    return candidates[0]

def check_apk(report, path, optional_narrator=False, narrator_hashes=None):
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    report.metadata["apk"] = {"name":path.name, "sha256":digest}
    get_bins = lambda name: tuple(sorted(SDK.glob(f"build-tools/*/{name}"), reverse=True))+tuple(sorted(SDK_FALLBACK.glob(f"build-tools/*/{name}"), reverse=True))
    apksigner = tool("apksigner", get_bins("apksigner"))
    aapt = tool("aapt", get_bins("aapt"))
    run(apksigner, "verify", str(path), timeout=45)
    manifest = run(aapt, "dump", "badging", str(path), timeout=25).splitlines()[0]
    if not manifest.startswith(f"package: name='{PKG}' "):
        raise RuntimeError(f"Unerwartete Paketkennung in {path.name}")
    report.metadata["apk"]["manifest_version"] = re.search(r"versionName='([^']+)'",manifest).group(1)
    if tuple(map(int,report.metadata["apk"]["manifest_version"].split("-")[0].split("."))) >= (0,1,131):
        tree = run(aapt,"dump","xmltree",str(path),"AndroidManifest.xml",timeout=25)
        activity = tree.split('A: android:name(0x01010003)="de.molli.picochess.original.MainActivity"',1)
        if len(activity)!=2:
            activity = tree.split('A: android:name(0x01010003)=".MainActivity"',1)
        match = re.search(r"android:configChanges[^\n]*?0x([0-9a-f]+)$",activity[1].split("E: intent-filter",1)[0],re.M) if len(activity)==2 else None
        if not match or not int(match.group(1),16)&8:
            raise RuntimeError("Touchscreen-Konfigurationswechsel muss MainActivity erhalten")
    args=[str(path)]
    if optional_narrator:args.append("--optional-narrator")
    if narrator_hashes:args.extend(["--narrator-hashes",str(narrator_hashes.resolve())])
    original = run(sys.executable, "-B", str(ROOT/"packaging/verify_original_apk.py"), *args, timeout=90)
    with ZipFile(path) as f:
        names = set(f.namelist())
    for name in ("lib/arm64-v8a/libMAME4droid.so","lib/arm64-v8a/libmame4droid-jni.so",
                 "assets/retro/mame-support.zip","assets/retro/picochessbridge/artwork_board.lua"):
        if name not in names:
            raise RuntimeError(f"Retro-Bestandteil fehlt: {name}")
    bundled = [n for n in names if re.search(r"/(?:roms|artwork)/", n, re.I) and not n.endswith("/")]
    if bundled:
        raise RuntimeError(f"Unerwartete ROM-/Artwork-Pfade in der APK: {', '.join(bundled[:3])}")
    return original + " · Signatur und Retro-Assets OK, keine ROM-/Artwork-Pfade"

class Device:
    def __init__(self, wanted):
        adb = tool("adb", (SDK/"platform-tools/adb",SDK_FALLBACK/"platform-tools/adb"))
        online = [s.split()[0] for s in run(adb, "devices").splitlines()[1:] if s.split()[1:]==["device"]]
        if wanted == "auto":
            if len(online) != 1:
                raise RuntimeError(f"{len(online)} berechtigte Geräte. adb devices prüfen und --device SERIENNUMMER wählen.")
            wanted = online[0]
        if wanted not in online:
            raise RuntimeError("Gewähltes Android-Gerät nicht erreichbar oder nicht autorisiert.")
        self.args = (adb, "-s", wanted)
        self.model = self.adb("shell","getprop","ro.product.model")
        d = self.adb("shell", "dumpsys", "package", PKG)
        match = re.search(r"\bversionName=(.+)", d)
        if not match:
            raise RuntimeError("PicoChess ist auf dem Gerät nicht installiert.")
        self.version = match.group(1).strip()
    def adb(self, *args, timeout=12):
        return run(*self.args, *args, timeout=timeout)
    def forward(self):
        stop = time.monotonic()+26
        while time.monotonic()<stop:
            pids = re.findall(r"^\d+(?=\s|$)", self.adb("shell", f"pidof {PKG} || true"))
            for pid in pids:
                local = self.adb("forward","tcp:0","localabstract:webview_devtools_remote_"+pid)
                try:
                    with urlopen(f"http://127.0.0.1:{local}/json/list",timeout=1.5) as f:
                        targets=json.load(f)
                    for target in targets:
                        url=target.get("url","")
                        if re.fullmatch(r"https?://(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/.*)?",url) and target.get("type") == "page":
                            return local, target["webSocketDebuggerUrl"]
                except (OSError,ValueError):
                    pass
                self.adb("forward","--remove","tcp:"+local)
            time.sleep(.65)
        raise RuntimeError("Keine laufende lokale PicoChess-WebView. App öffnen/entsperren; Testbuild mit aktivem WebView-Debugging nötig.")

JS = r'''(async () => {
    const FEN="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
    const get=async (path,params={})=>{
        try{
            const r=await fetch(path+"?"+new URLSearchParams(params),{
                cache:"no-store",signal:(()=>{const c=new AbortController();setTimeout(()=>c.abort(),9000);return c.signal;})()});
            return {status:r.status,data:r.ok ? await r.json() : null};
        }catch(e){return {status:0,error:e.name};}
    };
    const [info,engines,clock,book,games,oex,retro]=await Promise.all([
      get("/info",{action:"get_system_info"}),
      get("/info",{action:"get_engines"}),
      get("/info",{action:"get_clock_state"}),
      get("/book",{action:"get_book_list"}),
      get("/android/games/query",{action:"get_games",fen:FEN}),
      get("/android/oex"),get("/android/retro"),
    ]);
    const visible=(sel)=>{
        const e=document.querySelector(sel);
        if(!e)return false;
        const r=e.getBoundingClientRect();
        return r.height>1 && r.width>1 && getComputedStyle(e).visibility==="visible";
    };
    const status=(r)=>r.status;
    return {
      board:visible("#board"),clock:visible("#DGTClockText"),footer:visible("#pico-footer"),
      android:navigator.userAgent.includes("PicoChessAndroid/"),
      info:{status:status(info), version:info.data?.version, engine:info.data?.engine_name, active:info.data?.game_started},
      engines:{status:status(engines),stockfish:/stockfish/i.test(JSON.stringify(engines.data))},
      clockState:{status:status(clock),keys:clock.data && Object.keys(clock.data).length},
      books:{status:status(book),count:Array.isArray(book.data)?book.data.length:Array.isArray(book.data?.books)?book.data.books.length:Array.isArray(book.data?.data)?book.data.data.length:null},
      games:{status:status(games),count:games.data?.data?.length,valid:Array.isArray(games.data?.data)&&games.data.data.every(
          g=>["white","black","result","event","pgn"].every(k=>typeof g[k]==="string"))},
      oex:{status:status(oex),count:oex.data?.engines?.length,valid:oex.data?.ok===true},
      retro:{status:status(retro),state:retro.data?.status,count:retro.data?.count,
             ready:retro.data?.ok===true},
    };
})()'''

async def evaluate(wsurl):
    from tornado.websocket import websocket_connect
    async with asyncio.timeout(18):
        ws = await websocket_connect(wsurl)
        try:
            await ws.write_message(json.dumps({"id":1,"method":"Runtime.evaluate",
                 "params":{"expression":JS,"returnByValue":True,"awaitPromise":True}}))
            while msg := await ws.read_message():
                m=json.loads(msg)
                if m.get("id") != 1: continue
                res=m.get("result",{})
                if "exceptionDetails" in res:
                    raise RuntimeError(res["exceptionDetails"].get("exception",{}).get("description","WebView-Abfrage fehlgeschlagen"))
                return res["result"]["value"]
        finally:
            ws.close()
    raise RuntimeError("WebView lieferte kein Ergebnis.")

def need(ok, detail, failure):
    if not ok:
        raise RuntimeError(failure)
    return detail

def live(report, serial, launch):
    dev = Device(serial)
    report.metadata["device"] = {"model":dev.model, "version":dev.version, "apk_installed_by_suite":False}
    print(f"Gerät: {dev.model}, installierte App {dev.version}", flush=True)
    if launch:
        dev.adb("shell","input","keyevent","KEYCODE_WAKEUP")
        dev.adb("shell","am","start","-W","-n",f"{PKG}/.MainActivity")
    loc, url = dev.forward()
    try:
        data = asyncio.run(evaluate(url))
    finally:
        dev.adb("forward","--remove","tcp:"+loc)
    info = data["info"]
    report.run("WebView: Brett, Uhr und Status sichtbar",
               lambda: need(data["board"] and data["clock"] and data["footer"] and data["android"],
                            f"PicoChess {info.get('version','?')}", f"Unvollständige Oberfläche: {data}"))
    report.run("Aktive Engine und eingebauter Stockfish im Katalog",
               lambda: need(info["status"]==200 and info.get("engine") and data["engines"]["stockfish"],
                            f"aktiv: {info.get('engine','?')} (kein Suchlauf)", f"Engine-Status/Katalog fehlerhaft: {info}, {data['engines']}"))
    clock=data["clockState"]
    report.run("Uhr liefert Zustand",
               lambda: need(clock["status"]==200 and clock["keys"], "Uhrenzustand abrufbar", f"Uhrenzustand fehlerhaft: {clock}"))
    book=data["books"]
    report.run("Eröffnungsbuchkatalog",
               lambda: need(book["status"]==200 and isinstance(book.get("count"),int) and book["count"]>1,
                            f"{book.get('count')} Einträge", f"Buchkatalog fehlt: {book}"))
    g=data["games"]
    report.run("Games-Datenbank: Partie-Treffer der Startstellung",
               lambda: need(g["status"]==200 and g["valid"] and 1<=g["count"]<=50,
                            f"{g.get('count')} Treffer", f"Keine verwertbaren Partiedaten: {g}"))
    o=data["oex"]
    report.run("OEX: installierte Pakete abfragen",
               lambda: need(o["status"]==200 and o["valid"] and isinstance(o.get("count"),int),
                            f"{o.get('count')} Einträge (kein Import oder Start)", f"OEX-Abfrage ungültig: {o}"))
    r=data["retro"]
    report.run("Retro: Ordner-/Katalogstatus abfragen",
               lambda: need(r["status"]==200 and r["ready"] and isinstance(r.get("state"),str),
                            f"{r.get('state')}; {r.get('count',0)} Einträge (kein ROM-/Artwork-Start)", f"Retro-Abfrage ungültig: {r}"))

BROWSER_MODES = {
    "eboards":"PICO_VERIFY_ANDROID_EBOARDS",
    "toolbar":"PICO_VERIFY_ANDROID_TOOLBAR",
    "portrait":"PICO_VERIFY_ANDROID_VIEWPORT",
    "dgt":"PICO_VERIFY_ANDROID_DGT",
    "go":"PICO_VERIFY_ANDROID_GO",
    "oex":None,
    "oex-stall":"PICO_VERIFY_OEX_STALL",
    "oex-preset-errors":"PICO_VERIFY_PRESET_ERRORS",
    "core-cache-repair":"PICO_VERIFY_CORE_CACHE_REPAIR",
    "retro":"PICO_VERIFY_RETRO",
    "retro-lift":"PICO_VERIFY_RETRO_LIFT",
    "retro-start":"PICO_VERIFY_RETRO_START",
    "retro-boot-audio":"PICO_VERIFY_RETRO_BOOT_AUDIO",
    "retro-boot-failure":"PICO_VERIFY_RETRO_BOOT_FAILURE",
    "level":"PICO_VERIFY_CUSTOM",
    "select-popup":"PICO_VERIFY_ANDROID_SELECT_POPUP",
    "session-pause":"PICO_VERIFY_SESSION_PAUSE",
    "session-pause-evo":"PICO_VERIFY_SESSION_PAUSE_EVO",
    "session-pause-retro":"PICO_VERIFY_RETRO_LIFT,PICO_VERIFY_SESSION_PAUSE_RETRO",
    "session-pause-oex":"PICO_VERIFY_SESSION_PAUSE_OEX",
}

def browser_fixtures(report, mode):
    for name in BROWSER_MODES if mode=="all" else (mode,):
        env={k:v for k,v in os.environ.items() if not k.startswith("PICO_VERIFY_")}
        env["PICO_ANDROID_TEST_PAYLOAD"]=str(PAYLOAD)
        option=BROWSER_MODES[name]
        if option:
            for variable in option.split(","): env[variable]="1"
        report.run(f"Chromium mit isolierter PicoChess-Fixture: {name}",
                   lambda: run(sys.executable,"-B",str(ROOT/"Tests/original-oex-browser.py"),env=env,timeout=140))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host",action="store_true",help="Lokale Python- und Java-Fixtures ausführen")
    parser.add_argument("--browser",nargs="?",const="eboards",choices=[*BROWSER_MODES,"all"],
                        help="Separater Browser-Fixture-Test ohne Android-Gerät")
    apk=parser.add_mutually_exclusive_group()
    apk.add_argument("--apk",type=Path,help="Genau diese APK offline testen")
    apk.add_argument("--latest-apk",action="store_true",help="Höchste eindeutige Versionsnummer unter Testbuilds")
    parser.add_argument("--device",nargs="?",const="auto",help="Installierte App prüfen; ohne Wert genau ein erreichbares Gerät")
    parser.add_argument("--launch",action="store_true",help="Bei --device das gewählte Gerät wecken und PicoChess in den Vordergrund holen")
    parser.add_argument("--report",type=Path,help="JSON-Prüfbericht speichern")
    parser.add_argument("--optional-narrator",action="store_true",help="Bewusst eingeschränkter Stimmenumfang; alle vorhandenen Dateien exakt prüfen")
    parser.add_argument("--narrator-hashes",type=Path,help="Lokale SHA256-Liste für enthaltene optionale Narrator-Dateien")
    args=parser.parse_args()
    if args.narrator_hashes and not args.optional_narrator:parser.error("--narrator-hashes benötigt --optional-narrator")
    if args.launch and not args.device: parser.error("--launch benötigt --device")
    if not (args.host or args.apk or args.latest_apk or args.device or args.browser): parser.error("Mindestens --host, --apk, --latest-apk, --browser oder --device wählen.")
    report=Report()
    if args.host:
        report.run("Android Python-Fixtures",python_fixtures)
        java_fixtures(report)
    if args.apk or args.latest_apk:
        report.run("APK-Integrität und Paketinhalt", lambda: check_apk(report,args.apk.resolve() if args.apk else installed_apk(),args.optional_narrator,args.narrator_hashes))
    if args.browser:
        browser_fixtures(report,args.browser)
    if args.device:
        try:
            live(report,args.device,args.launch)
        except Exception as exc:
            report.run("Zugriff auf installiertes PicoChess",lambda: need(False,"",str(exc)))
    if "apk" in report.metadata and "device" in report.metadata:
        a,b = report.metadata["apk"].get("manifest_version"),report.metadata["device"]["version"]
        if a != b:
            print(f"HINWEIS: Offline-APK ({a}) und Live-Gerät ({b}) sind verschiedene Versionen.",flush=True)
    print("Nur manuell, nicht als bestanden gewertet:",flush=True)
    for check in MANUAL: print("  •",check,flush=True)
    if args.report:
        report.write(args.report)
        print(f"Bericht: {args.report}",flush=True)
    fail=sum(row["status"]=="FEHLER" for row in report.rows)
    success=sum(row["status"]=="OK" for row in report.rows)
    print(f"Ergebnis: {success} bestanden, {fail} Fehler. Manuelle Punkte nicht mitgezählt.",flush=True)
    return bool(fail)

if __name__=="__main__":
    sys.exit(main())
