"""Android app-owned PGN Replay & Guess Engine 1.1. Exact native UCI dispatch,
queue and AudioSync algorithm; only process I/O, safe absolute paths and real
MediaPlayer sample clock adapted. No process-global sys.modules or cwd changes.
"""
import ast,base64,errno,builtins,configparser,hashlib,json,logging,os,queue,re,shutil,stat,tempfile,threading,time,types,zipfile
from pathlib import Path
from android_pgn_assets import SOURCE,LEVELS,GAMES,INDEXES
from android_pgn_audio_sync import AudioSync
log=logging.getLogger(__name__)
PROFILE='pgn_engine'; TITLE='PGN Replay & Guess Engine V1.2'
class NativeMusic:
    """Pygame-compatible clock in milliseconds relative to each track start.
    MediaPlayer source position, not wall time, is authoritative. A failed
    sample raises to native engine's explicit fallback rather than deadlocking.
    """
    def __init__(self,audio_dir,player_factory=None):
        self.root=Path(audio_dir).resolve();self.path=None;self.player=None;self.offset_ms=0;self.held_ms=0;self.paused=False;self._factory=player_factory
    def available(self):
        if self._factory is not None:return True
        try:
            from java import jclass
            jclass('android.media.MediaPlayer');return True
        except Exception:return False
    def _new_player(self):
        if self._factory:return self._factory()
        from java import jclass
        return jclass('android.media.MediaPlayer')()
    def load(self,name):
        p=Path(name).resolve()
        if p.parent!=self.root or p.suffix.lower() not in ('.ogg','.mp3','.wav') or not p.is_file():raise RuntimeError('Unapproved or unavailable local PGN audio')
        self.path=p
    def play(self,start=0):
        self.stop()
        if self.path is None:raise RuntimeError('Audio file not selected')
        try:
            self.player=self._new_player();self.player.setDataSource(str(self.path));self.player.prepare()
            self.offset_ms=max(0,int(round(float(start)*1000)));self.held_ms=0;self.paused=False
            if self.offset_ms:
                if self.offset_ms>=int(self.player.getDuration()):raise RuntimeError('Audio seek past duration')
                try:self.player.seekTo(self.offset_ms,3) # SEEK_CLOSEST, Android API >=26
                except (TypeError,AttributeError):self.player.seekTo(self.offset_ms)
                deadline=time.monotonic()+3
                while abs(int(self.player.getCurrentPosition())-self.offset_ms)>250:
                    if time.monotonic()>=deadline:raise RuntimeError('MediaPlayer seek not confirmed')
                    time.sleep(.02)
            self.player.start()
            deadline=time.monotonic()+3
            while not self.player.isPlaying():
                if time.monotonic()>=deadline:raise RuntimeError('MediaPlayer start not confirmed')
                time.sleep(.02)
        except Exception as exc:
            self.stop();raise RuntimeError('Android PGN commentary unavailable') from exc
    def get_pos(self):
        if not self.player:return -1
        if self.paused:return self.held_ms
        try:
            absolute=int(self.player.getCurrentPosition());duration=int(self.player.getDuration())
            if not self.player.isPlaying():
                if duration>0 and absolute>=duration-250:return -1
                raise RuntimeError('MediaPlayer stopped unexpectedly')
            self.held_ms=max(self.held_ms,0,absolute-self.offset_ms);return self.held_ms
        except Exception as exc:raise RuntimeError('Android MediaPlayer position unavailable') from exc
    def get_busy(self):
        if not self.player or self.paused:return False
        try:return bool(self.player.isPlaying())
        except Exception as exc:raise RuntimeError('Android MediaPlayer playback state unavailable') from exc
    def pause(self):
        if self.player and not self.paused:
            try:
                value=self.get_pos()
                if value>=0:self.held_ms=value
                if self.player.isPlaying():self.player.pause()
                self.paused=True
            except Exception as exc:raise RuntimeError('Android PGN audio pause failed') from exc
    def unpause(self):
        if self.player and self.paused:
            try:self.player.start();self.paused=False
            except Exception as exc:raise RuntimeError('Android PGN audio resume failed') from exc
    def stop(self):
        p,self.player=self.player,None;self.paused=False;self.offset_ms=0;self.held_ms=0
        if p:
            try:p.release()
            except Exception:pass

