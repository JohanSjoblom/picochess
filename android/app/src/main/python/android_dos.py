"""Experimental private DOS browser transport for the native PicoChess service.

No DOS applications are shipped. This process API deliberately matches the
native AndroidTransport pipe contract while the real emulator runs in a local,
authenticated WebView. A failed bridge ends the process, never fabricates moves.
"""
from collections import deque
from io import BytesIO
from pathlib import Path
import hashlib
import json
import logging
import mimetypes
import os
import re
import stat
import shutil
import tempfile
import threading
import time
import zipfile

LOG = logging.getLogger(__name__)
ID = "kaissa-dos-original"
PROFILE = "android-dos-kaissa"
EXE_HASH = "61e00ab72562fc17427f5ad9ea0ed8e58502092c31bf2b517edf7344fbb1c8c3"
# Fixed, local edition identifiers. No arbitrary executable selection or hosted game bytes.
TITLES = {
    ID: (PROFILE, "Kaissa 1.10 (Original DOS)", "Kaissa", "kaissa-1.10.zip", {"kaissa.exe": EXE_HASH}),
    "fritz1-dos-original": ("android-dos-fritz1", "Fritz 1.00 (Original DOS)", "Fritz 1", "fritz-1.00.zip", {"fritz.exe": "a14daedfa2f641d5cb57c2090756e5d8192da4c12947ef6602eb0e01d6b473e4"}),
    "gambit-dos-original": ("android-dos-gambit", "Kasparov's Gambit 1.1 (Original DOS)", "Gambit", "gambit-1.1.zip", {"gambit.exe": "919bb6a7ac46155c9a0ba0ee708ae2f0825c91b733afb1edce15d9a726b9c7ba"}),
    "battle88-dos-original": ("android-dos-battle88", "Battle Chess 1988 (Original DOS)", "Battle 88", "battle-1988.zip", {
      "chess.exe":"3c6b0eea79e4f44f924c4cdd27cc3869a2684ba9febfecd3a88eadcc1e2a2eae", "allcanm1":"aa50ef9fb55e5271526e25ccc6e60b2908f00440c3f33380d13d27ecd4cbc564", "allcanm2":"114a46f323f6766396eba42bd741768e415ded55685ee0778f127a48377c084d", "c.bat":"c2507ec0d45ae3d442a58df996c2502e3b1a5d8b5f09ac2d7d3596c1a15fdd40"}),
    "battle4000-dos-original": ('android-dos-battle4000', 'Battle Chess 4000 (Original DOS)', 'Battle 4K', 'battle4000.zip', {'bc4000.exe': '3a35a8b5480ff974afa7d2eb03ad735d408b261ed28f0f2f8e44d0c33a8f99b4', '2001-2.xmi': 'b68a98317daeeb12cc9cf951b8e177537174fb650c33f852e39b315e9e938a08', '2001-4.xmi': '865005a6aa04bb74ecfdf6fe5a739ac01eed81f104e61ed5b06111007a49a38e', 'adlib.adv': '54a8144884bdae3003553eb9d7d4cb953ab0f7203fa51b5afe8fb1381cf5a8b7', 'adlib.com': '244379e61960748adb7d408f4ed3c8d325d9ac65234d36ab42fc400ec76471e5', 'bookdata/book.bok': 'e0d13c6dfe57c2714c65199ae3d2fbafe4bcceb9333315e8bd6ac708f5fdb581', 'bookdata/openings.bok': 'dcde1490fa818936b4a5290d918a65f51ce31a3a6fd428714ff1c74979a7f1cd', 'c.bat': 'b060c009ab02861f4c9ab745618bf454d9ffe6aae5a43766162db7161faa2cb9', 'chess.inf': '4b934c2a0b37cfeaa084b0d7959db74945619039ff9094fd4f6980d8b341ddf0', 'chess.mnu': '5f33ae7f41076a5a9b76d739324b9d6c238369e4b1af4bd532773b851293c8f3', 'chess.rsc': '4e0be8f06f48ac4d54b94b03e64d20adc9e7eb736cf403f727df89343deb65cf', 'data640.dat': 'a2b66202ea4f1796b51243c8537dced52e9d0c258ee66a82ce81f790056d9102', 'data640.off': '96d92531a360d1d3d619c415b8e86005781b6349ea32e0816ead46a29577c61e', 'data640.siz': '6d121937d748a6608c330ae04faae9dc06ac827d0907e7e3c3e1db9ed8c858c3', 'enter.com': '75300eadec445f9cb38c9323def88c5e99a0bf51c5692b187ab278a1a4039ac0', 'ibmbak.com': 'cead8ef69b1e8e1310b19ef7dfd5f8732cd0d71c1083f6b597432e51689fb560', 'ibmsnd.com': '9c7c3ef3774c5b4eb3045829d3af44404aff082349f390c97b571f8a1faa933f', 'intro-2.xmi': '6c6ff16974bda60849670520e916b78a606e3d94ed2a76e7281b893f0675f201', 'intro-4.xmi': '6d2255611bb98f1b0b4b5427b139df2ba66de10c5f1323d9cc32b3aa2b302702', 'intrplay.cfg': '6b6f14e6af2627186bf8a55e474dcf6ef3f6ce81af560da871ec51eb670171a9', 'lose-2.xmi': 'e3bcf0582512de7170d8d6df96fe0ac05403b0aa3708307060c67a366744f6a1', 'lose-4.xmi': '139c3f5f3cc5115d82ab335b322cf6f2080b546bbef3f6fe3ee94115c6f9870a', 'pasdig.adv': '7add24df5c87c08da2617cf7335cbde6e0ddc13dadcc23d6f408753185401d40', 'pasfm.adv': 'a9b28b9b0347c60f3b4c4d427ef8785a62ff7d6e40ef509e827ae9cac939bfed', 'pasopl.adv': 'ae0add78de16a5cd890876ae54286b72cb036f49bdcead2764df8baa46eb99a8', 'pcspkr.adv': 'a2b69c0f1ee108e2bf6518d629f0b7fcc629107261e12e515ba12c266b7aa585', 'sample.ad': '126f50e5ba7cdec9907bd8105ac091e6621ca0813b9940138959491883939818', 'sample.opl': '05d08f3bcebff9493a525ab3f2d9d3f488acb1b2dbdb688450a14515dfae3b36', 'sbdig.adv': '46c23d4f03a1a06d8e76dae7e5ee87f101594f35ee209a9df09ff80e210bc773', 'sbfm.adv': '28388ba25f42066e7fe60302e43f1c498ce22af535cb90272bc96e036cbc0118', 'sbp1fm.adv': '77f8ae8b348d055ce26328b8cf597db1d05f68fb4fdbbb5094ff46b3d3029f15', 'sbp2fm.adv': '57ead2cb321cd4942b39087385e95584cf9b2fe256f540408ff3f532aa0ae581', 'sbpdig.adv': '1a1b045bd079983e793caf691c7ca33dd12551777ca9ddba6cf996d4724ca6dd', 'setup.exe': '0956fbc4a7e72e3169fda36421d5b675464a4f17020ff93186422984b8f27300', 'vesa/appian.exe': 'a806bf82d14c66f1088bf493d62e427ee34a65360b21ff95c6b768b7c74370d0', 'vesa/ati.com': 'ec523f3d5e5a3cbc9d12a39c962bc0e00be9e6c2ef60617e17bc640ca7bb202e', 'vesa/c&t451.com': '40d3e0ed6edca48dffab28ba88d97036db93d1043ff688cc5861b29263fa7dbc', 'vesa/c&t452.com': 'e5e0e239da325d61d0e964eec35485a14813241eb46154193b72c351d15e6f4f', 'vesa/cirrus.com': '393a55745afdf09b27cb0c5623f387adfa00a6e59f53231a071851641d403aa4', 'vesa/everex.com': '4a8b6a2674a2595cebbaee48b21ec4abb632c96f751e6c44ec2526fbe9213857', 'vesa/genoa.com': '5a219ef745ec4e404dc29bf04a4d015b8b58f8c5a6793815f05b2fc82e61c999', 'vesa/oak37.com': '92f9196b4812a8251eeb715b9c572f2173d7c792e26c8d06496b5d4170438647', 'vesa/oak67.com': '2d26fdd12d214eae40749a029e0805761342a9dda5c6758ab930f2420a0b3d8c', 'vesa/orchid.com': 'ae195ff30d7965e4d8c90356d084bce6ca0691b3c731e9df605370e8f330f73d', 'vesa/paradise.exe': 'd875d41f32f26786ece4ebc7db5cb8f7ced680797fc63fcb64614ee45e8cc9d4', 'vesa/sigma.com': '26f0c3a5e00b84fd573b0b15a1a49fb994336b1ab4dee2c82db7181ab63aaeee', 'vesa/stb.com': '645c68b593fb2d0311c9a44236a5645c379a956c052e132896a739532cf50af7', 'vesa/tecmar.com': '976ef2ab449dd0d3c1b0398891c4a6e84d03907663fe8c8ac5a6ed279eed1447', 'vesa/trident.exe': '6a81a3172d831c2f60a4811fd14a21b172184613a55dbc80832319dec2c4b059', 'vesa/video7.com': 'e0c32584d7e85c5e0196a28b5123438f74d871c8e7c89542c821fa8872f7f17f', 'vesa.com': '393a55745afdf09b27cb0c5623f387adfa00a6e59f53231a071851641d403aa4', 'vesa.exe': '6a81a3172d831c2f60a4811fd14a21b172184613a55dbc80832319dec2c4b059', 'win-2.xmi': '152c142fc71015b7a63111c92d6e68e6888d174d28b87e82ed208ff35243022f', 'win-4.xmi': '6f7aafc682dbaeba9cad32b54d32fe03d0fe738f8f289c641d915907e6db53fc'}),
    "chessmaster3000-dos-original": ('android-dos-chessmaster3000', 'Chessmaster 3000 (Original DOS)', 'ChessM3K', 'chessmaster3000.zip', {'cm.exe': 'baf539e2f37ec02dddd921eeea7ae30ef1ff8706363690938ae419916a066557', 'cm3000.com': '9aaf42e2ebecafce2038bb2ab8b37b9ded8d5434131c48758283ba80378d9208', 'c.bat': '2dc5a3fea39f8f80269f8454458ff5b85b424254f2897f5c83a65e1c8a9b3555', 'config.cm': '4b2cba646ab52a7ac2ca045ad0bd6580a687e00fd9b36aacc8f7b0f244f760b2', 'sblaster.com': 'd3feebb94e34646e238adaff2ced752826cfafea766cf5dbc25210ee310136ae'}),
}
CLIENT = re.compile(r"[0-9a-f]{32}\Z")
FILENAME = re.compile(r"[A-Za-z0-9._~ &/-]+\Z")
MAX_ZIP = 48 * 1024 * 1024
MAX_DATA = 64 * 1024 * 1024
MAX_COMMANDS = 256
MAX_LINE = 16384
BROWSER_MIME = {".js":"text/javascript", ".html":"text/html", ".css":"text/css", ".wasm":"application/wasm", ".zip":"application/zip", ".whl":"application/octet-stream", ".json":"application/json", ".py":"text/plain"}
CSP = "default-src 'none'; script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; connect-src 'self'; img-src 'self' data:; frame-ancestors 'self'; base-uri 'none'; object-src 'none'; form-action 'none'"


