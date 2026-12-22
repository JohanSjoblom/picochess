"""Run a disposable, unmodified Git checkout as a desktop reference (not Android)."""
from pathlib import Path
import os,subprocess,sys,tempfile,time,socket,urllib.request
root=Path.home()/"PicoChess Mac Test"
pinned="7bb1adae2838d05e81299635d9f867534ba61a17"
entry=Path(__file__).with_name("original_browser.py").resolve()
with tempfile.TemporaryDirectory(prefix="pico-original-reference-") as tmp:
 t=Path(tmp)
 names=subprocess.check_output(["git","-C",str(root),"ls-tree","--name-only",pinned],text=True).splitlines()
 tracked=[f for f in names if f.endswith(".py")]+["dgt","eboard","uci","relay","web","manual","talker/voices/en/christina","opening_name_fen.txt","chess-eco_pos.txt","LICENSE"]
 with (t/"core.tar").open("wb") as out:
  subprocess.run(["git","-C",str(root),"archive",pinned,*tracked],stdout=out,check=True)
 subprocess.run(["tar","-xf","core.tar"],cwd=t,check=True)
 subprocess.run([sys.executable,entry.parent.parent/"packaging/android_web_audio.py",t],check=True)
 if (root/"obooksrv").is_dir():(t/"obooksrv").symlink_to(root/"obooksrv",target_is_directory=True)
 for d in ("logs","games","tablebases"):(t/d).mkdir(exist_ok=True)
 (t/"engines").symlink_to(root/"engines",target_is_directory=True)
 (t/"books").symlink_to(root/"books",target_is_directory=True)
 (t/"picochess.ini").write_text("board-type = noeboard\nlanguage = en\nweb-audio-backend-remote = True\ncomputer-voice = en:christina\nuser-voice = en:christina\nbook = books/h-varied.bin\ntime = 1\n")
 with socket.socket() as sock:
  sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
 (t/"launch_reference.py").write_text("""import asyncio
import picochess,server
from uci.engine import CooperativeUciProtocol
_original_send_line=CooperativeUciProtocol.send_line
def _record_line(self,line):
 if line.lower().startswith("setoption "):
  print("WIRE " + line,flush=True)
 return _original_send_line(self,line)
CooperativeUciProtocol.send_line=_record_line
picochess._listen_web_app=lambda app,port:(app.listen(port,address='127.0.0.1'),port)[1]
server.EventHandler.has_remote_clients=classmethod(lambda cls:bool(cls.clients))
# No native sound on this disposable machine: observe original clips over WebSocket.
server.ClockHandler._get_web_audio_backend_setting=lambda self:bool(self.shared.get('web_audio_backend_remote',False))
asyncio.run(picochess.main())
""".replace("server.ClockHandler", "server.PageHandler"))
 # Discover the actual handler class owning this method in the pinned source.
 import ast
 tree=ast.parse((t/"server.py").read_text())
 name=next(c.name for c in tree.body if isinstance(c,ast.ClassDef) and any(
     isinstance(node,ast.FunctionDef) and node.name=="_get_web_audio_backend_setting" for node in c.body))
 script=t/"launch_reference.py"
 script.write_text(script.read_text().replace("server.PageHandler",f"server.{name}"))
 python=root/"venv/bin/python"
 log=t/"run.log"
 with log.open("w") as output:
  p=subprocess.Popen([python,"-u",script,"--web-server",str(port),"--engine",str(root/"engines/mac_x86_64/a-stockf"),"--log-file","reference.log","--log-level","debug"],
                     cwd=t,stdout=output,stderr=output)
  try:
   base=f"http://127.0.0.1:{port}"
   for _ in range(80):
    if p.poll() is not None:raise RuntimeError(log.read_text()[-5000:])
    try:
     with urllib.request.urlopen(base+"/info?action=get_system_info",timeout=.5) as r:
      if "has_board" in r.read().decode():break
    except OSError:pass
    time.sleep(.25)
   else:raise RuntimeError(log.read_text()[-5000:])
   try:
    subprocess.run([python,entry,"--url",base],check=True)
    if os.getenv("PICO_VERIFY_LEVELS") == "1":
     trace="\n".join(line for line in log.read_text().splitlines() if line.startswith("WIRE "))
     assert "setoption name uci_elo value 1800" in trace.lower(),trace[-4000:]
     assert "setoption name uci_limitstrength value true" in trace.lower(),trace[-4000:]
     print("PASS native Mac Stockfish received UCI_Elo=1800 and UCI_LimitStrength=true.",flush=True)
   except subprocess.CalledProcessError:
    print((t/"logs/reference.log").read_text()[-12500:])
    raise
  finally:
   if p.poll() is None:
    p.send_signal(2)
    try:p.wait(7)
    except subprocess.TimeoutExpired:p.terminate();p.wait(4)
