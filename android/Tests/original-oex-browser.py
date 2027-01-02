"""Authenticated original PicoChess UI + OEX transport acceptance on macOS, with a provider fixture."""
import asyncio, json, os, secrets, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from tornado.websocket import websocket_connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv("PICO_ANDROID_TEST_MODULES",str(ROOT/"app/src/main/python")))
STOCK = Path.home()/"PicoChess Mac Test/engines/mac_x86_64/a-stockf"
PAYLOAD = Path(os.getenv("PICO_ANDROID_TEST_PAYLOAD", ROOT/"app/src/main/assets/picochess-core.payload"))
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
INFO = "/info?action=get_system_info"
ENGINES = "/info?action=get_engines"
CURRENT = "/info?action=get_current_settings"
MODERN = "oex:example.fixture:libmodern.so"
SPECIAL = "oex:example.fixture:libspecial.so"
BROKEN = "oex:example.fixture:libbroken.so"
INVALID = "oex:example.invalid:libwrong.so"
CANDIDATES = [
    dict(id=MODERN, name="Fixture One", package="example.fixture"),
    dict(id=SPECIAL, name="Fixture Two", package="example.fixture"),
    dict(id=BROKEN, name="Fixture Broken", package="example.fixture"),
    dict(id=INVALID, name="Fixture Incompatible", package="example.invalid", error="Falsche ABI"),
]

class Process:
    def __init__(self, exe, log=None, revision=None):
        self.log = log
        self.revision = revision

        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, bufsize=0)
    def engineRevision(self): return self.revision
    def read(self, fd): return (self.p.stdout if fd == 1 else self.p.stderr).read(4096)
    def writeUtf8(self, value):
        if self.log and value.startswith("setoption "):
            with self.log.open("a") as out: out.write(value)
        self.p.stdin.write(value.encode("utf-8")); self.p.stdin.flush()
    def waitForExit(self): return self.p.wait()
    def stop(self, force): (self.p.kill if force else self.p.terminate)()

class Launcher:
    def __init__(self, base): self.base = Path(base)
    def engineRevision(self, id): return "test-fixture-v1-" + str(id)
    def openEngine(self, exe): return Process(exe, self.base/"stockfish-options.log", self.engineRevision("stockfish"))
    def scanOex(self):
        if os.getenv("PICO_VERIFY_OEX_STALL")=="1":
            time.sleep(120)
        missing = (self.base/"uninstalled-oex.fixture")
        return json.dumps([e for e in CANDIDATES if not (missing.exists() and e["id"] == missing.read_text())])
    def providerPresetConfig(self,id):
        if os.getenv("PICO_VERIFY_PRESET_ERRORS")!="1" or id!=MODERN:return None
        return json.dumps({"version":1,"id":id,"category":"modern","group":"Other Modern Engines",
            "replace_generated":True,"levels":[{"name":"Fixture Accepted","options":{"Skill Level":10}},
                                            {"name":"Fixture Rejected","options":{"Skill Level":999}}]})
    def queryHistoricalGames(self, directory, fen):
        tcscid = os.getenv("PICO_VERIFY_ANDROID_GAMES")
        if not tcscid:
            return '{"data":[]}'
        import base64
        root = Path(directory)
        request = base64.b64encode(fen.encode()).decode()+"\n"
        result = subprocess.run([tcscid, str(root/"pico_android_games.tcl")], cwd=root,
                                input=request, text=True, capture_output=True, timeout=8, check=True)
        ready, encoded = result.stdout.splitlines()
        assert ready == "PICO_SCID_READY", result.stderr
        return base64.b64decode(encoded, validate=True).decode("utf-8")
    def openOexEngine(self, id):
        if id not in (MODERN, SPECIAL, BROKEN):
            raise ValueError(id)
        with (self.base/"launches.log").open("a") as out:out.write(id+"\n")
        if id == MODERN and (self.base/"launches.log").read_text().splitlines().count(MODERN) == 1: time.sleep(2.4)
        return Process("/usr/bin/false" if id == BROKEN else STOCK, self.base/"oex-options.log", self.engineRevision(id))

class RetroFixtureProcess(Process):
    def __init__(self, base, artwork):
        self.artwork=artwork
        self.log = base/"retro-wire.log"
        self.revision = "fixture-amsterd"
        source = """
import sys
for raw in sys.stdin:
    line=raw.strip()
    if line=='uci':
        print('id name Mephisto Amsterdam (pos+edit+info)\\noption name Level type string default 2\\nuciok',flush=True)
    elif line=='isready':
        print('readyok',flush=True)
    elif line.startswith('go'):
        print('bestmove d7d5',flush=True)
    elif line=='quit':
        break
"""
        self.p = subprocess.Popen([sys.executable,"-u","-c",source],stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)

    def hasArtworkView(self): return bool(self.artwork)

    def writeUtf8(self, value):
        with self.log.open("a") as out:
            out.write(value)
        self.p.stdin.write(value.encode("utf-8"))
        self.p.stdin.flush()


class RetroLauncher(Launcher):
    def retroSessionPaused(self): return getattr(self,'paused',False)
    def requestRetroSessionPause(self,value):
        self.paused=bool(value)
        with (self.base/'retro-pause.log').open('a') as out:out.write(str(self.paused)+'\n')
        return True
    def scanRetro(self):
        configured = (self.base/"folder-grant.fixture").exists()
        return json.dumps(dict(installed=True, configured=configured,
            available=["amsterd", "../bad", "unknown_model"] if configured else []))
    def openRetroEngine(self, id, artwork, sound):
        assert id == "retro:amsterd", id
        if os.getenv("PICO_VERIFY_RETRO_BOOT_FAILURE") == "1":
            return Process("/usr/bin/false")
        return RetroFixtureProcess(self.base,artwork)
    def toggleRetroArtwork(self):
        with (self.base/"retro-gestures.log").open("a") as out:
            out.write("toggle\n")
        return True


if len(sys.argv)>1 and sys.argv[1]=="--worker":
    import android_launch
    android_launch.run(sys.argv[2], str(PAYLOAD), 0, sys.argv[3], str(STOCK), (RetroLauncher if any(os.getenv(k)=="1" for k in ("PICO_VERIFY_RETRO","PICO_VERIFY_RETRO_LIFT","PICO_VERIFY_RETRO_START","PICO_VERIFY_RETRO_BOOT_AUDIO","PICO_VERIFY_RETRO_BOOT_FAILURE")) else Launcher)(sys.argv[2]))
    sys.exit()

def get(base, path, cookie=None, data=None, headers=None):
    heads = dict(headers or {})
    if cookie:heads["Cookie"] = f"pico_session={cookie}"
    req= Request(base+path,data=data,headers=heads)
    try:
        with urlopen(req,timeout=14) as r:
            return r.status,r.read()
    except HTTPError as e:return e.code,e.read()

def jsonget(base,path,token):
    rc, body=get(base,path,token)
    assert rc==200,(path,rc,body)
    return json.loads(body)