def verified_zip(data):
    if not 20 <= len(data) <= MAX_ZIP:
        raise ValueError("Invalid private DOS ZIP size")
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 500 or sum(x.file_size for x in entries) > MAX_DATA:
            raise ValueError("Private DOS ZIP exceeds archive limits")
        names = {}
        for entry in entries:
            name = entry.filename.rstrip("/")
            mode = (entry.external_attr >> 16) & 0xFFFF
            if (not name or not FILENAME.fullmatch(name) or name.startswith("/")
                    or any(x in ("", ".", "..") for x in name.split("/"))
                    or stat.S_ISLNK(mode) or entry.flag_bits & 1
                    or entry.file_size > 32*1024*1024
                    or name.casefold() in names):
                raise ValueError("Invalid or duplicated private DOS ZIP filename")
            names[name.casefold()] = entry
        found=[]
        for id,(_,_,_,_,hashes) in TITLES.items():
            target=next(iter(hashes));found.extend((id,x) for x in names if x.split("/")[-1]==target)
        if len(found)!=1:raise ValueError("ZIP must contain exactly one supported original DOS edition")
        id,exe=found[0];target=next(iter(TITLES[id][4]));prefix=exe[:-len(target)]
        if prefix+"c.bat" not in names:raise ValueError("Original C.BAT missing")
        for filename,digest in TITLES[id][4].items():
            if prefix+filename not in names:raise ValueError("Required original edition file missing")
            with archive.open(names[prefix+filename]) as stream:
                if hashlib.sha256(stream.read()).hexdigest()!=digest:raise ValueError("Unsupported original DOS edition")
        if id=="gambit-dos-original":
            item=names.get(prefix+"current.cfg")
            if not item:raise ValueError("Original Gambit profile missing")
            cfg=archive.read(item)
            if len(cfg)!=449 or cfg[:3]!=b"CFG":raise ValueError("Incorrect original Gambit profile")
    return id