class CommandQueue(queue.Queue):
    """Stop the virtual process even when its native dispatch is waiting."""
    def __init__(self,finished):super().__init__(64);self.finished=finished
    def get(self,*a,**kw):
        if self.finished.is_set():return None
        return super().get(*a,**kw)

class PgnProcess:
    def __init__(self,bridge,music=None):
        self.bridge=bridge;self.music=music or NativeMusic(bridge.audio);self.out=queue.Queue(256);self.done=threading.Event();self.interrupt=threading.Event();self.commands=CommandQueue(self.interrupt);self.returncode=None;self.thread=threading.Thread(target=self.run,daemon=True,name='pgn-engine');self.thread.start()
    def engineRevision(self):return 'android-pgn-1.2-'+hashlib.sha256(SOURCE.encode()).hexdigest()
    def writeUtf8(self,value):
        if self.done.is_set():return
        for line in value.splitlines():
            if len(line)>16384:raise ValueError('PGN UCI command too long')
            if line=='quit':
                self.interrupt.set()
                try:self.commands.put_nowait(None)
                except queue.Full:pass
                return
            if line.startswith('setoption name '):
                name,_,value=line[15:].partition(' value')
                if name in ('pgn_game_file','pgn_audio_file','pgn_audio_index','engine_path'):
                    value=value.strip()
                    if name=='pgn_game_file':value=str(self.bridge.game_path(value))
                    elif name=='pgn_audio_file':value=str(self.bridge.audio_path(value) or '')
                    elif name=='pgn_audio_index':value=str(self.bridge.index_path(value) or '')
                    else:value=str(self.bridge.stockfish)
                    line='setoption name '+name+' value '+value
            self.commands.put_nowait(line)
    def read(self,fd):
        if fd!=1:self.done.wait();return b''
        while not self.done.is_set() or not self.out.empty():
            try:return self.out.get(timeout=.1)
            except queue.Empty:pass
        return b''
    def waitForExit(self):self.done.wait();return self.returncode
    def stop(self,force):
        self.interrupt.set()
        try:self.commands.put_nowait(None)
        except queue.Full:pass
    def _open(self,path,mode='r',*args,**kwargs):
        p=Path(path)
        if p.name in ('pgn_game_info.txt','pgn_engine-log.txt') and not p.is_absolute() and mode=='w':return builtins.open(self.bridge.core/p.name,'w',encoding='utf-8')
        if mode!='r':raise PermissionError('PGN reader is read only')
        p=self.bridge.game_path(str(path));return builtins.open(p,'r',encoding='utf-8-sig',errors='replace')
    def run(self):
        status=0
        try:
            # Exact native source dispatch, replacing only five imported
            # process services and native stdin producer with the Android queue.
            source=SOURCE
            for name in ('last_game.pgn','picochess_game_1.pgn','picochess_game_2.pgn','picochess_game_3.pgn'):
                source=source.replace('games/'+name,str(self.bridge.games/name))
            source=source.replace('engines/mac_x86_64/a-stockf',str(self.bridge.stockfish))
            # Close the original generated metadata log after its final flush.
            source=source.replace('log_p.flush()\n\n\ndef push_uci_move','log_p.flush()\n        log_p.close()\n\n\ndef push_uci_move')
            tree=ast.parse(source);counts=dict(imports=0,environment=0,queue=0,reader=0,thread=0);nodes=[]
            for node in tree.body:
                if (isinstance(node,ast.Import) and len(node.names)==1 and node.names[0].name in ('sys','time','pygame')) or (isinstance(node,ast.ImportFrom) and node.module=='audio_sync'):
                    counts['imports']+=1;continue
                if isinstance(node,ast.Expr) and ast.unparse(node).startswith('os.environ.setdefault('):counts['environment']+=1;continue
                if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id=='commands':counts['queue']+=1;continue
                if isinstance(node,ast.FunctionDef) and node.name=='read_commands':counts['reader']+=1;continue
                if isinstance(node,ast.Expr) and ast.unparse(node).startswith('threading.Thread(target=read_commands,'):counts['thread']+=1;continue
                nodes.append(node)
            if counts!=dict(imports=4,environment=1,queue=1,reader=1,thread=1):raise RuntimeError('Unexpected original PGN 1.1 process service shape')
            def output(*args,**kwargs):self.out.put_nowait((' '.join(map(str,args))+'\n').encode())
            available=getattr(self.music,'available',lambda:True)
            mixer=types.SimpleNamespace(init=lambda:None,get_init=lambda:(44100,-16,2) if available() else None,music=self.music)
            scope={'__name__':'android_pgn_native_11','print':output,'open':self._open,'pygame':types.SimpleNamespace(mixer=mixer,error=RuntimeError),'sys':types.SimpleNamespace(stdout=types.SimpleNamespace(flush=lambda:None),exit=lambda code:(_ for _ in ()).throw(SystemExit(code))),'time':types.SimpleNamespace(time=time.time,sleep=lambda sec:self.interrupt.wait(sec)),'commands':self.commands,'AudioSync':AudioSync}
            exec(compile(ast.Module(nodes,[]),'pgn_engine_1_2.py','exec'),scope)
        except SystemExit as exc:status=int(exc.code or 0)
        except Exception:log.exception('PGN replay transport failed');status=1
        finally:
            self.music.stop()
            if 'scope' in locals() and scope.get('log') is not None:scope['log'].close()
            self.returncode=status;self.done.set()

