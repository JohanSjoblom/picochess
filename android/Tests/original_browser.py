"""Desktop baseline or a forwarded Android loopback: test real upstream browser routes."""
import argparse,asyncio,json,os,subprocess,tempfile,urllib.request
from pathlib import Path
from tornado.websocket import websocket_connect

def args():
 p=argparse.ArgumentParser()
 p.add_argument("--url",required=True)
 p.add_argument("--chrome",default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
 return p.parse_args()
options=args();base=options.url.rstrip("/")
profile=tempfile.TemporaryDirectory(prefix="pico-original-browser-")
proc=subprocess.Popen([options.chrome,"--headless","--mute-audio","--no-first-run",
    "--disable-background-networking","--remote-debugging-port=0","--user-data-dir="+profile.name,
    "--user-agent=Mozilla/5.0 PicoChessAndroid/0.1",base+"/"],
    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

async def test():
 target=None
 f=Path(profile.name)/"DevToolsActivePort"
 for _ in range(120):
  if f.exists():
   http="http://127.0.0.1:"+f.read_text().splitlines()[0]
   target=next((x for x in json.load(urllib.request.urlopen(http+"/json/list",timeout=1))
                if x["type"]=="page" and x["url"].startswith(base)),None)
   if target:break
  await asyncio.sleep(.2)
 assert target,"Chrome did not reach the original server."
 ws=await websocket_connect(target["webSocketDebuggerUrl"])
 i=0
 async def cdp(method,**params):
  nonlocal i
  i+=1
  await ws.write_message(json.dumps({"id":i,"method":method,"params":params}))
  while True:
   ans=json.loads(await ws.read_message())
   if ans.get("id")==i:
    if "error" in ans:raise AssertionError(ans)
    return ans["result"]
 async def ev(js):
  r=await cdp("Runtime.evaluate",expression=js,returnByValue=True,awaitPromise=True)
  if "exceptionDetails" in r:raise AssertionError(r)
  return r["result"].get("value")
 async def wait(js,tries=80):
  for _ in range(tries):
   val=await ev(js)
   if val:return val
   await asyncio.sleep(.25)
  raise AssertionError((js,await ev("window.originalProbe?.map(m=>({event:m.event,fen:m.fen,play:m.play,move:m.move}))?.slice(-35)")))
 async def click(selector):
  await wait("!!document.querySelector("+json.dumps(selector)+")")
  await ev("document.querySelector("+json.dumps(selector)+").click()")
  await asyncio.sleep(.35)
 await wait("window._picoCurrentSettings?.board_type === 'noeboard' && !!document.querySelector('#DGTClockText')")
 await cdp("Emulation.setDeviceMetricsOverride",width=400,height=1200,deviceScaleFactor=1,mobile=True)
 assert await ev("document.querySelector('#picoFooterDgt').textContent.toLowerCase().includes('no e-board')")
 assert await ev("document.querySelector('#DGTClockText').getBoundingClientRect().width>0")
 assert await ev("document.querySelector('#board').getBoundingClientRect().width>0")
 await click("#picoMenuBtn")
 await click("#ovl-system")
 await wait("[...document.querySelectorAll('#ovl-sys-cat-grid button')].some(b=>b.innerText.includes('Picochess.ini'))")
 await ev("[...document.querySelectorAll('#ovl-sys-cat-grid button')].find(b=>b.innerText.includes('Picochess.ini')).click()")
 await wait("location.pathname==='/settings' && document.readyState==='complete'")
 assert await ev("(async()=>{let r=await fetch('/settings/data');return r.ok && (await r.text()).length>40})()")
 await cdp("Page.navigate",url=base+"/")
 await wait("location.pathname==='/' && window._picoCurrentSettings?.board_type==='noeboard'")
 await wait("typeof currentPosition!=='undefined' && currentPosition.fen && currentPosition.fen.includes('rnbqkbnr/pppppppp') ? currentPosition.fen : null")
 await ev("""(()=>{window.originalProbe=[]; window.originalSocket=new WebSocket('ws://'+location.host+'/event');
    originalSocket.onmessage=e=>{let m=JSON.parse(e.data);originalProbe.push(m);}
    return true;})()""")
 await wait("originalSocket.readyState===1")
 if os.getenv("PICO_VERIFY_LEVELS") == "1":
  await click("#picoMenuBtn")
  await click("#ovl-engine")
  await wait("window._picoEngineCatalogsLoaded")
  await ev("[...document.querySelectorAll('#ovl-engine-cat-grid button')].find(x=>x.textContent.includes('Modern')).click()")
  await wait("[...document.querySelectorAll('#ovl-engine-list .pico-engine-picker-item')].some(x=>x.textContent.includes('Stockfish'))")
  await ev("[...document.querySelectorAll('#ovl-engine-list .pico-engine-picker-item')].find(x=>x.textContent.includes('Stockfish')).click()")
  await wait("[...document.querySelectorAll('#ovl-level-list button')].some(x=>x.textContent==='Elo@1800')")
  before = await ev("fetch('/info?action=get_current_settings').then(r=>r.json()).then(x=>x.engine_level)")
  assert before != "Elo@1800", before
  await ev("[...document.querySelectorAll('#ovl-level-list button')].find(x=>x.textContent==='Elo@1800').click()")
  await wait("fetch('/info?action=get_current_settings').then(r=>r.json()).then(x=>x.engine_level==='Elo@1800')")
  print("PASS original Mac browser: choose Stockfish, then select Elo@1800; active level updates only after second click.",flush=True)
 await wait("typeof onSnapEnd==='function' && canSubmitWebBoardMove('white')")
 await ev("onSnapEnd('e2','e4').then(()=>true)")
 move=await wait("""(()=>{let f=originalProbe.filter(x=>x.event==='Fen' && x.fen && x.fen.includes(' w ') && x.fen.includes('4P3'));return f.length?f[f.length-1].fen:null;})()""")
 clip=await wait("""(()=>{let a=originalProbe.find(x=>x.event==='WebAudio' && x.audio?.base64?.length>50);return a?a.audio.mime_type:null;})()""")
 info=await ev("({originalClock:!!document.querySelector('#DGTClockText'), menu:!!document.querySelector('#picoMenuBtn')})")
 assert all(info.values()),info
 print("PASS: original gear → System → PicoChess.ini, real clock and board at 400×1200, live original server game; engine reply FEN:",move,"real voice event:",clip,flush=True)
 ws.close()

try:
 asyncio.run(asyncio.wait_for(test(),100))
finally:
 proc.terminate();proc.wait(timeout=10)
 profile.cleanup()