# One private outer mobile pack; every inner ZIP still passes the existing
# original-edition verifier. No arbitrary archives, aliases or path extraction.
BATCH_FORMAT = "picochess-private-original-dos-pack"
BATCH_TITLES = {id:(id,id+".zip") for id in TITLES}


def verified_batch(data):
    """Return None for a legacy single-title ZIP, or all four verified bytes."""
    if not 20 <= len(data) <= MAX_ZIP:
        raise ValueError("Invalid private DOS ZIP size")
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries=archive.infolist()
        names=[e.filename for e in entries]
        inner_names={v[1] for v in BATCH_TITLES.values()}
        # A legacy single-title ZIP may contain unrelated manifest.json.
        # Only the exact known outer inner filenames indicate a batch.
        if not inner_names.intersection(names):
            return None
        legacy_ids=set(['battle88-dos-original', 'fritz1-dos-original', 'gambit-dos-original', 'kaissa-dos-original'])
        selected=set(BATCH_TITLES) if len(names)==7 else legacy_ids
        expected={"manifest.json",*(BATCH_TITLES[k][1] for k in selected)}
        if set(names)!=expected or len(names)!=len(expected) or sum(e.file_size for e in entries)>MAX_ZIP:
            raise ValueError("Invalid private DOS batch members")
        for entry in entries:
            mode=(entry.external_attr>>16)&0xFFFF
            if entry.is_dir() or stat.S_ISLNK(mode) or entry.flag_bits&1:
                raise ValueError("Invalid private DOS batch member")
            maximum=16384 if entry.filename=="manifest.json" else MAX_ZIP
            if not 0 < entry.file_size <= maximum:
                raise ValueError("Invalid private DOS batch member size")
        try:
            manifest=json.loads(archive.read("manifest.json"))
            if manifest.get("format")!=BATCH_FORMAT or type(manifest.get("version")) is not int or manifest["version"]!=(2 if len(selected)==6 else 1) or set(manifest["games"])!=selected:
                raise ValueError("Invalid private DOS batch manifest")
            verified={}
            for key in sorted(selected):
                id,filename=BATCH_TITLES[key]
                item=manifest["games"][key]
                if item["file"]!=filename or type(item["size"]) is not int:
                    raise ValueError("Invalid private DOS batch entry")
                content=archive.read(filename)
                if item["size"]!=len(content) or item["sha256"]!=hashlib.sha256(content).hexdigest() or verified_zip(content)!=id:
                    raise ValueError("Invalid original DOS program in batch")
                verified[id]=content
            return verified
        except (KeyError,AttributeError,TypeError,UnicodeDecodeError) as exc:
            raise ValueError("Invalid private DOS batch manifest") from exc