# Generic PGN pack support reconstructed from the proven private runtime contract.
MAX_ENTRIES=600
MAX_TOTAL=3*1024**3
RESERVE=200*1024**2
KINDS={'.pgn':('games',20*1024**2),'.json':('indexes',4*1024**2),'.ogg':('audio',400*1024**2),'.mp3':('audio',400*1024**2),'.wav':('audio',400*1024**2)}
FOLDERS={'games':('pgn_games',),'audio':('pgn_audio',),'indexes':('pgn_indexes',)}
LEVEL_FILES=('levels.ini','pgn_engine.uci')
LEVEL_KEYS={'pgn_game_file','pgn_audio_file','pgn_audio_index','max_guess','think_time','pgn_audio_sync','game_sequence'}
OWN_GAMES='games'
class PgnImportError(ValueError): pass

def parse_levels(text):
    """Return validated relative pack levels; external paths are never used."""
    c=configparser.ConfigParser(interpolation=None);c.optionxform=str
    try:c.read_string(text)
    except configparser.Error as exc:raise PgnImportError('Level list is not readable') from exc
    if len(c.sections())>500:raise PgnImportError('Too many levels in the list')
    result={}
    for name in c.sections():
        if not (1<=len(name)<=40 and name.isprintable()) or name=='DEFAULT':raise PgnImportError('Invalid level name')
        v={k:x.strip() for k,x in c[name].items() if k in LEVEL_KEYS}
        # Older generated .uci files explicitly store blank optional audio/index values.
        for k in ('pgn_audio_file','pgn_audio_index'):
            if not v.get(k):v.pop(k,None)
        if any(len(x)>300 or not x.isprintable() for x in v.values()):raise PgnImportError('Invalid level option')
        game=Path(v.get('pgn_game_file','').replace('\\','/'))
        if game.suffix.lower()!='.pgn' or game.parent==Path(OWN_GAMES):continue
        v['pgn_game_file']=game.name
        for k,ends in (('pgn_audio_file',('.ogg','.mp3','.wav')),('pgn_audio_index',('.json',))):
            if v.get(k):
                f=Path(v[k].replace('\\','/'))
                if f.suffix.lower() not in ends:raise PgnImportError('Invalid file in level list')
                v[k]=f.name
            else:v.pop(k,None)
        for k in ('max_guess','think_time'):
            if k in v and not re.fullmatch(r'\d{1,4}',v[k]):raise PgnImportError('Invalid level option')
        if v.get('pgn_audio_sync','false') not in ('true','false') or v.get('game_sequence','backward') not in ('backward','forward','random'):raise PgnImportError('Invalid level option')
        result[name]=v
    return result