async def browser(base, token, state_dir, tmp):
    profile=Path(tmp)/"chrome"
    profile.mkdir()
    evo = os.getenv("PICO_VERIFY_ANDROID_EVO") == "1"
    agent = "Mozilla/5.0 PicoChessAndroid/0.1.7-oex-test"
    if evo:
        agent += " PicoEvoBoard/1 PicoEvoSelected/1"
    proc=subprocess.Popen([CHROME,"--headless","--mute-audio","--no-first-run",
        *(["--autoplay-policy=no-user-gesture-required"] if os.getenv("PICO_VERIFY_ANDROID_NARRATOR")=="1" else []),
        "--disable-background-networking","--remote-debugging-port=0","--user-data-dir="+str(profile),
        "--user-agent="+agent,"about:blank"],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        path=profile/"DevToolsActivePort"
        for _ in range(120):
            if path.exists():break
            await asyncio.sleep(.2)
        http="http://127.0.0.1:"+path.read_text().splitlines()[0]
        with urlopen(http+"/json/list",timeout=15) as r:
            target=next(p for p in json.load(r) if p["type"]=="page")
        ws=await websocket_connect(target["webSocketDebuggerUrl"])
        serial=0
        async def cdp(method,**params):
            nonlocal serial
            serial+=1
            await ws.write_message(json.dumps({"id":serial,"method":method,"params":params}))
            while True:
                answer=json.loads(await ws.read_message())
                if answer.get("id")==serial:
                    assert "error" not in answer,answer
                    return answer["result"]
        async def ev(js):
            r=await cdp("Runtime.evaluate",expression=js,returnByValue=True,awaitPromise=True)
            assert "exceptionDetails" not in r,r
            return r["result"].get("value")
        async def wait(js):
            for _ in range(100):
                r=await ev(js)
                if r:return r
                await asyncio.sleep(.2)
            raise AssertionError((js,await ev("document.querySelector('#pico-oex-status')?.textContent"),
                                  await ev("window.tutorEvents?.filter(e=>e.event!=='WebAudio').slice(-14).map(({event,fen,move,mistakes,analysis,msg})=>({event,fen,move,mistakes,analysis:analysis&&{source:analysis.source,depth:analysis.depth},msg:event==='Clock'?msg:undefined}))")))
        async def click(selector):
            q="document.querySelector("+json.dumps(selector)+")"
            await wait("!!"+q)
            await ev(q+".click()")
            await asyncio.sleep(.3)
        prior=jsonget(base,CURRENT,token)
        initial = jsonget(base,ENGINES,token)["engines"]
        boot_retro = os.getenv("PICO_VERIFY_RETRO_BOOT_AUDIO") == "1"
        boot_failure = os.getenv("PICO_VERIFY_RETRO_BOOT_FAILURE") == "1"
        assert {(e["name"], e["category"]) for e in initial if e["category"]!="retro"} == {("Stockfish", "modern"), ("PGN Engine", "special")}, initial
        if boot_retro or boot_failure:
            from base64 import b64decode
            from tarfile import open as tar_open
            from tornado.httpclient import HTTPRequest
            with tar_open(PAYLOAD) as archive:
                tracked=("picoChess.ogg", "engine_setup.ogg", "ok.ogg", "okengine.ogg", "error.ogg")
                expected={archive.extractfile("talker/voices/en/christina/"+name).read():name for name in tracked}
            req=HTTPRequest(base.replace("http://","ws://",1)+"/event",
                            headers={"Cookie":"pico_session="+token,"Origin":base})
            native=await websocket_connect(req)
            heard=[]
            try:
                async def read_audio():
                    while (raw:=await native.read_message()) is not None:
                        packet=json.loads(raw)
                        if packet.get("event") == "WebAudio":
                            name=expected.get(b64decode(packet["audio"]["base64"]))
                            if name:
                                heard.append(name)
                task=asyncio.create_task(read_audio())
                last="error.ogg" if boot_failure else "ok.ogg"
                for _ in range(125):
                    if last in heard:
                        break
                    await asyncio.sleep(.2)
                await asyncio.sleep(.7)
                assert heard == ["picoChess.ogg","engine_setup.ogg",last], heard
                if boot_failure:
                    assert "Stockfish" in jsonget(base,INFO,token)["engine_name"]
                else:
                    assert (state_dir/"retro-wire.log").exists()
                    assert jsonget(base,CURRENT,token)["engine_file"].endswith("/mame/amsterd")
                print("PASS saved Retro startup actual audio:",heard,flush=True)
            finally:
                native.close()
                await asyncio.gather(task,return_exceptions=True)
            ws.close()
            return
        if os.getenv("PICO_VERIFY_ANDROID_START_AUDIO")=="1":
            from base64 import b64decode
            from tarfile import open as tar_open
            from tornado.httpclient import HTTPRequest
            with tar_open(PAYLOAD) as archive:
                expected=[archive.extractfile("talker/voices/en/christina/"+name).read()
                          for name in ("picoChess.ogg", "engine_setup.ogg")]
            req=HTTPRequest(base.replace("http://","ws://",1)+"/event",
                            headers={"Cookie":"pico_session="+token,"Origin":base})
            native=await websocket_connect(req)
            try:
                heard = []
                for _ in range(40):
                    packet=json.loads(await asyncio.wait_for(native.read_message(),4))
                    if packet.get("event") == "WebAudio":
                        data = b64decode(packet["audio"]["base64"])
                        if data in expected:
                            heard.append(data)
                    if len(heard) == len(expected):
                        break
                assert heard == expected, "Original PicoChess and Engine Setup clips missing or out of order"
            finally:
                native.close()
            reopened=await websocket_connect(req)
            try:
                async def no_duplicate():
                    while True:
                        raw=await reopened.read_message()
                        if raw is None:
                            return
                        packet=json.loads(raw)
                        assert packet.get("event")!="WebAudio" or b64decode(packet["audio"]["base64"]) not in expected
                try:
                    await asyncio.wait_for(no_duplicate(),1.1)
                except asyncio.TimeoutError:
                    pass
            finally:
                reopened.close()
            print("PASS authentic PicoChess then Engine Setup OGGs delivered to first authenticated Android WebSocket only.",flush=True)
            ws.close()
            return
        await cdp("Network.setCookie",name="pico_session",value=token,url=base+"/",httpOnly=True,sameSite="Strict")
        await cdp("Page.navigate",url=base+"/")
        await cdp("Emulation.setDeviceMetricsOverride",width=400,height=1200,deviceScaleFactor=1,mobile=True)
        await wait("document.getElementById('picoMenuBtn') && typeof onSnapEnd==='function'")
        version_value = jsonget(base, INFO, token)["version"]
        footer_version = await wait("document.querySelector('.footer-version')?.title")
        assert footer_version == f"PicoChess {version_value} · Android 0.1.7", footer_version
        assert await ev("document.querySelector('.footer-version').textContent") == f"Pico {version_value} · A 0.1.7" 
        print("PASS footer derives upstream and APK version separately:", footer_version, flush=True)
        if os.getenv("PICO_VERIFY_OEX_STALL")=="1" or os.getenv("PICO_VERIFY_CORE_CACHE_REPAIR")=="1":
            await ev("""(()=>{window.stallMoveEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.stallMoveEvents.push(JSON.parse(e.data)); window.stallSocket=s; return true})()""")
            await wait("stallSocket.readyState===1 && typeof onSnapEnd==='function' && canSubmitWebBoardMove('white')")
            await ev("onSnapEnd('e2','e4').then(()=>true)")
            fen=await wait("window.stallMoveEvents.find(x=>x.event==='Fen' && x.fen?.includes(' w ') && x.fen?.split(' ')[5]==='2')?.fen")
            import chess
            board=chess.Board(fen)
            assert board.is_valid() and board.piece_at(chess.E4)==chess.Piece(chess.PAWN,chess.WHITE),fen
            print("PASS built-in real Stockfish game after generated core cache repair:" if os.getenv("PICO_VERIFY_CORE_CACHE_REPAIR")=="1"
                  else "PASS built-in real Stockfish game while optional native OEX discovery remains blocked:",fen,flush=True)
            ws.close()
            return
        if os.getenv("PICO_VERIFY_PRESET_ERRORS")=="1":
            await click("#picoMenuBtn")
            await click("#ovl-engine")
            await click("#ovl-engine-add-oex")
            await wait("document.querySelectorAll('#pico-oex-results button').length===4")
            await ev("(()=>{let f=document.querySelector('#pico-oex-query');f.value='Fixture One';f.dispatchEvent(new Event('input'))})()")
            await wait("document.querySelectorAll('#pico-oex-results button').length===1")
            await click("#pico-oex-results button")
            await wait("document.querySelector('#pico-oex-results button').textContent.includes('Unavailable levels: Fixture Rejected')")
            entries=jsonget(base,ENGINES,token)['engines']
            chosen=next(e for e in entries if e['name']=='Fixture One')
            assert 'Fixture Accepted' in chosen['levels'] and 'Fixture Rejected' not in chosen['levels'],chosen
            assert any(n.startswith('Elo@') for n in chosen['levels']),chosen
            print("PASS actual OEX picker shows rejected named preset and retains valid + ordinary generated levels",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_SESSION_PAUSE_EVO")=="1":
            import chess
            route="/android/session"
            def state():
                return jsonget(base,route,token)
            def change(paused):
                code,body=get(base,route,token,json.dumps({"paused":paused}).encode(),{"Content-Type":"application/json"})
                return code,json.loads(body)
            mailbox=state_dir.parent/"chessnut-evo-bridge"/"board.json"
            def publish(rev, mode, fen, link=8765):
                temp=mailbox.with_suffix(".tmp")
                temp.write_text(json.dumps(dict(enabled=True,revision=rev,mode=mode,fen=fen,link=link)))
                temp.replace(mailbox)
            await wait("dgtBoardConnected===true")
            initial=chess.Board()
            code,paused=change(True)
            assert code==200 and paused["paused"],(code,paused)
            modified=initial.copy();modified.push_uci("e2e4")
            publish(2,"connected",modified.board_fen())
            await asyncio.sleep(.8)
            assert state()["fen"]==paused["fen"] and state()["moves"]==paused["moves"]
            code,body=change(False)
            assert code==409 and body["paused"],(code,body)
            publish(3,"error","")
            await asyncio.sleep(.3)
            code,body=change(False)
            assert code==409 and body["paused"],(code,body)
            publish(4,"connected",initial.board_fen(),link=8766)
            await asyncio.sleep(.6)
            code,body=change(False)
            assert code==200 and not body["paused"] and body["fen"]==paused["fen"],(code,body)
            publish(5,"connected",modified.board_fen(),link=8766)
            for _ in range(125):
                if state()["moves"]>paused["moves"]:break
                await asyncio.sleep(.1)
            else:raise AssertionError(("restored physical move not accepted",state()))
            print("PASS original Android Evo transport fixture: same game after pause, illegal background board changes and disconnect blocked, correct rescan resumes and physical e2e4 accepted.",flush=True)
            ws.close()
            return
        if os.getenv("PICO_VERIFY_SESSION_PAUSE")=="1":
            import chess
            route="/android/session"
            def state():
                return jsonget(base,route,token)
            def change(paused):
                code,body=get(base,route,token,json.dumps({"paused":paused}).encode(),{"Content-Type":"application/json"})
                assert code==200,(code,body)
                return json.loads(body)
            assert get(base,route)[0]==403
            await wait("canSubmitWebBoardMove('white')")
            await ev("onSnapEnd('e2','e4').then(()=>true)")
            for _ in range(250):
                old=state()
                if old["moves"]>=2 and old["clock_running"]:break
                await asyncio.sleep(.1)
            else:raise AssertionError(("game did not reach user turn",old))
            await ev("if(!window.analysis)analyze(false);true")
            await wait("window.analysis===true && !!window.stockfish")
            muted=await ev("picoAndroidSessionMuted")
            await ev("picoAndroidSetSessionPaused(true)")
            assert await ev("picoAndroidAppPaused && window.analysis && window.stockfish===null")
            paused=change(True)
            assert paused["paused"] and paused["ready"] and not paused["clock_running"],paused
            assert paused["fen"]==old["fen"] and paused["moves"]==old["moves"]
            await asyncio.sleep(2.2)
            frozen=state()
            assert frozen["seconds"]==paused["seconds"] and frozen["fen"]==paused["fen"],frozen
            assert change(True)["seconds"]==paused["seconds"]
            # Even a direct local move request while the app is paused must
            # never change the game.
            board=chess.Board(paused["fen"])
            move=next(iter(board.legal_moves))
            from urllib.parse import urlencode
            pos=board.copy();pos.push(move)
            data=urlencode(dict(action="move",source=move.uci()[:2],target=move.uci()[2:4],promotion=move.uci()[4:],fen=pos.fen())).encode()
            get(base,"/channel",token,data,{"Content-Type":"application/x-www-form-urlencoded"})
            await asyncio.sleep(.5)
            assert state()["fen"]==paused["fen"]
            resumed=change(False)
            await ev("picoAndroidSetSessionPaused(false)")
            await wait("!picoAndroidAppPaused && window.analysis && !!window.stockfish")
            assert await ev("picoAndroidSessionMuted")==muted
            await ev("analyze(false)")
            assert not resumed["paused"] and resumed["clock_running"],resumed
            assert resumed["fen"]==paused["fen"] and resumed["moves"]==paused["moves"]
            assert change(False)["fen"]==resumed["fen"]
            # Original webboard is still live without reloading the page.
            await ev("onSnapEnd("+json.dumps(move.uci()[:2])+","+json.dumps(move.uci()[2:4])+").then(()=>true)")
            for _ in range(100):
                if state()["moves"]>paused["moves"]:break
                await asyncio.sleep(.1)
            else:raise AssertionError(("could not continue the original game",state()))
            print("PASS original Android core + real Stockfish: pause/resume same position, active clock frozen, background move rejected, continued through original UI.",flush=True)
            ws.close()
            return
        if os.getenv("PICO_VERIFY_ANDROID_SELECT_POPUP")=="1":
            await cdp("Page.navigate",url=base+"/settings")
            choice='tr[data-key="narrator-voice"] .setting-value'
            query="document.querySelector("+json.dumps(choice)+")"
            await wait("!!"+query)
            assert await ev("Array.from("+query+".options,x=>x.value)")==["off","nicole","hal","dmitri","maurice","yasser","zugaddict","danny","duo_yasser_john","duo_danny_nicole"]
            before=await ev(query+".value")
            await ev(query+".scrollIntoView({block:'center'})")
            rect=await ev("(()=>{let r="+query+".getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            await cdp("Input.dispatchMouseEvent",type="mousePressed",x=rect["x"],y=rect["y"],button="left",clickCount=1)
            await cdp("Input.dispatchMouseEvent",type="mouseReleased",x=rect["x"],y=rect["y"],button="left",clickCount=1)
            await wait("!!document.querySelector('.pico-android-select-overlay')")
            assert await ev("Array.from(document.querySelectorAll('.pico-android-select-overlay button')).slice(0,3).map(x=>x.textContent)")==["off","nicole","hal"]
            assert await ev(query+".value")==before
            await asyncio.sleep(.35)
            await ev("document.querySelectorAll('.pico-android-select-overlay button')[1].click()")
            assert await ev(query+".value")=="nicole"
            assert await ev("!document.querySelector('.pico-android-select-overlay')")
            await ev(query+".click()")
            await wait("!!document.querySelector('.pico-android-select-overlay')")
            await asyncio.sleep(.35)
            await ev("document.querySelector('.pico-android-select-overlay button[aria-label=Cancel]').click()")
            assert await ev(query+".value")=="nicole"
            await ev("document.querySelector('#saveBtn').click()")
            await wait("document.querySelector('#status').textContent==='Settings saved.'")
            assert "narrator-voice = nicole" in (state_dir/"picochess.ini").read_text()
            await cdp("Page.navigate",url=base+"/settings")
            await wait("!!"+query)
            assert await ev(query+".value")=="nicole"
            print("PASS Android in-page single-choice selector: actual pointer, original values, cancel and persist; no native select popup.",flush=True)
            ws.close()
            return
        if os.getenv("PICO_VERIFY_ANDROID_NARRATOR")=="1":
            from base64 import b64encode
            from tarfile import open as tar_open
            from urllib.parse import urlencode
            import chess

            assert await ev("typeof webAudioMode!=='undefined' && webAudioMode==='backend'")
            with tar_open(PAYLOAD) as archive:
                def encoded(name):
                    return b64encode(archive.extractfile(name).read()).decode("ascii")
                banks={}
                for voice,folder in (("nicole","nicole-clips"),("hal","clips")):
                    root="narrator-assets/"+folder+"/"
                    manifest=json.load(archive.extractfile(root+"manifest.json"))
                    banks[voice]=[encoded(root+row["file"]) for motif in ("queen_loss","blunder","mate_threat")
                                   for row in manifest[motif]]
                watcher=[encoded("talker/voices/en/christina/"+name) for name in
                         ("verybadmove.ogg","picotutor_player_mate.ogg")]
                if os.getenv("PICO_VERIFY_ANDROID_NARRATOR_FORK")=="1":
                    root="narrator-assets/nicole-clips/"
                    manifest=json.load(archive.extractfile(root+"manifest.json"))
                    fork_files=[row["file"] for motif in ("fork_material","fork_rook") for row in manifest[motif]]
                    banks["fork"]=[encoded(root+name) for name in fork_files]
            await cdp("Page.navigate",url=base+"/settings")
            choice='tr[data-key="narrator-voice"] .setting-value'
            query="document.querySelector("+json.dumps(choice)+")"
            await wait("!!"+query)
            assert await ev("Array.from("+query+".options,x=>x.value)")==["off","nicole","hal","dmitri","maurice","yasser","zugaddict","danny","duo_yasser_john","duo_danny_nicole"]
            assert await ev(query+".value")=="off"
            watcher_query = "document.querySelector('tr[data-key=\"narrator-watcher-voice\"] .setting-value')"
            await wait("!!"+watcher_query)
            assert await ev("Array.from("+watcher_query+".options,x=>x.value)")==["off","on"]
            assert await ev(watcher_query+".value")=="off"
            frequency_query = "document.querySelector('tr[data-key=\"narrator-frequency\"] .setting-value')"
            await wait("!!"+frequency_query)
            assert await ev("Array.from("+frequency_query+".options,x=>x.value)")==["low","medium","high"]
            assert await ev(frequency_query+".value")=="medium"
            for choice_idx, frequency in ((0,"low"),(2,"high"),(1,"medium")):
                await ev(frequency_query+".click()")
                await wait("!!document.querySelector('.pico-android-select-overlay')")
                await asyncio.sleep(.35)
                await ev("document.querySelectorAll('.pico-android-select-overlay button')["+str(choice_idx)+"].click()")
                assert await ev(frequency_query+".value")==frequency
                await ev("document.querySelector('#saveBtn').click()")
                await wait("document.querySelector('#status').textContent==='Settings saved.'")
                assert "narrator-frequency = "+frequency in (state_dir/"picochess.ini").read_text()
                await cdp("Page.navigate",url=base+"/settings")
                await wait("!!"+frequency_query)
                assert await ev(frequency_query+".value")==frequency
            print("PASS Android Narrator frequency picker: default medium, low/high/medium save and reload.",flush=True)
            # Use the same in-page Android select picker as the user, and the
            # original settings save handler. Merely changing the value is not enough.
            await ev(watcher_query+".click()")
            await wait("!!document.querySelector('.pico-android-select-overlay')")
            await asyncio.sleep(.35)
            await ev("document.querySelectorAll('.pico-android-select-overlay button')[1].click()")
            assert await ev(watcher_query+".value")=="on"
            await ev("document.querySelector('#saveBtn').click()")
            await wait("document.querySelector('#status').textContent==='Settings saved.'")
            assert "narrator-watcher-voice = on" in (state_dir/"picochess.ini").read_text()
            await cdp("Page.navigate",url=base+"/settings")
            await wait("!!"+watcher_query)
            assert await ev(watcher_query+".value")=="on"
            await ev(watcher_query+".click()")
            await wait("!!document.querySelector('.pico-android-select-overlay')")
            await asyncio.sleep(.35)
            await ev("document.querySelectorAll('.pico-android-select-overlay button')[0].click()")
            assert await ev(watcher_query+".value")=="off"
            await ev(query+".value='nicole';document.querySelector('#saveBtn').click()")
            await wait("document.querySelector('#status').textContent==='Settings saved.'")
            await cdp("Page.navigate",url=base+"/")
            await wait("document.getElementById('picoMenuBtn') && typeof onSnapEnd==='function'")
            await ev("""(()=>{window.tutorEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.tutorEvents.push(JSON.parse(e.data));window.tutorSocket=s;
                const OriginalAudio=window.Audio;
                window.narratorDecoded=[];
                window.Audio=function(uri){const a=new OriginalAudio(uri);
                    a.addEventListener('loadeddata',()=>{if(uri.startsWith('data:audio/ogg;base64,'))
                        window.narratorDecoded.push(uri.split(',',2)[1]);});return a;};
                return true})()""")
            await ev("window.fixtureVoices="+json.dumps({**banks,"watcher":watcher}))
            await wait("tutorSocket.readyState===1")
            await wait("webAudioMode==='backend' && !backendAudioMuted")

            async def post_action(**data):
                status,body=await asyncio.to_thread(get,base,"/channel",token,urlencode(data).encode(),
                    {"Content-Type":"application/x-www-form-urlencoded"})
                assert status==200,(data,status,body)
                return body

            async def set_voice(voice, watcher_voice=None):
                entries=[{"key":"narrator-voice","value":voice,"enabled":True}]
                if watcher_voice is not None:
                    entries.append({"key":"narrator-watcher-voice","value":watcher_voice,"enabled":True})
                body=json.dumps({"entries":entries}).encode()
                status,response=await asyncio.to_thread(get,base,"/settings/save",token,body,{"Content-Type":"application/json"})
                assert status==200,(status,response)

            async def blunder(voice, turn):
                group="fixtureVoices["+json.dumps(voice)+"]"
                # Upstream ignores repeated move coordinates for automatic announcements;
                # use distinct equivalent queen blunders, never repeat a move.
                placement, source, target = (
                    ("k6r/8/4p3/8/8/8/8/K3Q3","e1","h1"),
                    ("r6k/8/3p4/8/8/8/8/3Q3K","d1","a1"),
                    ("k6r/8/4p3/8/8/8/8/K2Q4","d1","h1"),
                    ("r6k/8/3p4/8/8/8/8/2Q4K","c1","a1"),
                )[turn-1]
                board=chess.Board(placement+" w - - 0 "+str(turn))
                san=board.san(chess.Move.from_uci(source+target))
                result=await post_action(action="set_position",fen=board.fen())
                assert json.loads(result)["success"]
                await wait("String(currentPosition.fen).startsWith("+json.dumps(board.board_fen())+")")
                await asyncio.sleep(7)
                await ev("window.tutorEvents=[];window.narratorDecoded=[]")
                after=board.copy()
                after.push_uci(source+target)
                await post_action(action="move",source=source,target=target,promotion="",fen=after.fen())
                await wait("window.tutorEvents.some(e=>e.event==='Fen'&&e.mistakes?.some(m=>m.nag==='??'&&m.user_move==="+json.dumps(san)+"))")
                await wait("window.tutorEvents.some(e=>e.event==='WebAudio'&&"+group+".includes(e.audio?.base64))")
                await wait("window.narratorDecoded.some(x=>"+group+".includes(x))")

            await post_action(action="picotutor",tutor="watcher",val="1")
            await wait("window.tutorEvents.some(e=>e.event==='TutorWatch'&&e.settings?.tutor_watcher)")
            if os.getenv("PICO_VERIFY_ANDROID_NARRATOR_FORK")=="1":
                board=chess.Board("5b1r/N2k1pp1/7p/4R3/8/3q1B2/P5PP/R1B3K1 w - - 1 23")
                assert board.san(chess.Move.from_uci("e5d5"))=="Rd5+"
                result=await post_action(action="set_position",fen=board.fen())
                assert json.loads(result)["success"]
                await wait("String(currentPosition.fen).startsWith("+json.dumps(board.board_fen())+")")
                await asyncio.sleep(8)
                await ev("window.tutorEvents=[];window.narratorDecoded=[]")
                board.push_uci("e5d5")
                await post_action(action="move",source="e5",target="d5",promotion="",fen=board.fen())
                await wait("tutorEvents.some(e=>e.event==='WebAudio'&&fixtureVoices.fork.includes(e.audio?.base64))")
                await wait("narratorDecoded.some(x=>fixtureVoices.fork.includes(x))")
                index=await ev("fixtureVoices.fork.findIndex(x=>narratorDecoded.includes(x))")
                assert isinstance(index,int) and 0<=index<len(fork_files)
                print("PASS reported Rd5+: normal Android browser move, Stockfish/Tutor, and signed Nicole clip decoded:",fork_files[index],flush=True)
                ws.close()
                return
            await blunder("nicole",1)
            assert await ev("!tutorEvents.some(e=>e.event==='WebAudio'&&fixtureVoices.watcher.includes(e.audio?.base64))")
            print("PASS Android INI-editor Nicole selection: real Stockfish, Watcher entry, Nicole OGG delivered and decoded in Chromium; Watcher speech suppressed.",flush=True)
            await set_voice("hal")
            await blunder("hal",2)
            assert await ev("!tutorEvents.some(e=>e.event==='WebAudio'&&fixtureVoices.watcher.includes(e.audio?.base64))")
            print("PASS switching to HAL B through INI save selects and decodes HAL B without a restart.",flush=True)
            await set_voice("off")
            await blunder("watcher",3)
            assert await ev("!tutorEvents.some(e=>e.event==='WebAudio'&&[...fixtureVoices.nicole,...fixtureVoices.hal].includes(e.audio?.base64))")
            assert "narrator-voice = off" in (state_dir/"picochess.ini").read_text()
            print("PASS off restores the original Watcher voice, preserves its entry and saves to the persistent Android INI.",flush=True)
            await set_voice("nicole", "on")
            await blunder("nicole",4)
            # The Watcher announces its mark before Nicole adds the concrete
            # material consequence. No later duplicate Watcher announcement.
            order = await ev("tutorEvents.filter(e=>e.event==='WebAudio').map(e=>fixtureVoices.watcher.includes(e.audio?.base64)?'watcher':fixtureVoices.nicole.includes(e.audio?.base64)?'nicole':'').filter(Boolean)")
            assert order == ["watcher", "nicole"], order
            assert "narrator-watcher-voice = on" in (state_dir/"picochess.ini").read_text()
            print("PASS separate Watcher voice setting: original picker saves, Watcher first, Nicole follows with a separate comment, and analysis stays active.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_AUDIO")=="1":
            await wait("typeof webAudioMode!=='undefined' && webAudioMode==='backend' && document.querySelector('#btn-mute')?.classList.contains('is-visible')")
            assert await ev("!backendAudioMuted && !document.querySelector('#btn-mute').classList.contains('is-muted')")
            await ev("document.querySelector('#btn-mute').click()")
            assert await ev("backendAudioMuted && document.querySelector('#btn-mute').classList.contains('is-muted')")
            await ev("applyWebAudioBackendRemote(true)")
            assert await ev("backendAudioMuted && document.querySelector('#btn-mute').classList.contains('is-muted')")
            await cdp("Page.navigate",url=base+"/")
            await wait("typeof webAudioMode!=='undefined' && webAudioMode==='backend' && document.querySelector('#btn-mute')?.classList.contains('is-visible')")
            assert await ev("!backendAudioMuted && !document.querySelector('#btn-mute').classList.contains('is-muted')")
            print("PASS Android sound on at startup, manual mute survives settings refresh, cold page starts with sound on.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_GAMES"):
            from urllib.parse import urlencode
            starts="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
            e4="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
            query=lambda fen: "/android/games/query?"+urlencode({"action":"get_games","fen":fen})
            assert get(base, query(starts))[0]==403
            before=jsonget(base,query(starts),token)["data"]
            after=jsonget(base,query(e4),token)["data"]
            assert 0<len(before)<=50 and 0<len(after)<=50 and before!=after
            assert all(row["pgn"].startswith("[Event ") for row in before+after)
            await click("#pills-contact-tab")
            await wait("document.querySelectorAll('#GameTable tbody tr').length>5")
            assert await ev("performance.getEntriesByType('resource').every(e=>!e.name.includes(':7778/query'))")
            for width,height in ((384,952),(320,820)):
                await cdp("Emulation.setDeviceMetricsOverride", width=width, height=height,
                          deviceScaleFactor=1, mobile=True)
                await wait("""(()=> {
                    const pane=document.querySelector('#games'), wrap=document.querySelector('#GameTable_wrapper');
                    const rows=[...wrap.querySelectorAll('tbody tr')];
                    if (rows.length!==50 || getComputedStyle(wrap).overflowY!=='visible' ||
                        getComputedStyle(pane).overflowY!=='auto') return false;
                    const before=document.querySelector('#xboardsection').getBoundingClientRect().top;
                    pane.scrollTop=pane.scrollHeight;
                    const p=pane.getBoundingClientRect(), last=rows.at(-1).getBoundingClientRect();
                    const ok = pane.scrollTop>0 && wrap.scrollTop===0 && last.bottom<=p.bottom+1 &&
                      last.top>=p.top && document.querySelector('#xboardsection').getBoundingClientRect().top===before &&
                      document.scrollingElement.scrollHeight<=innerHeight+2;
                    pane.scrollTop=0; return ok;
                })()""")
            print("PASS Games: real Scid results; one scroll area reaches game 50 at both Android widths.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_VIEWPORT") == "1":
            # Startup intentionally displays the engine name. Use the actual
            # New Game action to test clock geometry after that announcement.
            await ev('(async()=>{await fetch("/channel",{method:"POST",body:new URLSearchParams({action:"new_game",pos960:"518"})});return true})()')
            await wait("document.querySelectorAll('#DGTClockText .ctime-l,#DGTClockText .ctime-r').length===2")
            await cdp("Emulation.setDeviceMetricsOverride", width=384, height=952,
                      deviceScaleFactor=1, mobile=True)
            fixed = """(()=>{const b=document.querySelector('#xboardsection').getBoundingClientRect();
                const f=document.querySelector('#pico-footer').getBoundingClientRect();
                return document.scrollingElement.scrollHeight<=innerHeight+2 &&
                  b.top>=0 && b.bottom<innerHeight && f.bottom<=innerHeight+1;})()"""
            await wait(fixed)
            clock_layout = """(()=> {
                const row = document.querySelector('.clock-control-row');
                const main = document.querySelector('.clock-control-main');
                const dgt = document.querySelector('#DGTClockText');
                const digits = [...dgt.querySelectorAll('.ctime-l,.ctime-r')];
                const bounds = row.getBoundingClientRect();
                const buttons = [...row.querySelectorAll('button')].filter(e => e.offsetWidth);
                const firstRow = buttons.filter(e => Math.abs(e.getBoundingClientRect().top -
                    buttons[0].getBoundingClientRect().top) < 8);
                const left = Math.min(...firstRow.map(b=>b.getBoundingClientRect().left));
                const right = Math.max(...firstRow.map(b=>b.getBoundingClientRect().right));
                const dgtBounds = dgt.getBoundingClientRect();
                const boardActions = document.querySelector('#boardButtons').getBoundingClientRect();
                const pgnBounds = document.querySelector('#row-movelist').getBoundingClientRect();
                return row.previousElementSibling.id === 'DGTClockStatus' &&
                    bounds.top - dgtBounds.bottom >= 6 && pgnBounds.top - bounds.bottom >= 6 &&
                    dgtBounds.top >= boardActions.bottom - 1 &&
                    buttons.every(b=> b.getBoundingClientRect().height >= 38) &&
                    getComputedStyle(row.querySelector('.clock-control-spacer')).display === 'none' &&
                    buttons.length >= 5 && Math.abs((left+right-bounds.left-bounds.right)/2) < 5 &&
                    buttons.every(b=> b.getBoundingClientRect().left>=bounds.left-1 &&
                                      b.getBoundingClientRect().right<=bounds.right+1) &&
                    ['center','space-between'].includes(getComputedStyle(main).justifyContent) &&
                    parseFloat(getComputedStyle(dgt).fontSize) >= 25 &&
                    getComputedStyle(dgt).fontWeight === '700' && digits.length === 2 &&
                    digits.every(d=> parseFloat(getComputedStyle(d).fontSize)>=25 &&
                                     getComputedStyle(d).fontWeight === '700' &&
                                     d.scrollWidth <= d.clientWidth + 1);
            })()"""
            await wait(clock_layout)
            await wait("""(()=>{const b=document.querySelector('#btn-mute');
                return b?.querySelector('.pico-speaker') && !b.classList.contains('is-muted') &&
                    b.getAttribute('aria-pressed')==='false' &&
                    getComputedStyle(b.querySelector('.pico-speaker-waves')).display!=='none';})()""")
            await click("#btn-mute")
            await wait("""(()=>{const b=document.querySelector('#btn-mute');
                return b.getAttribute('aria-pressed')==='true' &&
                    getComputedStyle(b.querySelector('.pico-speaker-waves')).display==='none' &&
                    getComputedStyle(b.querySelector('.pico-speaker-slash')).display!=='none' &&
                    getComputedStyle(b,'::after').content==='none';})()""")
            await click("#btn-mute")
            await wait("document.querySelector('#btn-mute').getAttribute('aria-pressed')==='false'")
            await wait("document.querySelectorAll('#DGTClockText .lcd-digits').length===2")
            lcd = await ev("""(()=> {
                const dgt=document.querySelector('#DGTClockText'), previous=dgt.innerHTML;
                dgt.innerHTML='<span class="ctime-l">7:56.08</span><span class="ctime-r">9:12.34</span>';
                return new Promise(resolve=>queueMicrotask(()=>{
                    const digits=new Set();
                    let upright=true;
                    for(const svg of dgt.querySelectorAll('.lcd-digits')){
                        const value=svg.getAttribute('aria-label');
                        [...svg.children].forEach((el,i)=>{
                            upright = upright && !el.getAttribute('transform').includes('skew');
                            if (/[0-9]/.test(value[i])) digits.add(el.getAttribute('d'));
                        });
                    }
                    dgt.innerHTML='<span class="pico-clock-move">  2...   Nc6</span>';
                    const status=document.querySelector('#DGTClockStatus'), oldStatus=status.innerHTML;
                    status.textContent='Brett zurück: New Game!';
                    queueMicrotask(()=>{
                        try { resolve({shapes:digits.size,upright,
                            move:dgt.textContent.replace(/^ +/, ''),
                            matrix:dgt.querySelectorAll('.pico-lcd-matrix').length,
                            moveStyled:!!dgt.querySelector('.pico-lcd-move'),
                            moveStroke:getComputedStyle(dgt.querySelector('.pico-lcd-move svg path')).strokeWidth,
                            statusStroke:getComputedStyle(status.querySelector('svg path')).strokeWidth,
                            contrast:getComputedStyle(dgt.querySelector('.pico-lcd-matrix')).filter,
                            status:status.querySelectorAll('.pico-lcd-matrix').length,
                            size:parseFloat(getComputedStyle(dgt).fontSize)}); }
                        finally { dgt.innerHTML=previous; status.innerHTML=oldStatus; }
                    });
                }));
            })()""")
            assert lcd["shapes"]==10 and lcd["upright"] and lcd["matrix"]==2 and lcd["moveStyled"] and lcd["contrast"]=="contrast(1.22)" and lcd["status"]==4 and lcd["move"]=="2...   Nc6" and lcd["size"]>=30,lcd
            assert lcd["moveStroke"]=="0.05px" and lcd["statusStroke"]=="0.05px",lcd
            for width,height in ((320,820), (384,952), (992,1289), (1322,959)):
                await cdp("Emulation.setDeviceMetricsOverride", width=width, height=height,
                          deviceScaleFactor=1, mobile=True)
                await cdp("Emulation.setEmulatedMedia", features=[
                    {"name":"prefers-reduced-motion", "value":"reduce" if width in (320,992) else "no-preference"}])
                info=await ev("""(async()=> {
                    const dgt=document.querySelector('#DGTClockText'), previous=dgt.innerHTML;
                    const pgn=document.querySelector('#row-movelist');
                    const keys=document.querySelector('.clock-control-row');
                    const waitPaint=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                    const position=()=>[dgt.offsetHeight,keys.getBoundingClientRect().top,pgn.getBoundingClientRect().top];
                    const text='Kein Chessnut gefunden. Brett einschalten und alte Verbindung trennen.';
                    try {
                        await waitPaint();
                        const before=position();
                        dgt.textContent='Engine Setup';
                        await waitPaint();
                        const short=position();
                        const mediumText='Dein Brett ist bereit für den Zug …';
                        dgt.textContent=mediumText;
                        await waitPaint();
                        const medium=dgt.querySelector('.pico-lcd-message');
                        const mediumFits=medium.textContent===mediumText &&
                            !medium.classList.contains('pico-lcd-wrap') &&
                            medium.querySelector('.pico-lcd-track').offsetWidth<=medium.clientWidth+1;
                        const mediumSize=parseFloat(getComputedStyle(medium).fontSize);
                        const moveText='123... Qh7+ (Bxf8=Q)';
                        dgt.innerHTML='<span class="pico-clock-move">'+moveText+'</span>';
                        await waitPaint();
                        const move=dgt.querySelector('.pico-lcd-move');
                        const moveSize=parseFloat(getComputedStyle(move).fontSize);
                        const moveFits=move.textContent===moveText && moveText.length===20 &&
                            !move.classList.contains('pico-lcd-wrap');
                        const movePosition=position();
                        dgt.textContent=text;
                        await waitPaint();
                        const long=position();
                        const m=dgt.querySelector('.pico-lcd-long-message');
                        const track=m.querySelector('.pico-lcd-track');
                        const tokens=[...track.querySelectorAll('.pico-lcd-token')];
                        return {faithful:m.textContent===text,length:text.length,words:tokens.length,
                            lines:new Set(tokens.map(e=>Math.round(e.getBoundingClientRect().top))).size,
                            size:parseFloat(getComputedStyle(m).fontSize),
                            wrap:m.classList.contains('pico-lcd-wrap'),
                            horizontal:getComputedStyle(m).overflowX,
                            overflow:m.scrollWidth-m.clientWidth,
                            before,short,long,mediumFits,moveFits,movePosition,moveSize,mediumSize,
                            analysisButtons:[...document.querySelectorAll(
                                '#engineToggleBtn, #sf18ToggleBtn, #webExploreToggleBtn')]
                                .map(t=>[t.offsetHeight,getComputedStyle(t,'::after').content]),
                            tabWeights:[...document.querySelectorAll('#pills-tab > .nav-item > .nav-link')]
                                .map(t=>getComputedStyle(t).fontWeight)};
                    } finally {dgt.innerHTML=previous;}
                })()""")
                assert info["faithful"] and info["length"]>=60 and info["words"]>=8 and 12<=info["size"]<=19, (width,info)
                assert info["tabWeights"]==["800"]*4, (width,info)
                assert len(info["analysisButtons"])==3, (width,info)
                if width < 768:
                    assert all(h==32 and extension=='""' for h,extension in info["analysisButtons"]), (width,info)
                else:
                    assert all(h>=34 and extension=='none' for h,extension in info["analysisButtons"]), (width,info)
                assert info["mediumFits"] and info["moveFits"] and info["moveSize"]>info["mediumSize"], (width,info)
                assert all(abs(a-b)<=1 for a,b in zip(info["before"],info["movePosition"])), (width,info)
                assert all(abs(a-b)<=1 for a,b in zip(info["before"],info["short"])), (width,info)
                assert info["horizontal"] not in ("auto","scroll") and info["overflow"]<=1, (width,info)
                assert info["lines"] in (1,2) and info["wrap"]==(info["lines"]==2), (width,info)
                if width in (320,384): assert info["lines"]==2, (width,info)
                print(f"PASS {width}px: long text stays complete in {info['lines']} lines, without a scrollbar.",flush=True)
            await cdp("Emulation.setEmulatedMedia", features=[])
            await cdp("Emulation.setDeviceMetricsOverride", width=384, height=952,
                      deviceScaleFactor=1, mobile=True)
            await click("#pills-profile-tab")
            await wait("document.querySelectorAll('#BookTable tbody tr').length>5")
            await wait("""(()=>{const e=document.querySelector('.book-table-scroll');
                const b=document.querySelector('#xboardsection');const y=b.getBoundingClientRect().top;
                e.scrollTop=100;return e.scrollTop>0 && b.getBoundingClientRect().top===y;})()""")
            assert await ev(fixed)
            await click("#bookSelect")
            await wait("document.getElementById('pico-menu-overlay').classList.contains('open')")
            assert await ev("getComputedStyle(document.querySelector('.book-table-scroll'),'::-webkit-scrollbar').width")=="12px"
            await click("#picoOverlayClose")
            await click("#pills-contact-tab")
            await wait("!!document.querySelector('#GameTable')")
            assert await ev(fixed)
            await click("#pills-home-tab")
            for button in ("#engineToggleBtn", "#sf18ToggleBtn"):
                if await ev("document.querySelector("+json.dumps(button)+").textContent.trim()==='SHOW'"):
                    await click(button)
            await wait("""(()=>{const e=document.querySelector('.scroll_engine');
                return e.clientHeight>70 && !document.querySelector('#engineRow').classList.contains('analysis-row-collapsed') &&
                  !document.querySelector('#sf18Row').classList.contains('analysis-row-collapsed');})()""")
            await ev("""(()=>{const e=document.createElement('div');e.style.height='800px';
                e.id='fixture-analysis-overflow';document.querySelector('.scroll_engine').append(e);return true;})()""")
            assert await ev("""(()=>{const e=document.querySelector('.scroll_engine');
                const y=document.querySelector('#xboardsection').getBoundingClientRect().top;
                e.scrollTop=200;return e.scrollTop>0 && document.querySelector('#xboardsection').getBoundingClientRect().top===y;})()""")
            assert await ev(fixed)
            await cdp("Emulation.setDeviceMetricsOverride", width=320, height=820,
                      deviceScaleFactor=1, mobile=True)
            await wait(fixed)
            assert await ev("document.querySelector('.scroll_engine').clientHeight>65")
            await wait(clock_layout)
            await cdp("Emulation.setDeviceMetricsOverride", width=1040, height=680,
                      deviceScaleFactor=1, mobile=True)
            await wait("""(()=> {
                const controls=document.querySelector('.clock-control-row');
                const clock=document.querySelector('#DGTClockText');
                const keys=[...controls.querySelectorAll('.clock-control-main button')].filter(k=>k.offsetWidth);
                const r=controls.getBoundingClientRect();
                const left=Math.min(...keys.map(k=>k.getBoundingClientRect().left));
                const right=Math.max(...keys.map(k=>k.getBoundingClientRect().right));
                return controls.nextElementSibling===clock &&
                    !document.documentElement.classList.contains('pico-clock-stacked-layout') &&
                    r.bottom<=clock.getBoundingClientRect().top + 1 &&
                    keys.length>=5 && keys.every(k=>k.getBoundingClientRect().height>=48) &&
                    Math.abs((left+right-r.left-r.right)/2)<5 &&
                    // The current Android toolbar follows the LCD digit edges.
                    Math.abs(left-document.querySelector('.pico-clock-measure .ctime-l .lcd-digits').getBoundingClientRect().left)<2 &&
                    Math.abs(right-document.querySelector('.pico-clock-measure .ctime-r .lcd-digits').getBoundingClientRect().right)<2;
            })()""")
            print("PASS Android: 320/384 portrait clock controls beneath clock with clearance; landscape keeps original order; fixed board/footer and internal scrolling.",flush=True)
            ws.close()
            return

        if evo or os.getenv("PICO_VERIFY_ANDROID_EBOARDS") == "1":
            async def open_eboard():
                await click("#picoMenuBtn")
                await click("#ovl-system")
                category = ("[...document.querySelectorAll('#ovl-sys-cat-grid button')].find("
                            "x=>/e.?board|schachbrett/i.test(x.textContent))")
                for _ in range(5):
                    if await ev("!!"+category):
                        break
                    await click("#ovl-sys-cat-grid .pico-nav-tile:last-child")
                await wait("!!"+category)
                await ev(category+".click()")
                await wait("document.querySelectorAll('#ovl-sys-sub-content button .pico-sub-tile-label').length==="+str(6 if evo else 5))

            if evo:
                await wait("document.querySelector('#picoFooterDgt')?.textContent.trim()==='Chessnut Evo'")
                # Transport fixture: change the bridge snapshot just as the native app would.
                import chess
                mailbox=state_dir.parent/"chessnut-evo-bridge"/"board.json"
                def publish(revision, mode, fen):
                    temp=mailbox.with_suffix(".tmp")
                    temp.write_text(json.dumps(dict(enabled=True,revision=revision,mode=mode,fen=fen,link=8765)))
                    temp.replace(mailbox)
                await wait("dgtBoardConnected===true")
                for revision, mode, expected in ((2, "error", False),(3,"connected",True)):
                    publish(revision,mode,chess.Board().board_fen() if expected else "")
                    await wait("dgtBoardConnected==="+str(expected).lower())
                await ev("""(()=>{window.tutorEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                    s.onmessage=e=>window.tutorEvents.push(JSON.parse(e.data));window.tutorSocket=s;return true})()""")
                await wait("tutorSocket.readyState===1")
                board=chess.Board()
                lit=mailbox.with_name("confirm.json")
                preview=mailbox.with_name("preview.json")
                async def snapshot(rev, removed=()):
                    scan=board.copy()
                    for square in removed:
                        scan.remove_piece_at(square)
                    publish(rev, "connected", scan.board_fen())
                    await asyncio.sleep(.40)
                await snapshot(4,[chess.E7])
                assert not preview.exists(), "wrong side must not produce a preview"
                await snapshot(5)
                await snapshot(6,[chess.E2,chess.D2])
                assert not preview.exists(), "two pieces must not produce a preview"
                await snapshot(7)
                await snapshot(8,[chess.E2])
                assert not lit.exists(), "piece lift is not an accepted move"
                assert json.loads(preview.read_text()) == dict(link=8765, boardRevision=8, square="e2")
                await snapshot(9)
                assert json.loads(preview.read_text())["boardRevision"]==8, "return leaves no matching preview"
                assert not await ev("window.tutorEvents.some(x=>x.event==='Fen' && x.play==='user')")
                await snapshot(10,[chess.E2])
                assert json.loads(preview.read_text())["boardRevision"]==10
                board.push_uci("e2e4")
                publish(11,"connected",board.board_fen())
                await wait("window.tutorEvents.find(x=>x.event==='Fen' && x.play==='user' && x.move==='e2e4')")
                assert json.loads(lit.read_text()) == dict(link=8765, boardRevision=11, squares=["e2","e4"])
                await wait("window.tutorEvents.find(x=>x.event==='Light' && x.move)")
                reply=await ev("window.tutorEvents.find(x=>x.event==='Light' && x.move).move")
                for _ in range(20):
                    normal=mailbox.with_name("led.json")
                    if normal.exists() and json.loads(normal.read_text())["squares"]==[reply[:2],reply[2:4]]:
                        break
                    await asyncio.sleep(.075)
                else:
                    raise AssertionError("engine response did not reach the ordinary LED mailbox")
                assert json.loads(lit.read_text())["squares"]==["e2","e4"]
                await snapshot(12,[chess.D2])
                assert json.loads(preview.read_text())["boardRevision"]==10, "no preview while engine response is pending"

                await open_eboard()
                select="[...document.querySelectorAll('#ovl-sys-sub-content button')].find(x=>x.querySelector('.pico-sub-tile-label')?.textContent==='Chessnut Evo')"
                assert await ev("!!"+select)
                await ev(select+".click()")
                await wait("location.pathname==='/android/board/chessnut-evo'")
                print("PASS local EVO: public menu route, device name, 64-square snapshot, e2e4, legal-move-only LED confirmation mailbox, engine response, link loss and reconnection.",flush=True)
                ws.close()
                return

            choices = {
                "DGT Bluetooth": "/android/board/dgt-bluetooth",
                "Chessnut": "/android/board/chessnut",
                "Millennium ChessLink (BLE)": "/android/board/millennium",
                "Certabo (USB)": "/android/board/certabo-usb",
            }
            for label, route in choices.items():
                await cdp("Page.navigate",url=base+"/")
                await open_eboard()
                select = ("[...document.querySelectorAll('#ovl-sys-sub-content button')].find("
                          "x=>x.textContent.includes("+json.dumps(label)+"))")
                assert await ev("!!"+select),label
                await ev(select+".click()")
                # A regular Chromium tab has no native Android handler, but it
                # must navigate to precisely the allowlisted route.
                await wait("location.pathname==="+json.dumps(route))
            print("PASS original E-Board picker: four named transports and the touchscreen entry.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_OK_PLAYER") == "1":
            from urllib.parse import urlencode
            import chess
            await cdp("Emulation.setDeviceMetricsOverride",width=1322,height=992,deviceScaleFactor=1,mobile=True)
            await wait("typeof chessground1 !== 'undefined' && !!currentPosition?.fen")
            await ev("""(()=>{
                const clock=document.querySelector('#DGTClockText');
                window.playerClockFrames=[];
                window.playerClockText=[];
                new MutationObserver(()=>{
                    const line=clock.querySelector('.pico-lcd-message');
                    if (!/ok\s+player/i.test(clock.textContent)) return;
                    window.playerClockText.push(clock.textContent.trim());
                    if(line)window.playerClockFrames.push({
                        text:line.textContent.trim(), fit:line.dataset.picoFit,
                        size:getComputedStyle(line).fontSize,
                        matrix:line.querySelectorAll('svg').length,
                        kind:line.classList.contains('pico-lcd-move')?'move':'message'
                    });
                }).observe(clock,{childList:true,subtree:true,characterData:true});
                window.playerClockWire=[];
                const socket=new WebSocket('ws://'+location.host+'/event');
                socket.onmessage=e=>{const x=JSON.parse(e.data);if(x.event==='Clock')playerClockWire.push(x.msg);};
                window.playerClockSocket=socket;
                return true;
            })()""")
            await wait("playerClockSocket.readyState===1")
            assert jsonget(base,CURRENT,token)["confirm"] == "on"
            board=chess.Board()
            board.push_uci("e2e4")
            status, body = await asyncio.to_thread(get,base,"/channel",token,urlencode(
                dict(action="move",source="e2",target="e4",promotion="",fen=board.fen())).encode(),
                {"Content-Type":"application/x-www-form-urlencoded"})
            assert status==200,body
            await wait("playerClockWire.some(t=>/ok\s+player/i.test(t))")
            frames=await wait("playerClockFrames.length && playerClockFrames")
            assert all(x["matrix"]==2 and x["fit"]=="true" and x["size"]=="34px"
                       and x["kind"]=="message" for x in frames),frames
            print("PASS legal move → original OK Player event → normal 34px dot matrix:",frames,flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_TOOLBAR") == "1":
            await cdp("Emulation.setDeviceMetricsOverride", width=384, height=952,
                      deviceScaleFactor=1, mobile=True)
            await wait("typeof chessground1 !== 'undefined' && !!currentPosition?.fen")
            buttons = await ev("""[...document.querySelectorAll(
                '#boardButtons .pico-android-board-controls>button')]
                .filter(x=>x.offsetWidth>0).slice(0,2).map(x=>[x.id,x.querySelector('i')?.className,
                    x.getAttribute('aria-label')])""")
            assert [(x[0],x[1]) for x in buttons] == [
                ("flipOrientationBtn","fa fa-refresh"), ("DgtSyncBtn","fa fa-delicious")], buttons
            assert all(x[2] for x in buttons), buttons
            footer = await ev("""[...document.querySelector('.android-footer-right').children]
                .map(x=>x.id||x.className)""")
            assert footer==["androidBoardDesignBtn","btn-mute","footer-version"],footer
            assert await ev("""(()=>{
                const b=document.getElementById('showArtworkBtn');
                window.picoSetArtworkAvailable(true);
                const r=b.getBoundingClientRect(), f=document.getElementById('pico-footer').getBoundingClientRect();
                const palette=document.getElementById('androidBoardDesignBtn'), ps=getComputedStyle(palette), bs=getComputedStyle(b);
                const icon=b.querySelector('i').getBoundingClientRect();
                const ok=!!b.closest('#pico-footer') && !b.innerText.trim() &&
                    bs.color===ps.color && bs.borderRadius===ps.borderRadius &&
                    bs.borderColor===ps.borderColor && bs.backgroundColor===ps.backgroundColor &&
                    r.width===palette.getBoundingClientRect().width && r.height===palette.getBoundingClientRect().height &&
                    icon.width>=22 && icon.height>=22 &&
                    b.querySelector('i')?.classList.contains('fa-picture-o') &&
                    !!b.title && r.width>0 && r.top>=f.top && r.bottom<=f.bottom+1 &&
                    r.left>=f.left && r.right<=f.right+1 && getComputedStyle(b).position!=='fixed';
                window.picoSetArtworkAvailable(false);
                return ok && b.hidden;
            })()"""), "Artwork must be an icon with tooltip in the footer"
            assert await ev("""(()=>{
                const b=document.getElementById('btn-mute'),svg=b.querySelector('svg');
                const w=svg.getBoundingClientRect().width, bw=b.clientWidth;
                return !bw || Math.abs(w/bw-.78)<.025;
            })()""")
            assert await ev("""(()=>{const b=document.getElementById('androidBoardDesignBtn');
                const svg=b.querySelector('svg'),r=svg.getBoundingClientRect();
                return !b.closest('#boardButtons') && b.innerText.trim()==='' &&
                  r.width>=22 && r.height>=22 &&
                  b.classList.contains('pico-clock-action') &&
                  getComputedStyle(b).boxShadow==='none' &&
                  new Set([...svg.querySelectorAll('circle')].map(c=>c.getAttribute('r'))).size>1 &&
                  getComputedStyle(svg).fill===getComputedStyle(b).color;})()""")
            await click("#androidEboardStatus")
            await wait("""document.getElementById('pico-menu-overlay').classList.contains('open') &&
                document.getElementById('ovl-sys-cat-grid').style.display==='none' &&
                document.getElementById('ovl-sys-sub-content').innerText.includes('Chessnut')""")
            assert await ev("""['Chessnut','DGT Bluetooth','Millennium ChessLink (BLE)','Certabo (USB)']
                .every(name=>document.getElementById('ovl-sys-sub-content').innerText.includes(name))""")
            await ev("window.picoOverlay.close()")
            battery = await ev("""(()=>{
                const node=document.getElementById('picoFooterBattery');
                const oldInfo=window._picoSystemInfo, oldConnected=dgtBoardConnected;
                window._picoSystemInfo={battery:'100%'};
                dgtBoardConnected=true;updateDgtBatteryStatus();
                const full=!node.hidden && node.querySelector('.footer-battery-text').textContent==='100%';
                dgtBoardConnected=false;updateDgtBatteryStatus();
                const disconnected=node.hidden;
                dgtBoardConnected=true;window._picoSystemInfo.battery='N/A';updateDgtBatteryStatus();
                const unavailable=node.hidden;
                window._picoSystemInfo=oldInfo; dgtBoardConnected=oldConnected; updateDgtBatteryStatus();
                return [full,disconnected,unavailable];
            })()""")
            assert battery == [True,True,True], battery

            assert await ev("""[...document.querySelectorAll('#boardButtons .pico-board-outline')]
                .filter(s=>Math.abs(s.getBoundingClientRect().width-23)<.1 &&
                  getComputedStyle(s).strokeWidth==='2.05px').length===6""")
            assert await ev("getComputedStyle(document.querySelector('#DgtSyncBtn i')).display") == "none"
            await ev("document.documentElement.classList.add('pico-boox-reading')")
            assert float((await ev("getComputedStyle(document.querySelector('#DgtSyncBtn i')).fontSize"))[:-2]) > 25
            assert await ev("getComputedStyle(document.querySelector('#DgtSyncBtn svg')).display") == 'none'
            await ev("document.documentElement.classList.remove('pico-boox-reading')")
            ori = await ev("chessground1.state.orientation")
            fen = await ev("currentPosition.fen")
            await click("#flipOrientationBtn")
            assert await ev("chessground1.state.orientation") != ori
            assert await ev("currentPosition.fen") == fen
            await click("#flipOrientationBtn")
            assert await ev("chessground1.state.orientation") == ori
            file = state_dir/"picochess.ini"
            async def menu_pick(icon, label):
                await click("#picoMenuBtn")
                await click("#ovl-display")
                await wait("document.getElementById('pico-menu-overlay').classList.contains('open')")
                sel = "[...document.querySelectorAll('#ovl-disp-tile-grid button')].find(x=>x.textContent.includes("+json.dumps(icon)+"))"
                await wait("!!"+sel)
                await ev(sel+".click()")
                option = "[...document.querySelectorAll('#ovl-disp-sub-content button')].find(x=>x.textContent.trim()==="+json.dumps(label)+")"
                await wait("!!"+option)
                await ev(option+".click()")
                await wait("!document.getElementById('pico-menu-overlay').classList.contains('open')")
            old_color = await ev("getCurrentBoardTheme()")
            await click("#androidBoardDesignBtn")
            await wait("getCurrentBoardTheme()!=="+str(old_color))
            assert not await ev("document.getElementById('pico-menu-overlay').classList.contains('open')")
            await menu_pick("🎨", "Green")
            await wait("document.getElementById('xboardsection').classList.contains('green')")
            await wait("!![...document.styleSheets].find(x=>x.href?.includes('theme_green.css'))")
            await menu_pick("♟", "Neo")
            await wait("document.getElementById('xboardsection').classList.contains('neo')")
            assert "web-board-theme = green" in file.read_text() and "pieces = neo" in file.read_text()
            assert await ev("currentPosition.fen") == fen
            await cdp("Emulation.setDeviceMetricsOverride", width=320, height=820,
                      deviceScaleFactor=1, mobile=True)
            await wait("innerWidth===320")
            assert await ev("""[...document.querySelectorAll(
                '#boardButtons .pico-android-board-controls>button')]
                .filter(x=>x.offsetWidth>0).every(x=>{const r=x.getBoundingClientRect();
                    return r.x>=0&&r.right<=innerWidth+1&&r.height>=41;})""")
            assert await ev("""Array.from(document.querySelectorAll(
                '#androidEboardStatus,.android-footer-right>*')).every(x=>{
                const r=x.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1&&r.width>0;})""")
            assert await ev("""(()=>{
                const label=document.getElementById('picoFooterDgt'), old=label.textContent;
                const button=document.getElementById('showArtworkBtn'), foot=document.querySelector('.footer-version');
                const av=document.getElementById('picoFooterAndroidVersion'), oldVersion=av.textContent;
                av.textContent=' · A 0.1.130';
                label.textContent='Chessnut Evo';
                window.picoSetArtworkAvailable(true);
                const r=label.getBoundingClientRect(), br=button.getBoundingClientRect();
                const f=foot.getBoundingClientRect(), right=document.querySelector('.android-footer-right').getBoundingClientRect();
                const ok=label.scrollWidth<=label.clientWidth+1 && label.scrollHeight<=label.clientHeight+1 &&
                    r.right<=br.left && f.right<=innerWidth+1 && right.left>=br.right &&
                    getComputedStyle(label).whiteSpace==='nowrap' && foot.textContent.startsWith('Pico ') &&
                    foot.title.includes('Android 0.1.7');
                label.textContent=old; av.textContent=oldVersion;
                window.picoSetArtworkAvailable(false);
                return ok;
            })()"""), "Full Chessnut Evo status must fit alongside Artwork and both version numbers"

            if os.getenv("PICO_FOOTER_SCREENSHOT"):
                from base64 import b64decode
                await cdp("Emulation.setDeviceMetricsOverride", width=360, height=920,
                          deviceScaleFactor=2, mobile=True)
                await wait("innerWidth===360")
                await ev("document.getElementById('picoFooterDgt').textContent='Chessnut Evo';document.getElementById('picoFooterDgt').classList.add('footer-connected');document.getElementById('picoFooterAndroidVersion').textContent=' · A 0.1.130';window.picoSetArtworkAvailable(true)")
                shot=await cdp("Page.captureScreenshot",format="png",fromSurface=True)
                Path(os.getenv("PICO_FOOTER_SCREENSHOT")).write_bytes(b64decode(shot["data"]))
                await ev("window.picoSetArtworkAvailable(false)")
                await cdp("Emulation.setDeviceMetricsOverride", width=320, height=820,
                          deviceScaleFactor=1, mobile=True)
            assert await ev("""Array.from(document.querySelectorAll(
                '#boardButtons .pico-android-board-controls > button > svg.pico-board-outline')).filter(i=>i.getBoundingClientRect().width>0)
                .every(i=>{const a=i.getBoundingClientRect(),b=i.parentElement.getBoundingClientRect();
                    return a.height>=22 && b.height>=41 &&
                        Math.abs((a.left+a.right)-(b.left+b.right))<=1 &&
                        Math.abs((a.top+a.bottom)-(b.top+b.bottom))<=1;})""")
            assert await ev("""(async()=>{
                const clock=document.getElementById('DGTClockStatus'), original=clock.innerHTML;
                clock.textContent='DGT_BT_23039';
                await new Promise(resolve=>requestAnimationFrame(resolve));
                let intact=clock.querySelectorAll('svg.pico-lcd-matrix').length===1 &&
                    clock.querySelector('.pico-lcd-original')?.textContent==='DGT_BT_23039';
                clock.textContent='Module_2§OK';
                await new Promise(resolve=>requestAnimationFrame(resolve));
                let mixed=clock.querySelectorAll('svg.pico-lcd-matrix').length===2 &&
                    clock.textContent==='Module_2§OK';
                clock.innerHTML=original;
                return intact&&mixed;
            })()""")
            weight = await ev("""(async()=>{
                const clock=document.getElementById('DGTClockText'), status=document.getElementById('DGTClockStatus');
                const old=clock.innerHTML, oldStatus=status.innerHTML;
                try {
                    clock.innerHTML='<span class="pico-clock-move">10... O-O</span>';
                    status.textContent='Engine Setup';
                    await new Promise(resolve=>requestAnimationFrame(resolve));
                    const move=clock.querySelector('.pico-lcd-move svg path');
                    const ordinary=status.querySelector('svg path');
                    return {
                        stroke:getComputedStyle(move).strokeWidth,
                        ordinary:getComputedStyle(ordinary).strokeWidth,
                        separatedFullerDots:[move,ordinary].every(p=>p.getAttribute('d').includes('h.28a.30 .30')),
                        sameFont:getComputedStyle(move.closest('.pico-lcd-message')).fontSize===getComputedStyle(ordinary.closest('.pico-lcd-message')).fontSize,
                        text:clock.textContent,
                        segments:clock.querySelectorAll('.lcd-digits').length
                    };
                } finally {
                    clock.innerHTML=old;status.innerHTML=oldStatus;
                }
            })()""")
            assert weight=={"stroke":"0.05px","ordinary":"0.05px","separatedFullerDots":True,"sameFont":True,"text":"10... O-O","segments":0},weight
            print("PASS clock: move and message dots share one stronger weight.",flush=True)
            limits = await ev("""(async()=>{
                const clock=document.getElementById('DGTClockText'), status=document.getElementById('DGTClockStatus');
                const old=clock.innerHTML, oldStatus=status.innerHTML, values=[];
                try{
                    for(const [move,count] of [[true,20],[true,21],[false,40],[false,41]]){
                        const target=move?clock:status, body='W'.repeat(count);
                        if(move)target.innerHTML='<span class="pico-clock-move">'+body+'</span>';
                        else target.textContent=body;
                        await new Promise(resolve=>requestAnimationFrame(resolve));
                        const line=target.querySelector('.pico-lcd-message');
                        values.push([line.dataset.picoFit,line.textContent.length,!!line.querySelector('svg')]);
                    }
                    return values;
                }finally{clock.innerHTML=old;status.innerHTML=oldStatus;}
            })()""")
            assert limits==[["true",20,True],["false",21,True],
                            ["true",40,True],["false",41,True]],limits
            print("PASS clock: 20/40 glyph fitting boundaries preserve full text.",flush=True)
            for w,h, minw,maxw,button_h,icon_px,stacked in (
                (384,952,41,43,38,16,True), (1322,992,65,67,54,26,False),
                (992,1289,43,67,54,26,False),
            ):
                await cdp("Emulation.setDeviceMetricsOverride",width=w,height=h,
                          deviceScaleFactor=1,mobile=True)
                await wait("innerWidth==="+str(w)+" && document.documentElement.classList.contains('pico-clock-stacked-layout')==="+str(stacked).lower())
                await wait("!!document.querySelector('.pico-clock-measure .lcd-digits') && !!document.querySelector('.pico-clock-header').style.getPropertyValue('--pico-clock-digit-inset')")
                control = await ev("""(async()=>{
                    const row=document.querySelector('.clock-control-row');
                    const main=document.querySelector('.clock-control-main');
                    const buttons=[...main.querySelectorAll('button')].filter(el=>el.offsetWidth);
                    const clock=document.querySelector('#DGTClockText'), previous=[...clock.childNodes];
                    const frame=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                    const edge=()=>[buttons[0].getBoundingClientRect().left,buttons.at(-1).getBoundingClientRect().right];
                    try {
                        clock.innerHTML='<span class="ctime-l">0:05.00</span><i class="fa fa-sort"></i><span class="ctime-r">0:05.00</span>';
                        await frame();
                        const digits=[...clock.querySelectorAll('.lcd-digits')].map(e=>e.getBoundingClientRect());
                        const atTime=edge();
                        clock.textContent='Position OK';
                        await frame();
                        const atMessage=edge();
                        return {stacked:row.previousElementSibling?.id==='DGTClockStatus',
                            spacing:getComputedStyle(main).justifyContent,
                            digitEdges:[digits[0].left,digits[1].right], atTime, atMessage,
                            buttons:buttons.map(b=>[b.offsetWidth,b.offsetHeight,
                                parseFloat(getComputedStyle(b.querySelector('i')||b).fontSize),
                                b.getBoundingClientRect().top,b.getBoundingClientRect().left,
                                b.getBoundingClientRect().right])};
                    } finally {clock.replaceChildren(...previous);}
                })()""")
                buttons=control["buttons"]
                assert control["stacked"]==stacked and control["spacing"]=="space-between",control
                assert len(buttons)==5 and len({b[3] for b in buttons})==1,control
                assert all(minw<=b[0]<=maxw and b[1]==button_h and b[2]==icon_px for b in buttons),control
                assert all(abs(a-b)<2 for a,b in zip(control["atTime"],control["digitEdges"])),control
                assert all(abs(a-b)<1 for a,b in zip(control["atTime"],control["atMessage"])),control
                gaps=[right[4]-left[5] for left,right in zip(buttons,buttons[1:])]
                assert min(gaps)>0 and max(gaps)-min(gaps)<1,control
                switches=await ev("""[...document.querySelectorAll('#engineToggleBtn,#sf18ToggleBtn,#webExploreToggleBtn')].map(b=>{
                    const cs=getComputedStyle(b), hit=getComputedStyle(b,'::after');
                    return [cs.minWidth,cs.minHeight,hit.top,hit.left];
                })""")
                assert len(switches)==3,switches
                if stacked:
                    assert switches==[["38px","32px","-4px","-2px"]]*3,switches
                    assert await ev("""[...document.querySelectorAll('.clock-control-main button')]
                       .filter(b=>b.offsetWidth).every(b=>{
                           const r=b.getBoundingClientRect(), left=(r.left+r.right)/2;
                           return document.elementFromPoint(left,r.top-2)?.closest('button')===b &&
                                  document.elementFromPoint(left,r.bottom+2)?.closest('button')===b;
                       })""")
                else:
                    assert all(x[:2]!=["38px","29px"] for x in switches),switches
            print("PASS Android clock controls: 42×38 stacked, 66×54 wide with 26px icons, aligned to LCD digits without jumping on messages; compact mode switches only on narrow screens.",flush=True)
            for w,h in [(1322,992),(384,952)]:
                await cdp("Emulation.setDeviceMetricsOverride",width=w,height=h,deviceScaleFactor=1,mobile=True)
                await wait("innerWidth==="+str(w))
                arrows=await ev("""(async()=>{
                    const board=chessground1, original=[...board.state.drawable.shapes], results=[];
                    try {
                        for(const [orig,dest,brush] of [['e2','e4','yellow'],['e7','e6','yellow'],['b2','e5','yellow'],['e2','e4','green']]){
                            board.setShapes([{orig,dest,brush}]);
                            await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
                            const line=[...document.querySelectorAll('#board svg line[marker-end]')].find(l=>l.getAttribute('cgHash')===orig+dest+brush);
                            const marker=line.ownerSVGElement.querySelector(line.getAttribute('marker-end').slice(4,-1));
                            const path=marker.querySelector('path');
                            const expectedTip=brush==='yellow'?[3.05,2.01]:[3,2];
                            const tip=path.getPointAtLength(4+Math.hypot(expectedTip[0],expectedTip[1]-4));
                            const w=Number(line.getAttribute('stroke-width')), bounds=board.state.dom.bounds();
                            const centers=s=>{
                                const x=s.charCodeAt(0)-97, y=8-Number(s[1]), flip=board.state.orientation==='black';
                                return [(flip?7-x+.5:x+.5)*bounds.width/8,(flip?7-y+.5:y+.5)*bounds.height/8];
                            };
                            const [sx,sy]=centers(orig),[tx,ty]=centers(dest);
                            const f=a=>Number(line.getAttribute(a)), diff=path.getBBox().width-expectedTip[0],
                                angle=Math.atan2(f('y2')-f('y1'),f('x2')-f('x1')),
                                dx=(tip.x-Number(marker.getAttribute('refX')))*w,
                                dy=(tip.y-Number(marker.getAttribute('refY')))*w;
                            const paint=line.style.getPropertyValue('--pico-engine-arrow-stroke');
                            const grad=paint ? document.getElementById(paint.match(/#([^)]*)/)[1]) : null;
                            const fade=grad ? [...grad.children].map(stop=>[stop.getAttribute('offset'),+getComputedStyle(stop).stopOpacity]) : null;
                            results.push({brush,shape:Math.abs(diff),fade,
                                followsLine:!!grad && ['x1','y1','x2','y2'].every(k=>grad.getAttribute(k)===line.getAttribute(k)),
                                headFill:getComputedStyle(path).fill,
                                origin:Math.hypot(f('x1')-sx,f('y1')-sy),
                                target:Math.hypot(f('x2')+dx*Math.cos(angle)-dy*Math.sin(angle)-tx,
                                                  f('y2')+dx*Math.sin(angle)+dy*Math.cos(angle)-ty)});
                        }
                        return results;
                    } finally { board.setShapes(original); }
                })()""")
                assert len(arrows)==4 and all(e["shape"]<.02 and e["origin"]<.6 for e in arrows),arrows
                assert all(e["target"]<.15 and e["fade"]==[["0%",.22],["22%",.45],["45%",.85],["58%",1]]
                           and e["followsLine"] and e["headFill"]=="rgb(32, 36, 49)"
                           for e in arrows if e["brush"]=="yellow"),arrows
                assert arrows[-1]["brush"]=="green" and arrows[-1]["fade"] is None,arrows
            speaker=await ev("""(()=>{
                const s=document.querySelector('#btn-mute .pico-speaker'), p=document.querySelector('.pico-board-design-icon');
                return [Math.round(s.getBoundingClientRect().width/s.parentElement.clientWidth*100),
                        getComputedStyle(s).strokeWidth,getComputedStyle(s).stroke,getComputedStyle(p).fill];
            })()""")
            assert 77<=speaker[0]<=79 and speaker[1]=="1.55px" and speaker[2]==speaker[3],speaker
            print("PASS Android engine arrow: faded shaft only; rendered tip and origin at square centers; other arrows and speaker intact.",flush=True)
            print("PASS Android footer: Palette → Audio → Version; original E-Board picker; battery shown only on supported connection; view flip; 320px.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_TUTOR") == "1":
            from urllib.parse import urlencode
            from base64 import b64encode
            from tarfile import open as tar_open
            import chess

            async def post_action(**data):
                status, body = await asyncio.to_thread(
                    get, base, "/channel", token, urlencode(data).encode(),
                    {"Content-Type": "application/x-www-form-urlencoded"},
                )
                assert status == 200, (data, status, body)

            await ev("""(()=>{window.tutorEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.tutorEvents.push(JSON.parse(e.data));window.tutorSocket=s;return true})()""")
            await wait("tutorSocket.readyState===1")
            await post_action(action="picotutor", tutor="watcher", val="1")
            await wait("window.tutorEvents.some(e=>e.event==='TutorWatch'&&e.settings?.tutor_watcher)")
            await post_action(action="picotutor", tutor="coach", val="on")
            await wait("window.tutorEvents.some(e=>e.event==='TutorWatch'&&e.settings?.tutor_coach==='on')")
            board = chess.Board("k6r/8/4p3/8/8/8/8/K3Q3 w - - 0 1")
            await post_action(action="set_position", fen=board.fen())
            await wait("String(currentPosition.fen).startsWith("+json.dumps(board.board_fen())+")")
            print("Tutor fixture initialised; waiting for real analysis.", flush=True)
            await wait("window.tutorEvents.some(e=>e.event==='Analysis'&&e.analysis?.source==='tutor'&&String(e.analysis?.fen).startsWith("+json.dumps(board.board_fen())+")&&Math.max(...(e.analysis?.lines||[]).map(l=>+l.depth||0))>=17)")
            after = board.copy()
            after.push_uci("e1h1")
            await post_action(action="move", source="e1", target="h1", promotion="", fen=after.fen())
            await wait("window.tutorEvents.some(e=>e.event==='Fen'&&e.mistakes?.some(m=>m.nag==='??'&&m.user_move==='Qh1+'))")
            with tar_open(PAYLOAD) as archive:
                bad_audio=b64encode(archive.extractfile("talker/voices/en/christina/verybadmove.ogg").read()).decode("ascii")
            await wait("window.tutorEvents.some(e=>e.event==='WebAudio'&&e.audio?.base64==="+json.dumps(bad_audio)+")")
            await wait("String(currentPosition.fen).startsWith('k7/8/4p3/8/8/8/8/K6r')")
            await post_action(action="take_back")
            await wait("String(currentPosition.fen).startsWith("+json.dumps(after.board_fen())+")")
            await post_action(action="take_back")
            await wait("String(currentPosition.fen).startsWith("+json.dumps(board.board_fen())+")")
            print("PASS PicoTutor Watcher flags and speaks the queen blunder; Takeback restores position.", flush=True)
            if await ev("Array.from(document.querySelectorAll('#tutorMistakeList li')).some(li=>li.textContent.includes('h1+??'))"):
                print("NOTE upstream Watcher retains the undone move in its review list.", flush=True)
            await click("#picoMenuBtn")
            await click("#ovl-tutor")
            assert await ev("""[...document.querySelectorAll('#ovl-tutor-tile-grid button')].find(
                b=>b.querySelector('.pico-sub-tile-label')?.textContent.endsWith('Coach')).click() === undefined""") is True
            await wait("[...document.querySelectorAll('#ovl-tutor-sub-content button')].some(b=>b.textContent==='Brain')")
            await ev("[...document.querySelectorAll('#ovl-tutor-sub-content button')].find(b=>b.textContent==='Brain').click()")
            await wait("window.tutorEvents.some(e=>e.event==='TutorWatch'&&e.settings?.tutor_coach==='brain')")
            await wait("window.tutorEvents.some(e=>e.event==='BrainHint'&&e.squares?.includes('e1'))")
            print("PASS original Coach Brain menu control produces a real queen-piece hint for the restored position.", flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_DGT") == "1":
            import chess
            root = state_dir.parent/"dgt-bridge"
            sys_info = jsonget(base,INFO,token)
            assert sys_info["has_board"] and prior["board_type"]=="dgt", (sys_info,prior)
            await wait("document.querySelector('#picoFooterDgt')?.classList.contains('footer-connected')")
            await ev("""(()=>{window.dgtEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.dgtEvents.push(JSON.parse(e.data));window.dgtSocket=s;return true})()""")
            await wait("dgtSocket.readyState===1")
            board=chess.Board()
            board.push_uci("e2e4")
            temp=root/"temp.json"
            temp.write_text(json.dumps(dict(enabled=True, revision=2, mode="connected", fen=board.board_fen())))
            temp.replace(root/"board.json")
            await wait("window.dgtEvents.find(x=>x.event==='Fen' && x.play==='user' && x.move==='e2e4')")
            await wait("window.dgtEvents.find(x=>x.event==='SystemInfo' && x.msg?.pending_engine_move)")
            print("PASS original Android DGT board: physical FEN e2e4, native Stockfish reply requested on board.",flush=True)
            ws.close()
            return

        if any(os.getenv(k)=="1" for k in ("PICO_VERIFY_RETRO_LIFT","PICO_VERIFY_RETRO_START")):
            import chess
            async def post(**fields):
                params=json.dumps(fields)
                rc=await ev('fetch("/channel",{method:"POST",body:new URLSearchParams('+params+
                            ')}).then(r=>r.status)')
                assert rc==200, (fields,rc)
            root=state_dir.parent/"chessnut-bridge"
            log=state_dir/"retro-gestures.log"
            def count():
                return len(log.read_text().splitlines()) if log.exists() else 0
            board=chess.Board()
            def snapshot(revision, position):
                temp=root/"temp.json"
                temp.write_text(json.dumps(dict(enabled=True, revision=revision, mode="connected",
                    device="Chessnut GO", fen=position.board_fen())))
                temp.replace(root/"board.json")
            async def expect_toggles(want):
                for _ in range(40):
                    if count()>=want:break
                    await asyncio.sleep(.2)
                assert count()==want, (want,count())
            await wait("document.querySelector('#picoFooterDgt').classList.contains('footer-connected')")
            (state_dir/"folder-grant.fixture").touch()
            await wait('fetch("/android/retro",{cache:"no-store"}).then(r=>r.json()).then(o=>o.count)')
            await post(action="rdisplay",val="on")
            for _ in range(40):
                if jsonget(base,CURRENT,token).get("rdisplay")=="on":break
                await asyncio.sleep(.2)
            else: raise AssertionError("Retro artwork setting did not enable")
            stock,= [e for e in jsonget(base,ENGINES,token)["engines"] if e["category"]=="modern"]
            lifted=board.copy()
            lifted.remove_piece_at(chess.E2)
            snapshot(2,lifted)
            await asyncio.sleep(.45)
            snapshot(3,board)
            await asyncio.sleep(.7)
            assert count()==0, "Stockfish must not switch views"
            startup_check=os.getenv("PICO_VERIFY_RETRO_START")=="1"
            if startup_check:
                await ev("""(()=>{window.clockStartEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                    s.onmessage=e=>window.clockStartEvents.push(JSON.parse(e.data));window.clockStartSocket=s;return true})()""")
                await wait("clockStartSocket.readyState===1")
                # A non-starting placement stays on the board through the switch.
                old=board.copy()
                old.push_uci("e2e4")
                old.push_uci("e7e5")
                snapshot(4,old)
                await asyncio.sleep(.35)
                await ev("window.clockStartEvents.length=0;true")
            amsterd,= [e for e in jsonget(base,ENGINES,token)["engines"] if e["category"]=="retro"]
            await post(action="new_engine",file=amsterd["file"],level="Level 1 - 5s move")
            for _ in range(70):
                if jsonget(base,CURRENT,token).get("engine_file","").endswith("/mame/amsterd"):break
                await asyncio.sleep(.2)
            else: raise AssertionError("Retro did not become ready")
            if os.getenv("PICO_VERIFY_SESSION_PAUSE_RETRO")=="1":
                route='/android/session'
                wire=state_dir/'retro-wire.log'
                previous=wire.read_text().count('stop\n')
                before=jsonget(base,route,token)
                for value in (True,False):
                    code,body=get(base,route,token,json.dumps({'paused':value}).encode(),{'Content-Type':'application/json'})
                    assert code==200,(code,body)
                    response=json.loads(body)
                    assert response['paused']==value and response['fen']==before['fen']
                assert wire.read_text().count('stop\n')==previous,'Native pause must not force a retro bestmove'
                assert (state_dir/'retro-pause.log').read_text().splitlines()==['True','False']
                print('PASS MAME fixture: native pause/resume requested without UCI stop or position change.',flush=True)
            if startup_check:
                await wait("clockStartEvents.some(e=>e.event==='Clock' && /set pieces/i.test(e.msg))")
                await asyncio.sleep(2.4)
                setup_stayed = await ev("/set pieces/i.test(document.querySelector('#DGTClockText').textContent)")
                wrong=board.copy()
                wrong.set_piece_at(chess.F5, chess.Piece(chess.PAWN,chess.BLACK))
                snapshot(5,wrong)
                await wait("clockStartEvents.some(e=>e.event==='Clock' && /clear f5/i.test(e.msg))")
                await wait("computerMoveArrow==='f5f5'")
                await asyncio.sleep(2.4)
                clear_stayed = await ev("/clear f5/i.test(document.querySelector('#DGTClockText').textContent)")
                await ev("window.clockStartEvents.length=0;true")
                snapshot(6,board)
                await wait("clockStartEvents.some(e=>e.event==='Clock' && /ctime-l/.test(e.msg))")
                await wait("clockStartEvents.some(e=>e.event==='Clear')")
                await asyncio.sleep(.2)
                shape_cleared = await ev("computerMoveArrow!=='f5f5' && !chessground1.state.drawable.shapes.some(x=>x.orig==='f5')")
                assert setup_stayed and clear_stayed and shape_cleared, (setup_stayed, clear_stayed, shape_cleared)
                assert count()==0, "A cached mismatch or its correction must not toggle artwork"
                print("PASS MAME correction: Set Pieces and Clear F5 survive clock updates; corrected board clears shape and restores times.",flush=True)
                ws.close()
                return
            await asyncio.sleep(.7)
            for cycle in range(2):
                snapshot(4+cycle*2,lifted)
                await asyncio.sleep(.45)
                snapshot(5+cycle*2,board)
                await expect_toggles(cycle+1)
            assert not jsonget(base,INFO,token).get("game_started"), "Lift/return must not play a move"
            print("PASS original physical lift-and-return: no Stockfish toggle, two Retro toggles, no move played.",flush=True)
            ws.close()
            return

        if os.getenv("PICO_VERIFY_ANDROID_GO") == "1":
            import chess
            root = state_dir.parent/"chessnut-bridge"
            def snapshot(rev, board, mode="connected"):
                target = root/"board.json"
                temp = root/"temp.json"
                temp.write_text(json.dumps(dict(enabled=True, revision=rev, mode=mode,
                    device="Chessnut GO", fen=board.board_fen())))
                temp.replace(target)
            sys_info = jsonget(base,INFO,token)
            assert sys_info["has_board"], sys_info
            await ev("""(()=>{window.goMoves=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.goMoves.push(JSON.parse(e.data));window.goSocket=s;return true})()""")
            await wait("goSocket.readyState===1")
            board=chess.Board()
            # Preserve the original Clock event channel, including after a
            # competing startup display. Simulate a search then a failed scan.
            target=root/"board.json"
            target.write_text(json.dumps(dict(enabled=True, revision=20, mode="search",
                detail="Searching for Chessnut Go …")))
            await wait("document.querySelector('#DGTClockText').textContent.includes('Searching for Chessnut')")
            await ev("window.goMoves.length=0;true")
            await wait("""new Set(window.goMoves.filter(e=>e.event==='Clock' &&
                e.msg.includes('Searching for Chessnut')).map(e=>e.msg.at(-1))).size>=3""")
            target.write_text(json.dumps(dict(enabled=True, revision=21, mode="error",
                detail="Chessnut Go not connected")))
            await wait("document.querySelector('#DGTClockText').textContent.includes('Chessnut not connected')")
            snapshot(22,board)
            await wait("document.querySelector('#picoFooterDgt').classList.contains('footer-connected')")
            await wait("document.querySelector('#DGTClockText .ctime-l') !== null")
            print("PASS original clock: repeated search text, disconnected text, and clock restored after reconnect.",flush=True)
            board.push_uci("e2e4")
            snapshot(2,board)
            file=root/"led.json"
            for _ in range(70):
                if file.exists():
                    squares=json.loads(file.read_text()).get("squares")
                    if len(squares)==2:
                        break
                await asyncio.sleep(.2)
            else:
                raise AssertionError(("Engine reply not sent to LEDs",file.read_text() if file.exists() else None))
            expected="".join(squares)
            move=chess.Move.from_uci(expected)
            assert move in board.legal_moves,move
            board.push(move)
            snapshot(3,board)
            event=await wait("window.goMoves.find(x=>x.event==='Fen' && x.play==='computer' && x.move)")
            assert event["move"]==expected,event
            for _ in range(50):
                if json.loads(file.read_text()).get("squares")==[]:
                    break
                await asyncio.sleep(.2)
            else:
                raise AssertionError("Board confirmation did not clear LEDs")
            print("PASS original Android board: physical FEN e2e4, native Stockfish reply "+move.uci()+", guide LEDs and physical confirmation",flush=True)
            ws.close()
            return
        await click("#picoMenuBtn")
        await click("#ovl-engine")
        await wait("window._picoEngineCatalogsLoaded")
        assert await ev("document.querySelector('[data-engine-category=favorites]').disabled")
        assert not await ev("document.querySelector('[data-engine-category=special]').disabled")
        assert not await ev("document.querySelector('[data-engine-category=retro]').disabled")
        if os.getenv("PICO_VERIFY_RETRO") == "1":
            assert get(base,"/android/retro")[0] == 403
            await click("[data-engine-category=retro]")
            await wait("!!document.querySelector('#android-retro-roms') && !!document.querySelector('#android-retro-artwork')")
            assert await ev("document.querySelector('#android-retro-roms').getAttribute('href')") == "/android/retro/choose-roms"
            assert await ev("document.querySelector('#android-retro-artwork').getAttribute('href')") == "/android/retro/choose-artwork"
            assert not (state_dir/"retro-wire.log").exists()
            (state_dir/"folder-grant.fixture").touch()
            await ev("window.dispatchEvent(new Event('picoRetroFoldersChanged'))")
            await wait("document.querySelector('#ovl-engine-list .pico-engine-picker-item')?.textContent.includes('Amsterdam')")
            options=jsonget(base,ENGINES,token)["engines"]
            assert [(e["profile_id"],e["category"]) for e in options if e["category"]=="retro"]==[("mame/amsterd","retro")],options
            async def clock_key(key):
                await ev('fetch("/channel",{method:"POST",body:new URLSearchParams({action:"clockbutton",button:'
                         +str(key)+'})}).then(r=>r.ok)')
                await asyncio.sleep(.2)

            face="document.querySelector('#DGTClockText').textContent.trim()"
            await clock_key(4)
            for _ in range(8):
                if (await ev(face)).lower()=="engine":
                    break
                await clock_key(3)
            await wait(face+'.toLowerCase()==="engine"')
            await clock_key(4)
            await wait(face+'.toLowerCase().includes("modern")')
            await clock_key(4)
            await wait(face+'==="Stockfish"')
            await clock_key(0)
            await clock_key(3)
            await wait(face+'.toLowerCase().includes("retro")')
            await clock_key(4)
            await wait(face+'==="Mephisto Amsterdam"')
            for _ in range(3):
                await clock_key(0)
            print("PASS original three-line clock menu: Stockfish and Randy's Mephisto Amsterdam web labels.",flush=True)
            await click("#ovl-engine-list .pico-engine-picker-item")
            label="Level 1 - 5s move"
            await wait("[...document.querySelectorAll('#ovl-level-list button')].some(x=>x.textContent==="+json.dumps(label)+")")
            assert not (state_dir/"retro-wire.log").exists()
            await ev("[...document.querySelectorAll('#ovl-level-list button')].find(x=>x.textContent==="+json.dumps(label)+").click()")
            for _ in range(75):
                await asyncio.sleep(.2)
                if jsonget(base,CURRENT,token).get("engine_file","").endswith("/mame/amsterd"):
                    break
            else:
                raise AssertionError("Original did not select Android Retro")
            await ev("""(()=>{window.retroMoveEvents=[];let s=new WebSocket('ws://'+location.host+'/event');
                s.onmessage=e=>window.retroMoveEvents.push(JSON.parse(e.data)); window.retroSocket=s; return true})()""")
            await wait("retroSocket.readyState===1 && typeof onSnapEnd==='function' && canSubmitWebBoardMove('white')")
            await ev("onSnapEnd('e2','e4').then(()=>true)")
            response = await wait("window.retroMoveEvents.find(x=>x.event==='Fen' && x.fen?.includes(' w ') && x.fen?.includes('/3p4/4P3/'))?.fen")
            wire=(state_dir/"retro-wire.log").read_text()
            assert "setoption name Level value 1" in wire and "e2e4" in wire and "go " in wire,wire
            print("PASS original Retro setup, selection, named levels and displayed reply from fixture:", response, flush=True)
            ws.close()
            return
        await click("[data-engine-category=modern]")
        # Seit der Gruppierung nach Paketen steht vor der Engine zuerst die Gruppe.
        await wait("document.querySelector('#ovl-engine-list .pico-picker-item')")
        await click("#ovl-engine-list .pico-picker-item")
        await wait("document.querySelectorAll('#ovl-engine-list .pico-engine-picker-item').length===1 && document.querySelector('#ovl-engine-list .pico-engine-picker-item').textContent.includes('Stockfish')")
        await click("#ovl-engine-list .pico-engine-picker-item")
        await wait("[...document.querySelectorAll('#ovl-level-list button')].map(x=>x.textContent).includes('Elo@1600')")
        await ev("[...document.querySelectorAll('#ovl-level-list button')].find(x=>x.textContent==='Elo@1600').click()")
        for _ in range(60):
            path = state_dir/"stockfish-options.log"
            if path.exists() and "setoption name UCI_Elo value 1600" in path.read_text():
                break
            await asyncio.sleep(.2)
        else:
            raise AssertionError("Bundled Stockfish did not receive named level")
        await cdp("Page.navigate",url=base+"/")
        await wait("typeof onSnapEnd==='function'")
        await click("#picoMenuBtn")
        await click("#ovl-engine")
        await click("#ovl-engine-add-oex")
        await wait("document.querySelectorAll('#pico-oex-results button').length===4")
        assert not (state_dir/"launches.log").exists(),"Discovery must never execute an engine"
        await ev("(()=>{let f=document.querySelector('#pico-oex-query');f.value='Fixture One';f.dispatchEvent(new Event('input'))})()")
        await wait("document.querySelectorAll('#pico-oex-results button').length===1")
        await click('#pico-oex-results button')
        await wait("!!document.querySelector('#pico-oex-results button[aria-busy=true]')")
        await click("#ovl-engine-cat-back")
        await click("#ovl-engine-add-oex")
        await wait("!!document.querySelector('#pico-oex-results button[aria-busy=true]')")
        await wait("document.querySelector('#pico-oex-status')?.textContent.includes('opponent is unchanged')")
        assert await ev("!document.querySelector('#pico-oex-open-group').hidden")

        await ev("(()=>{let f=document.querySelector('#pico-oex-query');f.value='Fixture Two';f.dispatchEvent(new Event('input'));document.querySelector('#pico-oex-category').value='special'})()")
        await click('#pico-oex-results button')
        await wait("document.querySelector('#pico-oex-results button')?.textContent.includes('Added')")
        entries=jsonget(base,ENGINES,token)["engines"]
        groups={(e["name"],e["category"]) for e in entries if e["name"].startswith("Fixture")}
        assert groups=={("Fixture One","modern"),("Fixture Two","special")},groups
        current=jsonget(base,CURRENT,token)
        assert current["engine_file"]==prior["engine_file"] and current["engine_favorites"]==prior["engine_favorites"],current
        calls=(state_dir/"launches.log").read_text().splitlines()
        assert calls==[MODERN,SPECIAL],calls
        for rejected in (INVALID,BROKEN,"/bin/sh"):
            code,_=get(base,"/android/oex",token,json.dumps({"id":rejected,"category":"modern"}).encode(),
                       {"Content-Type":"application/json"})
            assert code in (400,422),(rejected,code)
        assert get(base,"/android/oex",token,json.dumps({"id":MODERN,"category":"retro"}).encode(),
                   {"Content-Type":"application/json"})[0]==400
        assert get(base,"/android/oex")[0]==403
        await click("#ovl-engine-cat-back")
        await wait("!document.querySelector('[data-engine-category=special]').disabled")
        for k in ("favorites",):
            assert await ev("document.querySelector('[data-engine-category="+k+"]').disabled"), k

        async def original_select(group, name, expected_labels):
            await click("[data-engine-category="+group+"]")
            await wait("document.querySelector('#ovl-engine-list')?.dataset.engineCategory==="+json.dumps(group))
            labels=await ev("[...document.querySelectorAll('#ovl-engine-list .pico-engine-picker-item strong')].map(x=>x.textContent)")
            assert set(labels)==set(expected_labels),(group,labels)
            case=json.dumps(name)
            await ev("[...document.querySelectorAll('#ovl-engine-list .pico-engine-picker-item')].find(x=>x.textContent.includes("+case+")).click()")
            entry=next(e for e in entries if e["name"]==name)
            target=entry["file"]
            await wait("!!document.querySelector('#ovl-level-list button')")
            assert jsonget(base,CURRENT,token)["engine_file"]!=target
            chosen=[x for x in entry["levels"] if x.startswith("Elo@")][1]
            await ev("[...document.querySelectorAll('#ovl-level-list button')].find(x=>x.textContent==="+json.dumps(chosen)+").click()")
            for _ in range(80):
                if jsonget(base,CURRENT,token)["engine_file"]==target:
                    await asyncio.sleep(.8)
                    actual=(state_dir/"oex-options.log").read_text()
                    assert ("setoption name UCI_Elo value "+chosen.split("@")[-1]) in actual, actual
                    assert "setoption name UCI_LimitStrength value true" in actual
                    return
                await asyncio.sleep(.2)
            raise AssertionError("Original engine switch not applied: "+name)
        await original_select("special", "Fixture Two", ["Fixture Two"])
        # The picker may close itself after a successful engine change.
        await cdp("Page.navigate",url=base+"/")
        await wait("typeof onSnapEnd==='function'")
        await click("#picoMenuBtn")
        await click("#ovl-engine")
        await original_select("modern", "Fixture One", ["Stockfish", "Fixture One"])
        await ev("""(()=>{window.oexMoves=[];let s=new WebSocket('ws://'+location.host+'/event');
            s.onmessage=e=>window.oexMoves.push(JSON.parse(e.data));window.oexSocket=s;return true})()""")
        await wait("oexSocket.readyState===1 && typeof onSnapEnd==='function' && canSubmitWebBoardMove('white')")
        await ev("onSnapEnd('e2','e4').then(()=>true)")
        response=await wait("window.oexMoves.find(x=>x.event==='Fen' && x.fen?.includes(' w ') && x.fen?.includes('4P3'))?.fen")
        assert (state_dir/"launches.log").read_text().splitlines().count(MODERN)==2
        assert json.loads((state_dir/"oex-imported.json").read_text())=={MODERN:"modern",SPECIAL:"special"}
        print("PASS original Engine → Add engine; search + Modern/Special; scan never launches; UCI import probe does not select or star;",
              "incompatible/invalid/no-cookie imports denied; original switch + e2e4 ->", response, flush=True)
        if os.getenv("PICO_VERIFY_OEX_MANAGE") == "1":
            prior = jsonget(base, CURRENT, token)
            active_file = prior["engine_file"]
            launches = (state_dir/"launches.log").read_text()
            def engine_groups(name):
                return [(e["category"], e["profile_id"]) for e in jsonget(base, ENGINES, token)["engines"] if e["name"] == name]
            active_profile = engine_groups("Fixture One")[0][1]
            inactive_profile = engine_groups("Fixture Two")[0][1]
            def star(profile):
                from urllib.parse import urlencode
                code,body = get(base,"/channel",token,urlencode({"action":"set_engine_favorite","profile_id":profile,"favorite":"true"}).encode(),
                                {"Content-Type":"application/x-www-form-urlencoded"})
                assert code==200 and json.loads(body)["success"],(code,body)
            star(active_profile)
            star(inactive_profile)
            await cdp("Page.navigate",url=base+"/")
            await wait("typeof onSnapEnd==='function'")
            await click("#picoMenuBtn")
            await click("#ovl-engine")
            await click("#ovl-engine-add-oex")
            await wait("document.querySelectorAll('#pico-oex-results button[data-oex-id]').length===4")
            select=lambda id: "[data-oex-id="+json.dumps(id)+"]"
            await click(select(MODERN))
            await click("[data-oex-action=move]")
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Moved')")
            assert engine_groups("Fixture One")==[("special", active_profile),("favorites",active_profile)]
            now=jsonget(base,CURRENT,token)
            assert now["engine_file"] == active_file and now["engine_category"]=="special",now
            assert (state_dir/"launches.log").read_text()==launches
            assert json.loads((state_dir/"oex-imported.json").read_text())[MODERN]=="special"
            await click(select(MODERN))
            await click("[data-oex-action=remove]")
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Select another opponent')")
            assert json.loads((state_dir/"oex-imported.json").read_text())[MODERN]=="special"
            assert jsonget(base,CURRENT,token)["engine_file"]==active_file
            await click("[data-oex-action=move]")
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Moved')")
            assert engine_groups("Fixture One")==[("modern",active_profile),("favorites",active_profile)]
            # Removing a different, starred import does not uninstall it,
            # restart the opponent, or leave a stale Favorites row.
            await click(select(SPECIAL))
            await click("[data-oex-action=remove]")
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Removed from PicoChess')")
            assert not engine_groups("Fixture Two")
            assert json.loads((state_dir/"oex-imported.json").read_text())=={MODERN:"modern"}
            assert jsonget(base,CURRENT,token)["engine_favorites"]==[active_profile]
            assert (state_dir/"launches.log").read_text()==launches
            await ev("document.querySelector('#pico-oex-category').value='special'")
            await click(select(SPECIAL))
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Added')")
            assert engine_groups("Fixture Two")==[("special",inactive_profile)]
            # Even an externally uninstalled package can be removed cleanly.
            (state_dir/"uninstalled-oex.fixture").write_text(SPECIAL)
            await click("#pico-oex-refresh")
            await wait("document.querySelector("+json.dumps(select(SPECIAL))+")?.textContent.includes('Cannot run')")
            await click(select(SPECIAL))
            await click("[data-oex-action=remove]")
            await wait("document.querySelector('#pico-oex-status')?.textContent.includes('Removed from PicoChess')")
            assert not engine_groups("Fixture Two")
            assert await ev("!document.querySelector("+json.dumps(select(SPECIAL))+")")
            assert jsonget(base,CURRENT,token)["engine_file"]==active_file
            assert json.loads((state_dir/"oex-imported.json").read_text())=={MODERN:"modern"}
            print("PASS OEX move both directions, active opponent unchanged, active removal blocked, starred inactive remove/re-add, missing-package removal.",flush=True)
        if os.getenv("PICO_VERIFY_SESSION_PAUSE_OEX")=="1":
            route="/android/session"
            selected=jsonget(base,CURRENT,token)["engine_file"]
            launches=(state_dir/"launches.log").read_text()
            for _ in range(50):
                before=jsonget(base,route,token)
                if not before["thinking"] and before["moves"]>=2:break
                await asyncio.sleep(.2)
            else:raise AssertionError(("OEX game not ready",before))
            for value in (True,False):
                code,body=get(base,route,token,json.dumps({"paused":value}).encode(),{"Content-Type":"application/json"})
                assert code==200,(code,body)
                result=json.loads(body)
                assert result["paused"]==value and result["fen"]==before["fen"]
            assert jsonget(base,CURRENT,token)["engine_file"]==selected
            assert (state_dir/"launches.log").read_text()==launches,"OEX process relaunched on pause"
            print("PASS imported OEX engine: same engine process, position and history across pause/resume.",flush=True)
        if os.getenv("PICO_VERIFY_CUSTOM") == "1":
            prior = jsonget(base,CURRENT,token)
            await cdp("Page.navigate",url=base+"/")
            await wait("typeof onSnapEnd==='function'")
            await click("#picoMenuBtn")
            await click("#ovl-engine")
            await wait("window._picoEngineCatalogsLoaded")
            await click("[data-engine-category=special]")
            await click("#ovl-engine-list .pico-engine-options")
            await wait("!!document.querySelector('#ovl-engine-list form')")
            await ev("""(() => {
                let f=document.querySelector('#ovl-engine-list form');
                f.querySelector('input[type=text]').value='Tablet test';
                [...f.querySelectorAll('label')].find(x=>x.querySelector('strong')?.textContent.startsWith('Hash (')).querySelector('input').value='64';
                f.requestSubmit();
                return true;
            })()""")
            await wait("document.querySelector('#ovl-engine-list [role=status]')?.textContent.startsWith('Saved')")
            assert jsonget(base,CURRENT,token)["engine_file"] == prior["engine_file"]
            assert "setoption name Hash value 64" not in (state_dir/"oex-options.log").read_text()
            new = jsonget(base,ENGINES,token)["engines"]
            special = next(e for e in new if e["name"]=="Fixture Two")
            assert "Tablet test" in special["levels"]
            route = "/android/engine-options"
            hdr = {"Content-Type":"application/json"}
            if os.getenv("PICO_VERIFY_CUSTOM_RECOVERY") == "1":
                # Fixture only: simulate a level written before an older package
                # update, with intact options but an unmatched revision.
                path = state_dir/"android-custom-levels.json"
                stored=json.loads(path.read_text())
                stored["engines"][special["profile_id"]]["Tablet test"]["revision"]="already-stale-fixture"
                temp=path.with_suffix(".fixture")
                temp.write_text(json.dumps(stored))
                temp.replace(path)
                await cdp("Page.navigate",url=base+"/")
                await wait("typeof onSnapEnd==='function'")
                await click("#picoMenuBtn")
                await click("#ovl-engine")
                await wait("window._picoEngineCatalogsLoaded")
                await click("[data-engine-category=special]")
                await click("#ovl-engine-list .pico-engine-options")
                await wait("!!document.querySelector('#ovl-engine-list form')")
                level_response=jsonget(base,route+"?profile_id="+special["profile_id"],token)
                stale=next(x for x in level_response["levels"] if x["name"]=="Tablet test")
                assert stale["stale"] and stale["options"]["Hash"]==64, stale
                assert "Tablet test" not in next(e for e in jsonget(base,ENGINES,token)["engines"] if e["name"]=="Fixture Two")["levels"]
                # Accidental duplicate: no overwrite, clear guidance.
                await ev("""(() => {
                    let f=document.querySelector('#ovl-engine-list form');
                    f.querySelector('input[type=text]').value='Tablet test';
                    f.requestSubmit();
                    return true;
                })()""")
                await wait("document.querySelector('#ovl-engine-list [role=status]')?.textContent.includes('already exists')")
                unchanged=json.loads(path.read_text())["engines"][special["profile_id"]]["Tablet test"]
                assert unchanged["options"]["Hash"]==64 and unchanged["revision"]=="already-stale-fixture",unchanged
                # Explicit selection loads the real saved old value; Update Level
                # revalidates against the fresh schema and makes it selectable.
                actual=await ev("""(() => {
                    let f=document.querySelector('#ovl-engine-list form');
                    let select=f.querySelector('select');
                    select.value=[...select.options].find(x=>x.textContent.startsWith('Tablet test')).value;
                    select.dispatchEvent(new Event('change'));
                    let hash=[...f.querySelectorAll('label')].find(x=>x.querySelector('strong')?.textContent.startsWith('Hash (')).querySelector('input');
                    let existing=hash.value;
                    f.requestSubmit();
                    return existing;
                })()""")
                assert actual=="64",actual
                await wait("document.querySelector('#ovl-engine-list [role=status]')?.textContent.startsWith('Saved')")
                updated=json.loads(path.read_text())["engines"][special["profile_id"]]["Tablet test"]
                assert updated["revision"]!="already-stale-fixture" and updated["options"]["Hash"]==64,updated
                assert "Tablet test" in next(e for e in jsonget(base,ENGINES,token)["engines"] if e["name"]=="Fixture Two")["levels"]
                assert jsonget(base,CURRENT,token)["engine_file"] == prior["engine_file"]
                print("PASS original Engine Options: old hidden level values preserved, duplicate guided, explicit recovery saves and re-publishes without switching.",flush=True)

            for invalid in ({"Hash":90000000}, {"Ponder":True}, {"Not an option":1}):
                code,_ = get(base,route,token,json.dumps({"profile_id":special["profile_id"],"name":"Rejected","options":invalid}).encode(),hdr)
                assert code==400,(invalid,code)
            assert get(base,route+"?profile_id="+special["profile_id"])[0]==403
            await click("#ovl-engine-cat-back")
            if not await ev("!!document.querySelector('#ovl-engine-list .pico-engine-picker-item')"):
                await click("[data-engine-category=special]")
            await click("#ovl-engine-list .pico-engine-picker-item")
            await wait("[...document.querySelectorAll('#ovl-level-list button')].some(x=>x.textContent==='Tablet test')")
            await ev("[...document.querySelectorAll('#ovl-level-list button')].find(x=>x.textContent==='Tablet test').click()")
            for _ in range(80):
                actual = jsonget(base,CURRENT,token)
                if actual.get("engine_level")=="Tablet test" and actual["engine_file"]==special["file"]:
                    break
                await asyncio.sleep(.2)
            else:
                raise AssertionError("Original did not select the saved level")
            assert "setoption name Hash value 64" in (state_dir/"oex-options.log").read_text()
            print("PASS original Engine Options: read UCI schema, save without switching, reject invalid values, select saved level, native Hash 64 received.",flush=True)
        ws.close()
    finally:
        proc.terminate();proc.wait(timeout=10)

def ready(process, state, token):
    for _ in range(100):
        if process.poll() is not None:
            err=state/"startup-error.txt"
            raise RuntimeError(err.read_text() if err.exists() else f"Worker exit {process.returncode}")
        marker=state/"ready.json"
        if marker.is_file():
            base="http://127.0.0.1:"+str(json.loads(marker.read_text())["port"])
            info=jsonget(base,INFO,token)
            if info.get("engine_name") and "has_board" in info:
                time.sleep(.8)
                return base
        time.sleep(.2)
    raise RuntimeError("Engine not ready")

with tempfile.TemporaryDirectory(prefix="pico-original-oex-") as tmp:
    state=Path(tmp)/"data"; token=secrets.token_urlsafe(48)
    if os.getenv("PICO_VERIFY_ANDROID_EVO") == "1" or os.getenv("PICO_VERIFY_SESSION_PAUSE_EVO")=="1":
        import chess
        root=state.parent/"chessnut-evo-bridge"
        root.mkdir()
        (root/"board.json").write_text(json.dumps(dict(
            enabled=True, revision=1, mode="connected", fen=chess.Board().board_fen())))

    if any(os.getenv(k)=="1" for k in ("PICO_VERIFY_RETRO_BOOT_AUDIO","PICO_VERIFY_RETRO_BOOT_FAILURE")):
        state.mkdir()
        (state/"folder-grant.fixture").touch()
        (state/"picochess.ini").write_text(
            "language = en\nuser-voice = en:christina\ncomputer-voice = en:christina\n"
            "web-speech-local = true\nweb-audio-backend-remote = true\n"
            "engine = mame/amsterd\nengine-level = Level 1 - 5s move\nrdisplay = True\n")
    if os.getenv("PICO_VERIFY_SESSION_PAUSE")=="1" or os.getenv("PICO_VERIFY_SESSION_PAUSE_EVO")=="1":
        state.mkdir(exist_ok=True)
        (state/"picochess.ini").write_text("language = en\nweb-speech-local = false\ntime = 5 0\nbook = books/a-nobook.bin\n")
    if os.getenv("PICO_VERIFY_ANDROID_NARRATOR")=="1":
        state.mkdir(exist_ok=True)
        (state/"picochess.ini").write_text(
            "language = en\nuser-voice = en:christina\ncomputer-voice = en:christina\n"
            "web-speech-local = true\nweb-audio-backend-remote = true\ntime = 5 0\n")
    syzygy_source = os.getenv("PICO_VERIFY_ANDROID_SYZYGY")
    if syzygy_source:
        from hashlib import sha256
        fixture = state.parent / "pico-extra-syzygy"
        fixture.mkdir()
        entries = []
        for name in ("KQvK.rtbw", "KQvK.rtbz"):
            contents = (Path(syzygy_source)/name).read_bytes()
            (fixture/name).write_bytes(contents)
            entries.append(sha256(contents).hexdigest()+"  "+name)
        (fixture/"SHA256SUMS").write_text("\n".join(entries)+"\n")

    if os.getenv("PICO_VERIFY_ANDROID_DGT")=="1":
        root=state.parent/"dgt-bridge"
        root.mkdir()
        (root/"board.json").write_text(json.dumps(dict(enabled=True,revision=1, mode="connected",
            device="DGT Bluetooth",fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")))

    if any(os.getenv(k)=="1" for k in ("PICO_VERIFY_ANDROID_GO","PICO_VERIFY_RETRO_LIFT","PICO_VERIFY_RETRO_START")):
        root=state.parent/"chessnut-bridge"
        root.mkdir()
        (root/"board.json").write_text(json.dumps(dict(enabled=True,revision=1, mode="connected",
            device="Chessnut GO",fen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")))

    with (Path(tmp)/"out.log").open("w") as out:
        p=subprocess.Popen([sys.executable,"-u",__file__,"--worker",str(state),token],stdout=out,stderr=out)
        try:
            base = ready(p,state,token)
            if os.getenv("PICO_VERIFY_CORE_CACHE_REPAIR")=="1":
                core,=list(state.glob("core-*"))
                asset=core/"web/picoweb/templates/clock.html"
                correct=asset.read_bytes()
                user_game=state/"games"/"cache-repair-user.pgn"
                game_bytes=b'[Event "Cache repair user fixture"]'
                user_game.write_bytes(game_bytes)
                p.terminate();p.wait(timeout=10)
                # The desktop fixture SIGTERM bypasses Android service's clean
                # marker removal; never mistake its old port for the new boot.
                (state/"ready.json").unlink(missing_ok=True)
                damage=b"#"+correct[1:]
                assert damage!=correct and len(damage)==len(correct)
                asset.write_bytes(damage)
                stamp=core/".android-core-assets.json"
                reduced=json.loads(stamp.read_text());reduced.pop("web/picoweb/templates/clock.html")
                stamp.write_text(json.dumps(reduced))
                p=subprocess.Popen([sys.executable,"-u",__file__,"--worker",str(state),token],stdout=out,stderr=out)
                base=ready(p,state,token)
                assert asset.read_bytes()==correct
                assert user_game.read_bytes()==game_bytes
                preserved,=list((state/"core-repair-backup").glob("*/web/picoweb/templates/clock.html"))
                assert preserved.read_bytes()==damage
                print("PASS real second boot recovered same-size corrupted clock.html hidden by a valid reduced local manifest, preserving user PGN and old bytes",flush=True)
            if syzygy_source:
                assert "setoption name SyzygyPath value "+str(fixture.resolve()) in (state/"stockfish-options.log").read_text()
                print("PASS original PicoChess core sent verified private Syzygy path to bundled Stockfish.", flush=True)
            asyncio.run(browser(base,token,state,tmp))
        except BaseException:
            logs=state/"logs/picochess-android.log"
            if logs.exists():
                raw=logs.read_text()
                interesting=[line for line in raw.splitlines() if 'ERROR' in line or 'WARNING' in line or 'Traceback' in line or 'Exception' in line]
                print('\n'.join(interesting[-25:]))
                print(raw[-4000:])
            raise
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait(3)

    if os.getenv("PICO_VERIFY_CUSTOM") == "1":
        (state/"ready.json").unlink(missing_ok=True)
        options_log = state/"oex-options.log"
        old = options_log.read_text().count("setoption name Hash value 64")
        token = secrets.token_urlsafe(48)
        with (Path(tmp)/"restart.log").open("w") as out:
            p=subprocess.Popen([sys.executable,"-u",__file__,"--worker",str(state),token],stdout=out,stderr=out)
            try:
                base = ready(p,state,token)
                current = jsonget(base,CURRENT,token)
                assert current["engine_level"]=="Tablet test",current
                special = next(e for e in jsonget(base,ENGINES,token)["engines"] if e["name"]=="Fixture Two")
                assert "Tablet test" in special["levels"]
                assert options_log.read_text().count("setoption name Hash value 64") > old
                print("PASS custom level and native options restore after fresh local service start.",flush=True)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(5)
                    except subprocess.TimeoutExpired:p.kill();p.wait(3)