def prepare_assets(base):
    """Use a signed APK's local source/runtime-only payload, or isolated test assets."""
    test = os.environ.get("PICO_ANDROID_TEST_DOS_ASSETS")
    if test:
        return Path(test).resolve()
    bundle = base / "dos-browser.zip"
    if not bundle.is_file():
        return None
    with bundle.open("rb") as stream:digest=hashlib.file_digest(stream,"sha256").hexdigest()[:16]
    target=base/("dos-browser-"+digest)
    # The optional runtime cache is generated entirely from the installed APK,
    # never from original game ZIPs. Verify every expected member even on a
    # warm boot; existence of a cache directory alone is not integrity.
    with zipfile.ZipFile(bundle) as z:
        expected={};total=0
        for item in z.infolist():
            rel=Path(item.filename);total+=item.file_size
            if (item.is_dir() or rel.is_absolute() or ".." in rel.parts or rel.as_posix()!=item.filename
                    or not FILENAME.fullmatch(item.filename) or item.filename in expected
                    or stat.S_ISLNK((item.external_attr>>16)&0xFFFF)
                    or len(expected)>=100 or total>35*1024*1024):
                raise ValueError("Invalid embedded DOS runtime file")
            with z.open(item) as source:expected[item.filename]=hashlib.file_digest(source,"sha256").hexdigest()
        valid=target.is_dir() and not target.is_symlink()
        if valid:
            for name,digest_value in expected.items():
                dest=target/name
                if (dest.is_symlink() or not dest.is_file() or
                        any(parent.is_symlink() for parent in dest.parents if target in parent.parents)):
                    valid=False;break
                try:
                    with dest.open("rb") as source:actual=hashlib.file_digest(source,"sha256").hexdigest()
                except OSError:valid=False;break
                if actual!=digest_value:valid=False;break
            if valid:
                actual_names={p.relative_to(target).as_posix() for p in target.rglob("*")
                              if p.is_file() or p.is_symlink()}
                valid=actual_names==set(expected)
        if not valid:
            with tempfile.TemporaryDirectory(dir=base,prefix="dos-browser-") as temp:
                stage=Path(temp)/"payload";stage.mkdir()
                for name in expected:
                    dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True)
                    with z.open(name) as source,dest.open("wb") as out:shutil.copyfileobj(source,out)
                if target.exists() or target.is_symlink():
                    # Preserve damaged/mutated old runtime bytes without
                    # touching any private titles or unknown user files.
                    repair=base/"dos-runtime-repair-backup";repair.mkdir(exist_ok=True)
                    previous=Path(tempfile.mkdtemp(prefix=target.name+"-",dir=repair))/target.name
                    os.replace(target,previous)
                stage.replace(target)
    return target