def _check_content(path,kind):
    if kind=='audio':
        with path.open('rb') as f:head=f.read(12)
        if not (head[:4]==b'OggS' or head[:3]==b'ID3' or (head[:1]==b'\xff' and len(head)>1 and head[1]&224==224) or (head[:4]==b'RIFF' and head[8:12]==b'WAVE')):raise PgnImportError('Not an audio file: '+path.name)
    elif kind=='indexes':
        try:json.loads(path.read_text(encoding='utf-8-sig'))
        except ValueError as exc:raise PgnImportError('Not a time index: '+path.name) from exc
    else:
        import chess.pgn
        with path.open(encoding='utf-8-sig',errors='replace') as f:
            if '\x00' in f.read(65536):raise PgnImportError('Not a PGN file: '+path.name)
            f.seek(0)
            if not chess.pgn.read_game(f):raise PgnImportError('No game in '+path.name)

def checked_entries(archive):
    """Reject traversal, symlinks, encryption, oversized/duplicate entries before extraction."""
    result=[];seen=set();total=0;infos=archive.infolist()
    if len(infos)>MAX_ENTRIES*2:raise PgnImportError('Too many files in the ZIP')
    for e in infos:
        raw=e.filename
        if '\\' in raw or '\x00' in raw or raw.startswith('/') or ':' in raw:raise PgnImportError('Invalid path in the ZIP')
        parts=raw.rstrip('/').split('/')
        if any(x in parts for x in ('..','.','')):raise PgnImportError('Invalid path in the ZIP')
        if stat.S_ISLNK((e.external_attr>>16)&65535) or e.flag_bits&1:raise PgnImportError('Links and encrypted files are not allowed')
        if parts[0]=='__MACOSX' or parts[-1]=='.DS_Store' or e.is_dir():continue
        name=parts[-1]
        if name.startswith('.') or not name.isprintable() or len(name.encode())>200:raise PgnImportError('Invalid file name in the ZIP')
        if name.lower() in LEVEL_FILES:kind,limit='levels',1048576
        else:
            kind,limit=KINDS.get(Path(name).suffix.lower(),(None,0))
            if kind is None:raise PgnImportError('Not allowed in a PGN collection: '+name)
            if any(part in names for part in parts[:-1] for k,names in FOLDERS.items() if k!=kind):raise PgnImportError('File in the wrong folder: '+name)
        key=(kind,name.casefold())
        if key in seen:raise PgnImportError('File appears twice: '+name)
        seen.add(key);total+=e.file_size
        if e.file_size>limit or total>MAX_TOTAL or len(seen)>MAX_ENTRIES:raise PgnImportError('PGN collection is too large')
        if kind!='audio' and e.file_size>1048576 and e.file_size>200*max(1,e.compress_size):raise PgnImportError('Implausible compression in the ZIP')
        result.append((e,kind,name))
    if not any(k in ('games','audio','indexes') for _,k,_ in result):raise PgnImportError('No PGN collection in the ZIP')
    return result

