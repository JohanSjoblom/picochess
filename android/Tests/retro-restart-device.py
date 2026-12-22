"""Opt-in real-device regression for embedded-MAME restarts, not the read-only suite."""
import argparse
import asyncio
import json
import time
from tornado.websocket import websocket_connect
from android_regression import Device, PKG

async def exercise(device):
    forward, url = device.forward()
    ws = None
    sequence = 0

    async def evaluate(expression):
        nonlocal sequence
        sequence += 1
        await ws.write_message(json.dumps({"id":sequence,"method":"Runtime.evaluate",
            "params":{"expression":expression,"awaitPromise":True,"returnByValue":True}}))
        while True:
            raw = await asyncio.wait_for(ws.read_message(), 12)
            if raw is None:
                raise RuntimeError("Die PicoChess-Oberfläche hat die Verbindung verloren.")
            msg = json.loads(raw)
            if msg.get("id") != sequence:
                continue
            result = msg.get("result",{})
            if "exceptionDetails" in result or "error" in msg:
                raise RuntimeError(str(result.get("exceptionDetails",msg.get("error"))))
            return result.get("result",{}).get("value")

    async def get(action):
        return await evaluate('fetch("/info?action="+'
            +json.dumps(action)+',{cache:"no-store"}).then(r=>r.json())')

    async def post(payload):
        status = await evaluate('fetch("/channel",{method:"POST",body:new URLSearchParams('
            +json.dumps(payload)+')}).then(r=>r.status)')
        if status != 200:
            raise RuntimeError(f"PicoChess-Anfrage fehlgeschlagen: {status}")

    def marker_paths():
        return set(device.adb("shell",f"run-as {PKG} find files/retro-runs "
            "-name ui-ready -type f 2>/dev/null || true").splitlines())

    def pids():
        return tuple(device.adb("shell",f"pidof {p} || true") for p in (PKG,PKG+":core"))

    def worker_pid():
        return device.adb("shell",f"pidof {PKG}:retro || true")

    observed_workers=set()

    async def choose(entry,level,expect_mame=False):
        old=marker_paths()
        await post(dict(action="new_engine",file=entry["file"],level=level))
        end=time.monotonic()+45
        while time.monotonic()<end:
            if pids()!=base_pid:
                raise RuntimeError("Die App oder der PicoChess-Kern wurde neu gestartet.")
            cfg=await get("get_current_settings")
            if cfg.get("engine_file")==entry["file"] and (not expect_mame or marker_paths()-old):
                pid=worker_pid()
                if expect_mame:
                    if not pid:
                        await asyncio.sleep(.2)
                        continue
                    if pid in observed_workers:
                        raise RuntimeError(f"MAME-Prozess {pid} wurde wiederverwendet")
                    observed_workers.add(pid)
                elif pid:
                    await asyncio.sleep(.2)
                    continue
                print("Bereit:",cfg.get("engine_name",entry["name"]), "MAME-PID:",pid or "keiner",flush=True)
                return
            await asyncio.sleep(.8)
        raise RuntimeError(f"Nicht bereit: {entry['name']}; keine bestätigte neue Sitzung.")

    settings=None
    stock=None
    base_pid=()
    try:
        ws=await websocket_connect(url,connect_timeout=8)
        catalog=await evaluate('fetch("/android/retro",{cache:"no-store"}).then(r=>r.json())')
        if "boris" not in catalog.get("available",[]):
            raise RuntimeError("Kein zugängliches Boris-ROM; kein bestandener Gerätetest.")
        settings=await get("get_current_settings")
        entries=[entry for group in (await get("get_engines")).values()
            if isinstance(group,list) for entry in group if isinstance(entry,dict)]
        stock=next(entry for entry in entries if entry.get("name")=="Stockfish")
        boris=next(entry for entry in entries if entry.get("profile_id")=="mame/boris")
        second=next((entry for entry in entries if entry.get("profile_id")=="mame/mephistoe2"),None)
        if settings.get("engine_file")!=stock["file"]:
            raise RuntimeError("Nur auf dem Testgerät von Stockfish ohne laufende Partie starten.")
        base_pid=pids()
        if not all(base_pid):
            raise RuntimeError("PicoChess-Oberfläche und Hintergrunddienst müssen laufen.")
        for artwork in ("off","on"):
            await post(dict(action="rdisplay",val=artwork))
            print("Artwork",artwork,": Boris → Stockfish → Boris",flush=True)
            if artwork=="on":
                print("Falls MAME einen sichtbaren Warnhinweis zeigt, am Testgerät bestätigen.",flush=True)
            await choose(boris,boris["levels"][0],True)
            await choose(stock,settings.get("engine_level",""))
            await choose(boris,boris["levels"][0],True)
            if second:
                await choose(second,second["levels"][0],True)
                await choose(boris,boris["levels"][0],True)
            else:
                print("Mephisto E2 auf diesem Gerät nicht verfügbar.",flush=True)
            await choose(stock,settings.get("engine_level",""))
        print("PASS: neue MAME-Sitzungen mit Artwork an/aus, PicoChess-Prozesse unverändert.",flush=True)
        print("Der legale Gegenzug und das Artwork bleiben separat am Gerät zu prüfen.",flush=True)
    finally:
        if ws and stock and settings and base_pid and pids()==base_pid:
            try:
                cfg=await get("get_current_settings")
                if cfg.get("engine_file")==boris.get("file"):
                    await choose(stock,settings.get("engine_level",""))
                await post(dict(action="rdisplay",val=settings.get("rdisplay","off")))
            except Exception as exc:
                print("Ausgangseinstellung nicht sicher wiederhergestellt:",exc,flush=True)
        if ws:
            ws.close()
        device.adb("forward","--remove","tcp:"+forward)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device",required=True,help="Exact ADB serial of test device.")
    p.add_argument("--confirm-engine-switch",action="store_true",
                   help="Confirm this is a test device, not a game in progress.")
    args=p.parse_args()
    if not args.confirm_engine_switch:
        p.error("Dieser Test wechselt die laufende Engine. Explizit bestätigen.")
    asyncio.run(exercise(Device(args.device)))