class VirtualDosProcess:
    """A genuine virtual stdin/stdout/exit bridge for AndroidTransport."""
    def __init__(self, generation, id=ID):
        self.generation = generation
        self.id = id
        self.cv = threading.Condition()
        self.commands = deque()
        self.next_command = 1
        self.output = deque()
        self.output_bytes = 0
        self.next_output = 1
        self.returncode = None

    def engineRevision(self):
        return "private-dos-browser-v1-" + next(iter(TITLES[self.id][4].values()))

    def writeUtf8(self, value):
        if not isinstance(value, str) or len(value) > MAX_LINE:
            self.finish(1)
            raise ValueError("Invalid DOS UCI command")
        with self.cv:
            if self.returncode is not None:
                return
            for line in value.splitlines():
                if line.strip() == "quit":
                    # No reply is expected; terminate the genuine disposable VM
                    # on the following browser poll (or page cleanup).
                    self.finish(0)
                    return
                if len(self.commands) >= MAX_COMMANDS:
                    self.finish(1)
                    raise RuntimeError("Private DOS command queue full")
                LOG.info("Private DOS UCI [%s gen=%s] >> %s", self.id, self.generation,
                         line.split()[0] if line.split() else "empty")
                self.commands.append((self.next_command,line))
                self.next_command += 1
            self.cv.notify_all()

    def pending(self, after):
        with self.cv:
            if type(after) is not int or after < 0 or after>=self.next_command:
                raise ValueError("Invalid DOS command acknowledgement")
            while self.commands and self.commands[0][0] <= after:
                self.commands.popleft()
            return list(self.commands)

    def receive(self, number, line):
        with self.cv:
            if self.returncode is not None:
                raise RuntimeError("DOS process ended")
            if number < self.next_output:
                return  # same HTTP result retried; never send duplicate UCI output
            if number != self.next_output or not isinstance(line, str) or "\n" in line or "\r" in line or len(line)>MAX_LINE:
                self.finish(1)
                raise ValueError("Invalid DOS UCI reply")
            if line in ("uciok","readyok") or line.startswith(("id name ","bestmove ","info pv ")):
                LOG.info("Private DOS UCI [%s gen=%s] << %s", self.id, self.generation, line[:120])
            payload=(line+"\n").encode("utf-8")
            if len(self.output)>=256 or self.output_bytes+len(payload)>256*1024:
                self.finish(1)
                raise RuntimeError("Private DOS reply queue full")
            self.output.append(payload);self.output_bytes+=len(payload)
            self.next_output+=1
            self.cv.notify_all()

    def read(self, fd):
        with self.cv:
            self.cv.wait_for(lambda:self.returncode is not None or (fd==1 and bool(self.output)))
            if fd==1 and self.output:
                data=self.output.popleft();self.output_bytes-=len(data);return data
            return b""

    def waitForExit(self):
        with self.cv:
            self.cv.wait_for(lambda:self.returncode is not None)
            return self.returncode

    def finish(self, code):
        with self.cv:
            if self.returncode is None:
                LOG.info("Private DOS UCI [%s gen=%s] exited %s",self.id,self.generation,code)
                self.returncode=code
                self.commands.clear()
                self.cv.notify_all()

    def stop(self, force):
        self.finish(-9 if force else -15)


