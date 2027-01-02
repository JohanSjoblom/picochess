"""Desktop analogue of Android hard stop: isolated engine must exit on a closed owner pipe."""
import os, signal, subprocess, sys, time
from pathlib import Path
engine = Path.home()/"PicoChess Mac Test/engines/mac_x86_64/a-stockf"
body = '''
import subprocess,sys,time
child=subprocess.Popen([sys.argv[1]],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
child.stdin.write(b"uci\\nisready\\nposition startpos\\ngo infinite\\n")
child.stdin.flush()
print(child.pid,flush=True)
time.sleep(30)
'''
p=subprocess.Popen([sys.executable,"-c",body,str(engine)],stdout=subprocess.PIPE,text=True)
child=int(p.stdout.readline())
def live():
 r=subprocess.run(["/bin/ps","-p",str(child),"-o","stat="],capture_output=True,text=True)
 return bool(r.stdout.strip()) and not r.stdout.lstrip().startswith("Z")
try:
 time.sleep(.6)
 assert live(),"engine never started"
 p.kill();p.wait(timeout=3)
 for _ in range(25):
  if not live():break
  time.sleep(.1)
 else:raise AssertionError("Engine still running without its pipe owner")
 print("PASS: Stockfish stopped from active search after isolated parent SIGKILL and UCI EOF")
finally:
 if p.poll() is None:p.kill();p.wait()
 if live():
  try:os.kill(child,signal.SIGKILL)
  except ProcessLookupError:pass