class PgnBridge:
    def __init__(self,base,core,engine_dir,stockfish):
        base=Path(base).resolve()
        self.core=Path(core).resolve();self.engine_dir=Path(engine_dir).resolve();self.stockfish=Path(stockfish).resolve();self.games=(Path(base)/'games').resolve();self.library=(Path(base)/'pgn-library').resolve();self.audio=(Path(base).parent/'pico-pgn-audio').resolve();self.indexes=(Path(base)/'pgn-indexes').resolve();self.library.mkdir(exist_ok=True);self.audio.mkdir(exist_ok=True);self.games.mkdir(exist_ok=True);self.indexes.mkdir(exist_ok=True)
        self.level_file=Path(base)/'pgn-levels.ini';self.inbox=Path(base).parent/'pico-pgn-import';self.import_lock=threading.Lock();self._recover_import();shutil.rmtree(self.inbox,ignore_errors=True)
        for root,contents in ((self.library,GAMES),(self.indexes,INDEXES)):
            for name,value in contents.items():
                p=root/name;data=base64.b64decode(value)
                if not p.is_file():p.write_bytes(data)
        self._migrate_local_levels()
        self.write_profile()
    @staticmethod
    def _sync_directory(path):
        fd=os.open(str(path),os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def _recovery_target(self,target):
        """A journal may only name the exact app-owned PGN import roots and
        generated level/profile paths. Never follow linked paths."""
        if not target.is_absolute() or target.is_symlink() or ".." in target.parts:return False
        if target.parent.is_symlink() or target.parent.resolve()!=target.parent:return False
        if target in (self.level_file.absolute(),self.engine_dir/(PROFILE+'.uci')):return True
        kinds={self.library:('.pgn',),self.audio:('.ogg','.mp3','.wav'),self.indexes:('.json',)}
        if target.parent in kinds:
            name=target.name
            return (not name.startswith('.') and name.isprintable() and len(name.encode())<=200
                    and target.suffix.lower() in kinds[target.parent])
        # A core upgrade can interrupt recovery of the previous generated
        # profile. Limit that case to the known private core layout.
        if self.core.name.startswith("core-") and target.name==PROFILE+'.uci':
            try:parts=target.relative_to(self.core.parent).parts
            except ValueError:return False
            if len(parts)==4 and re.fullmatch(r"core-[a-f0-9]{16}",parts[0]) and parts[1:3]==("engines","aarch64"):
                return True
        return False

    def _recover_import(self):
        journal=self.inbox/'journal.json'
        if not journal.exists() and not journal.is_symlink():return
        if journal.is_symlink() or self.inbox.is_symlink() or journal.stat().st_size>1048576:
            raise OSError("Invalid PGN import journal")
        rows=json.loads(journal.read_text(encoding='utf-8'))
        if not isinstance(rows,list) or len(rows)>MAX_ENTRIES+2:
            raise OSError("Invalid PGN import journal rows")
        backup_dir=self.inbox/'backup'
        checked=[];seen=set()
        # Validate all rows before touching any file. In particular a malformed
        # journal must not turn a rollback into deletion of an arbitrary path.
        for i,row in enumerate(rows):
            if not isinstance(row,list) or len(row)!=2 or not isinstance(row[0],str):
                raise OSError("Invalid PGN import journal row")
            path,backup=row;target=Path(path)
            if not self._recovery_target(target) or target in seen:
                raise OSError("Invalid PGN import recovery target")
            if target.exists() and not target.is_file():raise OSError("Invalid PGN recovery target type")
            seen.add(target);saved=None
            if backup is not None:
                if not isinstance(backup,str):raise OSError("Invalid PGN recovery backup")
                saved=Path(backup)
                if (saved!=backup_dir/str(i) or backup_dir.is_symlink() or saved.is_symlink()
                    or not saved.is_file() or saved.resolve()!=saved):
                    raise OSError("Invalid or missing PGN recovery backup")
            checked.append((target,saved))
        # A completed transaction removes the journal first. An interrupted
        # transaction restores every overwritten file and removes new files.
        for target,saved in reversed(checked):
            if saved is not None:
                fd,name=tempfile.mkstemp(prefix=".pgn-rollback-",dir=target.parent)
                os.close(fd);temp=Path(name)
                try:
                    temp.unlink()
                    self._link_or_verified_copy(saved,temp)
                    os.replace(temp,target)
                finally:temp.unlink(missing_ok=True)
            elif target.exists():target.unlink()
            self._sync_directory(target.parent)
        journal.unlink()
        self._sync_directory(self.inbox)
    @staticmethod
    def _backup_identity(s):
        return (s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns)
    def _copy_import_backup(self,target,backup,before):
        # The inbox and all managed roots are app-private. Refuse links,
        # substituted source inodes and partial backups; never overwrite a backup.
        if shutil.disk_usage(backup.parent).free<before.st_size+RESERVE:
            raise PgnImportError('Not enough free storage for a safe PGN backup')
        flags=getattr(os,'O_NOFOLLOW',0)
        source=os.open(target,os.O_RDONLY|flags)
        with os.fdopen(source,'rb') as src:
            if self._backup_identity(os.fstat(src.fileno()))!=self._backup_identity(before):
                raise PgnImportError('PGN import target changed')
            dest=os.open(backup,os.O_RDWR|os.O_CREAT|os.O_EXCL|flags,0o600)
            with os.fdopen(dest,'w+b') as dst:
                digest=hashlib.sha256();size=0
                while chunk:=src.read(1048576):
                    digest.update(chunk);size+=len(chunk)
                    if size>before.st_size:raise PgnImportError('PGN import target changed')
                    dst.write(chunk)
                if size!=before.st_size or self._backup_identity(os.fstat(src.fileno()))!=self._backup_identity(before):
                    raise PgnImportError('PGN import target changed')
                os.fchmod(dst.fileno(),stat.S_IMODE(before.st_mode))
                dst.flush();os.fsync(dst.fileno())
                dst.seek(0);verified=hashlib.sha256()
                while chunk:=dst.read(1048576):verified.update(chunk)
                after=os.fstat(dst.fileno());named=backup.lstat()
                if (not stat.S_ISREG(after.st_mode) or after.st_size!=size or
                        (named.st_dev,named.st_ino)!=(after.st_dev,after.st_ino) or
                        verified.digest()!=digest.digest()):
                    raise PgnImportError('PGN backup verification failed')
    def _link_or_verified_copy(self,target,backup,before=None):
        before=target.lstat() if before is None else before
        if not stat.S_ISREG(before.st_mode):raise PgnImportError('Invalid existing PGN import target')
        try:
            os.link(target,backup,follow_symlinks=False)
        except OSError as exc:
            if exc.errno not in (errno.EACCES,errno.EPERM,errno.EOPNOTSUPP,errno.ENOTSUP,errno.EXDEV):raise
            # Android SELinux can forbid hardlinks in app-private storage.
            self._copy_import_backup(target,backup,before)
        else:
            saved=backup.lstat()
            if not stat.S_ISREG(saved.st_mode) or (saved.st_dev,saved.st_ino)!=(before.st_dev,before.st_ino):
                raise PgnImportError('PGN backup target changed')
        if self._backup_identity(target.lstat())!=self._backup_identity(before):
            raise PgnImportError('PGN import target changed')
    def _begin_import(self,targets):
        journal=self.inbox/'journal.json'
        backup_dir=self.inbox/'backup'
        backup_dir.mkdir()
        rows=[]
        for i,target in enumerate(targets):
            backup=None
            try: before=target.lstat()
            except FileNotFoundError: before=None
            if before is not None:
                backup=backup_dir/str(i)
                self._link_or_verified_copy(target,backup,before)
            rows.append((str(target),str(backup) if backup else None))
        # A rollback may itself need a verified copy on Android. Reserve
        # room for the largest backup before any target can be changed.
        largest=max((Path(saved).stat().st_size for _,saved in rows if saved is not None),default=0)
        if shutil.disk_usage(backup_dir).free<largest+RESERVE:
            raise PgnImportError('Not enough free storage for safe PGN recovery')
        self._sync_directory(backup_dir)
        temp=journal.with_suffix('.tmp')
        with temp.open('w',encoding='utf-8') as f:
            json.dump(rows,f);f.flush();os.fsync(f.fileno())
        os.replace(temp,journal)
        self._sync_directory(self.inbox)
    def _finish_import(self):
        (self.inbox/'journal.json').unlink()
        self._sync_directory(self.inbox)
    def _save_levels(self,levels):
        c=configparser.ConfigParser(interpolation=None);c.optionxform=str;c.read_dict(levels)
        temp=self.level_file.with_suffix('.tmp')
        with temp.open('w',encoding='utf-8') as f:c.write(f);f.flush();os.fsync(f.fileno())
        os.replace(temp,self.level_file)
        self._sync_directory(self.level_file.parent)
    def _migrate_local_levels(self):
        # Existing imported catalogue is authoritative; never replace it. Older
        # app-private generated .uci may retain the prior user-only metadata.
        if self.level_file.exists():return
        candidates=[self.engine_dir/(PROFILE+'.uci')]
        parent=self.core.parent
        if self.core.name.startswith('core-'):
            candidates.extend(sorted(parent.glob('core-*/engines/aarch64/pgn_engine.uci'),key=lambda p:p.stat().st_mtime,reverse=True))
        for candidate in candidates:
            if not candidate.is_file() or candidate.stat().st_size>1048576:continue
            try:
                rows=parse_levels(candidate.read_text(encoding='utf-8'));rows={n:v for n,v in rows.items() if (self.library/v['pgn_game_file']).is_file()}
            except (OSError,ValueError):continue
            if rows:self._save_levels(rows);return
    def write_profile(self):
        uci=configparser.ConfigParser(interpolation=None);uci.optionxform=str;uci.read_dict(self.levels());profile=self.engine_dir/(PROFILE+'.uci')
        temp=profile.with_suffix('.tmp')
        with temp.open('w',encoding='utf-8') as f:uci.write(f);f.flush();os.fsync(f.fileno())
        os.replace(temp,profile)
        self._sync_directory(profile.parent)
    def game_path(self,value):
        # Allow only previously mapped absolute private paths, or native defaults.
        original=Path(value)
        if not original.is_absolute():
            if original.parent==Path('games'):original=self.games/original.name
            elif original.parent==Path('engines/pgn_engine/pgn_games'):original=self.library/original.name
        p=original.resolve()
        if p.parent not in (self.games,self.library) or p.suffix.lower()!='.pgn':raise PermissionError('PGN path not in local app-owned game directories')
        return p
    def audio_path(self,value):
        if not value:return None
        original=Path(value)
        if not original.is_absolute() and original.parent==Path('engines/pgn_engine/pgn_audio'):original=self.audio/original.name
        p=original.resolve()
        if p.parent!=self.audio or p.suffix.lower() not in ('.ogg','.mp3','.wav'):raise PermissionError('Audio path not in local private PGN audio directory')
        return p if p.is_file() else None
    def index_path(self,value):
        if not value:return None
        original=Path(value)
        if not original.is_absolute() and original.parent==Path('engines/pgn_engine/pgn_indexes'):original=self.indexes/original.name
        p=original.resolve()
        if p.parent!=self.indexes or p.suffix.lower()!='.json':raise PermissionError('Index not in local PGN timestamp directory')
        return p if p.is_file() else None
    def levels(self):
        c=configparser.ConfigParser(interpolation=None);c.read_string(LEVELS);result={}
        known={name:dict(options) for name,options in c.items() if name!='DEFAULT'}
        own={n for n,v in known.items() if '/pgn_games/' not in v['pgn_game_file']}
        for name,options in self.imported_levels().items():
            if name not in own:known[name]=options
        for name,v in known.items():
            game=Path(v['pgn_game_file']).name
            if name not in own and not (self.library/game).is_file():continue
            v['pgn_game_file']=str((self.games if name in own else self.library)/game)
            v['engine_path']=str(self.stockfish)
            v['pgn_audio_file']=str(self.audio/Path(v['pgn_audio_file']).name) if 'pgn_audio_file' in v else ''
            v['pgn_audio_index']=str(self.indexes/Path(v['pgn_audio_index']).name) if 'pgn_audio_index' in v else ''
            v.setdefault('pgn_audio_sync','false');v.setdefault('game_sequence','backward');v['Analysis']='false';result[name]=v
        return result
    def imported_levels(self):
        try:return parse_levels(self.level_file.read_text(encoding='utf-8'))
        except FileNotFoundError:return {}
        except (OSError,ValueError):log.exception('Imported PGN level list ignored');return {}
    def import_zip(self,path):
        """Check complete ZIP, unpack aside, then move validated files into place."""
        if not self.import_lock.acquire(blocking=False):raise PgnImportError('Another PGN import is still running')
        stage=None
        try:
            self._recover_import()
            with zipfile.ZipFile(path) as archive:
                entries=checked_entries(archive);need=sum(e.file_size for e,_,_ in entries)
                if shutil.disk_usage(self.library).free<need+RESERVE:raise PgnImportError('Not enough free storage for this PGN collection')
                self.inbox.mkdir(exist_ok=True);stage=Path(tempfile.mkdtemp(prefix='neu-',dir=self.inbox));ready=[];levels={}
                for e,kind,name in entries:
                    (stage/kind).mkdir(exist_ok=True);target=stage/kind/name;size=0
                    with archive.open(e) as src,target.open('wb') as dst:
                        while chunk:=src.read(1048576):
                            size+=len(chunk)
                            if size>e.file_size:raise PgnImportError('Damaged ZIP')
                            dst.write(chunk)
                        dst.flush();os.fsync(dst.fileno())
                    if size!=e.file_size:raise PgnImportError('Damaged ZIP')
                    if kind=='levels':levels.update(parse_levels(target.read_text(encoding='utf-8-sig')))
                    else:_check_content(target,kind);ready.append((kind,name,target))
                counts=dict(games=0,audio=0,indexes=0)
                merged=dict(self.imported_levels(),**levels)
                if not levels:
                    listed={Path(v['pgn_game_file']).name for v in self.levels().values()}
                    for kind,name,_ in ready:
                        if kind=='games' and name not in listed:
                            stem=Path(name).stem[:40]
                            if stem not in merged:merged[stem]=dict(pgn_game_file=name,max_guess='0',think_time='1')
                if len(merged)>500:raise PgnImportError('Too many imported levels in the merged list')
                files=[(kind,target,getattr(self,{'games':'library'}.get(kind,kind))/name)
                       for kind,name,target in sorted(ready,key=lambda row:row[0])]
                self._begin_import([final for _,_,final in files]+[self.level_file,self.engine_dir/(PROFILE+'.uci')])
                for kind,target,final in files:
                    os.replace(target,final);self._sync_directory(final.parent);counts[kind]+=1
                self._save_levels(merged)
                self.write_profile()
                counts['levels']=len(self.levels())
                self._finish_import()
                return counts
        except (zipfile.BadZipFile,EOFError,UnicodeError,NotImplementedError) as exc:raise PgnImportError('Damaged or unsupported ZIP') from exc
        finally:
            try:
                self._recover_import()
                shutil.rmtree(self.inbox,ignore_errors=True)
            finally:self.import_lock.release()
    def refresh(self,imports):
        from uci.engine_provider import EngineProvider as provider
        entry=provider.profiles_by_id.get(PROFILE)
        if entry is not None:imports.provider_custom_store._publish(entry,self.levels(),menu=imports.menu,provider=provider)
    def routes(self,app,imports):
        import asyncio
        from tornado import web
        bridge=self
        class Import(web.RequestHandler):
            def set_default_headers(self):self.set_header('Cache-Control','no-store');self.set_header('X-Content-Type-Options','nosniff')
            async def post(self):
                if self.request.body:raise web.HTTPError(400)
                upload=bridge.inbox/'upload.zip'
                if not upload.is_file():raise web.HTTPError(404)
                try:result=await asyncio.to_thread(bridge.import_zip,upload)
                except PgnImportError as exc:self.set_status(400);self.write({'error':str(exc)});return
                except OSError:log.exception('PGN import');self.set_status(507);self.write({'error':'PGN collection could not be stored'});return
                bridge.refresh(imports);self.write(result)
        app.add_handlers(r'127\.0\.0\.1',[('/android/pgn/import',Import)])
    def launch_id_for(self,path):return PROFILE if Path(path).resolve()==(self.engine_dir/PROFILE) else None
    def open(self):return PgnProcess(self)
    def publish(self,imports):
        from dgt.api import Dgt
        from uci.engine_provider import EngineProvider as provider
        if PROFILE in provider.profiles_by_id:return
        display=Dgt.DISPLAY_TEXT(web_text='PGN Engine',large_text='PGN Engine',medium_text='PGN Eng.',small_text='PGN',wait=True,beep=False,maxtime=0,devs={'ser','i2c','web'})
        previous=imports._selection(provider);provider.favorite_engines.append({'profile_id':PROFILE,'file':str(self.engine_dir/PROFILE),'name':'PGN Engine','elo':'','manufacturer':'Other','level_dict':self.levels(),'text':display});imports._reindex(provider,previous)