class DosBridge:
    def __init__(self, base, assets):
        self.assets=Path(assets).resolve()
        self.static={p.relative_to(self.assets).as_posix():p for p in self.assets.rglob("*") if p.is_file() and not p.is_symlink()}
        if not {"index.html","launcher.js","dos-engine.js","dos-runtime/kaissa-worker.js"} <= self.static.keys():
            raise ValueError("Missing private DOS runtime")
        self.private=base.parent/"pico-dos-imports"
        self.private.mkdir(parents=True,exist_ok=True)
        self.import_path=self.private/"kaissa-1.10.zip" # legacy test property
        self.lock=threading.RLock()
        self.client=None;self.ready=set();self.seen=0.0
        self.process=None;self.generation=0
        self.imports=None
        self.engine_dir=None

    def launch_id_for(self, file):
        if self.engine_dir is None:
            return None
        return next((id for id,(profile,*_) in TITLES.items() if Path(file).resolve()==(self.engine_dir/profile).resolve()),None)

    def path_for(self,id):
        return self.private/TITLES[id][3]

    def connected(self,id):
        return id in self.ready and time.monotonic()-self.seen<10

    def hello(self, client, ready):
        with self.lock:
            if self.client and client!=self.client and self.process and self.process.returncode is None:
                if time.monotonic()-self.seen<30:
                    raise RuntimeError("A private DOS session is already active")
                self.process.finish(1)
            self.client=client;self.ready={id for id in ready if id in TITLES and self.path_for(id).is_file()};self.seen=time.monotonic()

    def open(self, id):
        with self.lock:
            if id not in TITLES or not self.connected(id):
                raise RuntimeError("Open Private DOS and import your matching original ZIP first")
            if self.process and self.process.returncode is None:
                raise RuntimeError("Private DOS opponent already active")
            self.generation+=1
            self.process=VirtualDosProcess(self.generation,id)
            return self.process

    def poll(self, client, generation, after):
        with self.lock:
            self.authorize(client)
            self.seen=time.monotonic()
            process=self.process
            if process is None or process.returncode is not None:
                return {"active":False,"generation":self.generation,"commands":[]}
            commands=process.pending(after if generation==process.generation else 0)
            return {"active":True,"generation":process.generation,"id":process.id,"commands":commands}

    def authorize(self, client, generation=None):
        if client != self.client or self.client is None:
            raise PermissionError("Wrong private DOS WebView")
        if generation is not None and (self.process is None or generation!=self.process.generation):
            raise PermissionError("Expired DOS process generation")

    def write_import(self, data, requested=None):
        with self.lock:
            if self.process and self.process.returncode is None:
                raise RuntimeError("Switch opponents before changing private DOS files")
            batch=verified_batch(data)
            if batch is not None:
                if requested is not None:
                    raise ValueError("Batch requires the general Private DOS import")
                return self._write_batch(batch)
            id=verified_zip(data)
            if requested is not None and requested!=id:raise ValueError("ZIP does not match chosen title")
            fd,name=tempfile.mkstemp(prefix=".dos-",dir=self.private)
            try:
                with os.fdopen(fd,"wb") as out:out.write(data)
                Path(name).replace(self.path_for(id))
            finally:
                Path(name).unlink(missing_ok=True)
            return id

    def _write_batch(self, batch):
        # Called with the bridge lock held. Validate the entire outer and every
        # inner archive before this method. Stage every changed file and back
        # up existing bytes before the first replacement. Roll back all prior
        # replacements on ordinary I/O failure; idempotent exact files untouched.
        changed=[]
        with tempfile.TemporaryDirectory(prefix=".dos-batch-",dir=self.private) as tmp:
            stage=Path(tmp); pending=[]; replaced=[]
            for id,data in batch.items():
                dest=self.path_for(id)
                if dest.is_symlink() or (dest.exists() and not dest.is_file()):
                    raise ValueError("Invalid private DOS storage target")
                if dest.is_file() and dest.read_bytes()==data:
                    continue
                source=stage/(id+".new"); backup=stage/(id+".old")
                with source.open("wb") as out:
                    out.write(data); out.flush(); os.fsync(out.fileno())
                if dest.is_file():shutil.copyfile(dest,backup)
                pending.append((id,dest,source,backup))
            try:
                for id,dest,source,backup in pending:
                    source.replace(dest)
                    replaced.append((dest,backup));changed.append(id)
            except OSError:
                for dest,backup in reversed(replaced):
                    if backup.exists():backup.replace(dest)
                    else:dest.unlink(missing_ok=True)
                raise
        self.ready.difference_update(changed)
        return sorted(batch)

    def publish(self, imports):
        if not self.ready:
            return
        from dgt.api import Dgt
        from uci.engine_provider import EngineProvider as provider
        previous=imports._selection(provider);changed=False
        for id in sorted(self.ready):
            profile,label,short,*_=TITLES[id]
            if profile in provider.profiles_by_id:continue
            display=Dgt.DISPLAY_TEXT(web_text=label,large_text=short,medium_text=short[:8],small_text=short[:6],wait=True,beep=False,maxtime=0,devs={"ser","i2c","web"})
            entry={"profile_id":profile,"file":str(self.engine_dir/profile),"name":label,"elo":"","manufacturer":"Old DOS Chess Programs","level_dict":{"Original":{"Analysis":"false","Ponder":"false"}},"text":display}
            provider.favorite_engines.append(entry);changed=True
        if changed:imports._reindex(provider,previous)

    def snapshot(self, daemon):
        if daemon is None or self.launch_id_for(str(getattr(daemon.state,"engine_file",""))) is None:
            return {"active":False}
        state=daemon.state; game=state.game
        return {"active":True,"fen":game.fen(),"root_fen":game.root().fen(),"moves":[m.uci() for m in game.move_stack],"game_generation":state.game_generation}

    def routes(self, app, daemon_getter):
        from tornado import web
        bridge=self
        class NoCache(web.RequestHandler):
            def set_default_headers(self):
                self.set_header("Cache-Control","no-store")
                self.set_header("X-Content-Type-Options","nosniff")
        class Assets(NoCache):
            def get(self, name):
                path=bridge.static.get(name)
                if path is None:raise web.HTTPError(404)
                self.set_header("Content-Type",BROWSER_MIME.get(path.suffix,"text/plain"))
                if path.suffix==".html":self.set_header("Content-Security-Policy",CSP)
                self.write(path.read_bytes())
        class Import(NoCache):
            def get(self,id=None):
                id=id or ID
                if id not in TITLES or not bridge.path_for(id).is_file():raise web.HTTPError(404)
                self.set_header("Content-Type","application/zip")
                self.write(bridge.path_for(id).read_bytes())
            def post(self,id=None):
                if len(self.request.body)>MAX_ZIP:raise web.HTTPError(413)
                try:stored=bridge.write_import(self.request.body,id)
                except (ValueError,zipfile.BadZipFile) as e:raise web.HTTPError(400,reason=str(e))
                except RuntimeError as e:raise web.HTTPError(409,reason=str(e))
                except OSError:raise web.HTTPError(507,reason="Private DOS batch storage failed")
                if isinstance(stored,list):self.write({"stored":True,"ids":stored,"count":len(stored)})
                else:self.write({"stored":True,"id":stored})
        class API(NoCache):
            def get(self, action):
                if action!="state":raise web.HTTPError(405)
                self.write(bridge.snapshot(daemon_getter()))
            def post(self, action):
                if len(self.request.body)>MAX_LINE*2:raise web.HTTPError(413)
                try:
                    payload=json.loads(self.request.body)
                    client=payload["client"]
                    if not isinstance(client,str) or not CLIENT.fullmatch(client):raise ValueError("Invalid DOS client")
                    if action=="hello":
                        if not isinstance(payload.get("ready"),list) or len(payload["ready"])>len(TITLES) or any(type(x) is not str or x not in TITLES for x in payload["ready"]):raise ValueError("Invalid readiness")
                        bridge.hello(client,payload["ready"])
                        if bridge.imports is not None:bridge.publish(bridge.imports)
                        result={"ok":True,"ready":sorted(bridge.ready)}
                    elif action=="poll":
                        result=bridge.poll(client,payload["generation"],payload["after"])
                    elif action in ("line","fail"):
                        with bridge.lock:
                            bridge.authorize(client,payload["generation"])
                            if action=="line":
                                number=payload["number"]
                                if type(number) is not int or number<1:raise ValueError("Invalid DOS reply sequence")
                                bridge.process.receive(number,payload["line"])
                            else:
                                LOG.warning("Private DOS WebView engine stopped: %s",str(payload.get("error",""))[:160])
                                bridge.process.finish(1)
                        result={"ok":True}
                    else:raise web.HTTPError(404)
                    self.write(result)
                except PermissionError as e:raise web.HTTPError(403,reason=str(e))
                except RuntimeError as e:raise web.HTTPError(409,reason=str(e))
                except (KeyError,ValueError,TypeError) as e:raise web.HTTPError(400,reason=str(e))
        app.add_handlers(r"127\.0\.0\.1", [(r"/android/dos/ui/(.*)",Assets),(r"/android/dos/import(?:/([a-z0-9-]+))?",Import),(r"/android/dos/api/(hello|poll|line|fail|state)",API)])
