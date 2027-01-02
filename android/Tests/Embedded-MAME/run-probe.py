import os, re, subprocess as sp, time, shlex
from pathlib import Path
import chess
ADB="/tmp/molli-pico-android-buildtools/sdk/platform-tools/adb"
DEV=os.environ.get("TEST_ANDROID", "adb-dd66daf4-PlaU03._adb-tls-connect._tcp")
PKG="de.molli.mameprobe"
base=Path("/tmp/pico-embedded-mame-current").read_text().strip()
def call(*args,timeout=10):
 try: return sp.check_output([ADB,"-s",DEV,*args],text=True,stderr=sp.STDOUT,timeout=timeout).strip()
 except sp.CalledProcessError as e: raise RuntimeError(e.output) from e
def shell(*args):return call("shell",*args)
def app(cmd): return shell("run-as "+PKG+" sh -c "+shlex.quote(cmd))
def shot(name):
 with open(base+"/"+name,"wb") as f: sp.run([ADB,"-s",DEV,"exec-out","screencap","-p"],stdout=f,check=True,timeout=8)
apk=Path(base)/"PicoChess-MAME-Internal-Probe.apk"
assert apk.exists(), apk
if not os.environ.get("TEST_SKIP_INSTALL"):
 print(call("install","-r","--no-streaming",str(apk),timeout=115),flush=True)
shell("am","force-stop",PKG)
app("rm -f files/engine/in-[0-9]* files/engine/out-[0-9]* files/engine/tmp-in-[0-9]* files/engine/tmp-out-[0-9]*")
print(shell("am","start","-W","-n",PKG+"/.ProbeActivity"),flush=True)
try:
 for _ in range(50):
  try:
   if "boris.zip" in app("ls files/engine/roms"): break
  except (sp.CalledProcessError,RuntimeError): pass
  time.sleep(.2)
 initial=shell("pidof",PKG); print("Session PID:",initial,flush=True)
 seq=0
 def send(s):
  global seq
  seq+=1
  name=f"in-{seq:06}"
  root="files/engine/"
  return app("printf '%s\n' "+shlex.quote(s)+" > "+root+"tmp-"+name+" && mv "+root+"tmp-"+name+" "+root+name)
 def poll(prefix,seen,secs):
  for _ in range(int(secs*2.8)):
   try:
    text=app('cat files/engine/out-* 2>/dev/null || true')
    all_lines=text.splitlines()
    for index,line in enumerate(all_lines[seen:],start=seen+1):
     if line.startswith(prefix): return index,line
   except (sp.CalledProcessError,RuntimeError): pass
   time.sleep(.35)
  raise RuntimeError((prefix,text[-280:] if "text" in locals() else ""))
 send("uci")
 try: count,response=poll("uciok",0,10)
 except RuntimeError:
  shot("probe-start-screen.png")
  # Advance first-run warning/startup dialogs once. No ROM file is changed.
  shell("input","keyevent","KEYCODE_ENTER")
  time.sleep(1)
  shell("input","keyevent","KEYCODE_ENTER")
  count,response=poll("uciok",0,12)
 print("UCI:",response,flush=True)
 send("isready"); count,response=poll("readyok",count,15)
 print("Ready:",response,flush=True)
 send("setoption name Level value 000005");send("ucinewgame");send("isready");count,response=poll("readyok",count,20)
 board=chess.Board();board.push_uci("e2e4")
 send("position startpos moves e2e4");send("go wtime 300000 btime 300000")
 count,line=poll("bestmove ",count,60); reply=line.split()[1];board.push_uci(reply)
 print("First:",reply,flush=True)
 shot("probe-mame-view.png")
 display=shell("wm","size")
 w,h=map(int,re.findall(r"(\d+)x(\d+)",display)[-1])
 # Use the button's bounds rather than assuming handset orientation.
 shell("uiautomator","dump","/data/local/tmp/pico-mame-probe.xml")
 xml=shell("cat","/data/local/tmp/pico-mame-probe.xml")
 m=re.search(r'text="SWITCH VIEW"[^>]+bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"',xml,re.I)
 x1,y1,x2,y2=map(int,m.groups()) if m else (int(w*.87),0,w,55)
 shell("input","tap",str((x1+x2)//2),str((y1+y2)//2))
 shot("probe-board-view.png")
 nextmove="e4d5" if chess.Move.from_uci("e4d5") in board.legal_moves else "g1f3"
 if chess.Move.from_uci(nextmove) not in board.legal_moves: nextmove=next(iter(board.legal_moves)).uci()
 board.push_uci(nextmove)
 send(f"position startpos moves e2e4 {reply} {nextmove}");send("go wtime 300000 btime 300000")
 count,line=poll("bestmove ",count,60); reply2=line.split()[1];board.push_uci(reply2)
 foreground=shell("dumpsys","activity","activities")
 assert any(PKG in l and re.search("resumedactivity",l,re.I) for l in foreground.splitlines()), foreground[-1200:]
 assert shell("pidof",PKG)==initial
 print("Second while board view:",reply2,"same process:",initial,flush=True)
 shell("input","tap",str((x1+x2)//2),str((y1+y2)//2));shot("probe-mame-restored.png")
finally:
 print(call("logcat","-d","-t","1400","-s","MameProbe","mame4droid-jni","libMAME4droid.so","AndroidRuntime",timeout=8)[-12500:],flush=True)
 shell("am","force-stop",PKG)
