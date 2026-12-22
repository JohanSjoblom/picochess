"""Desktop smoke of the real Android-launch adapter (not an Android/emulator result)."""
import asyncio, json, os, secrets, subprocess, sys, tempfile, time
from pathlib import Path
import urllib.parse, urllib.request, urllib.error
from tornado.httpclient import HTTPRequest, HTTPClientError
from tornado.websocket import websocket_connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"app/src/main/python"))
MAC = Path.home()/"PicoChess Mac Test"
TOKEN_NAME = "pico_session"
INFO = "/info?action=get_system_info"

class DesktopProcess:
    def __init__(self, exe):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, bufsize=0)
    def read(self, fd): return (self.p.stdout if fd == 1 else self.p.stderr).read(4096)
    def writeUtf8(self, value): self.p.stdin.write(value.encode("utf-8")); self.p.stdin.flush()
    def waitForExit(self): return self.p.wait()
    def stop(self, force): (self.p.kill if force else self.p.terminate)()

class DesktopLauncher:
    def openEngine(self, exe): return DesktopProcess(exe)

if len(sys.argv)>1 and sys.argv[1]=="--worker":
    import android_launch
    archive=ROOT/"app/src/main/assets/picochess-core.payload"
    if not archive.exists():archive=ROOT/"app/src/main/assets/picochess-core.tar.gz"
    android_launch.run(sys.argv[2], str(archive), 0,
                       sys.argv[3], str(MAC/"engines/mac_x86_64/a-stockf"), DesktopLauncher())
    sys.exit()

def get(base, path, cookie=None, data=None, headers=None):
    heads = dict(headers or {})
    if cookie:heads["Cookie"] = f"{TOKEN_NAME}={cookie}"
    req=urllib.request.Request(base+path,data=data,headers=heads)
    try:
        with urllib.request.urlopen(req,timeout=2) as r:
            return r.status,r.read()
    except urllib.error.HTTPError as e:return e.code,e.read()

async def smoke(base, token):
    cookie={"Cookie":f"{TOKEN_NAME}={token}"}
    for path in ("/", "/settings/data", "/static/js/app.js", INFO):
        assert get(base,path)[0]==403, path
        assert get(base,path,"invalid")[0]==403, path
    assert get(base,"/",token,headers={"Origin":"http://not-local.example"})[0]==403
    assert get(base,"/",token,headers={"Host":"localhost"})[0]==403
    html=get(base,"/",token)[1].decode()
    assert "DGTClockText" in html and "picoMenuBtn" in html
    assert b"isPicoChessAndroidAudio" in get(base,"/static/js/app.js",token)[1]
    url=base.replace("http://","ws://")+"/event"
    try:
        await websocket_connect(HTTPRequest(url,request_timeout=2))
    except HTTPClientError as e:
        assert e.code==403,e
    else: raise AssertionError("unauthenticated WebSocket accepted")
    ws=await websocket_connect(HTTPRequest(url,headers=cookie,request_timeout=4))
    try:
        import chess
        live=chess.Board()
        live.push_uci("e2e4")
        move=urllib.parse.urlencode(dict(action="move",source="e2",target="e4",promotion="",fen=live.fen()))
        status,_=get(base,"/channel",token,data=move.encode())
        assert status==200,status
        board=clip=None
        for _ in range(120):
            msg=await asyncio.wait_for(ws.read_message(),15)
            if msg is None:break
            parsed=json.loads(msg)
            fen=parsed.get("fen") or ""
            if parsed.get("event")=="Fen" and "4P3" in fen and " w " in fen:
                board=fen
            if parsed.get("event")=="WebAudio" and parsed.get("audio",{}).get("base64"):
                clip=parsed["audio"]["mime_type"]
            if board and clip:break
        assert board and clip,(board,clip)
        print("PASS: authenticated original menus/static assets/HTTP/WebSocket, real UCI after e2e4", board,
              "and original voice payload",clip,flush=True)
    finally: ws.close()

with tempfile.TemporaryDirectory(prefix="pico-android-bridge-probe-") as tmp:
    base_dir=Path(tmp)/"data"; token=secrets.token_urlsafe(48)
    log=Path(tmp)/"engine.log"
    with log.open("w") as out:
        p=subprocess.Popen([sys.executable,"-u",__file__,"--worker",str(base_dir),token],stdout=out,stderr=out)
        try:
            for _ in range(100):
                error=base_dir/"startup-error.txt"
                if p.poll() is not None or error.exists():
                    raise RuntimeError(error.read_text() if error.exists() else log.read_text())
                marker=base_dir/"ready.json"
                if marker.is_file():
                    base="http://127.0.0.1:"+str(json.loads(marker.read_text())["port"])
                    info=json.loads(get(base,INFO,token)[1])
                    if "has_board" in info and info.get("engine_name"):
                        time.sleep(.8)
                        break
                time.sleep(.2)
            else: raise RuntimeError("Core did not initialize")
            asyncio.run(smoke(base,token))
        except BaseException:
            logs=base_dir/"logs/picochess-android.log"
            if logs.exists(): print(logs.read_text()[-9000:])
            raise
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait(3)
