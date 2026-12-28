"""Android app-owned PGN Replay & Guess Engine 1.1. Exact native UCI dispatch,
queue and AudioSync algorithm; only process I/O, safe absolute paths and real
MediaPlayer sample clock adapted. No process-global sys.modules or cwd changes.
"""
import ast,base64,builtins,configparser,hashlib,logging,queue,threading,time,types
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

class PgnBridge:
    def __init__(self,base,core,engine_dir,stockfish):
        self.core=Path(core).resolve();self.engine_dir=Path(engine_dir).resolve();self.stockfish=Path(stockfish).resolve();self.games=(Path(base)/'games').resolve();self.library=(Path(base)/'pgn-library').resolve();self.audio=(Path(base).parent/'pico-pgn-audio').resolve();self.indexes=(Path(base)/'pgn-indexes').resolve();self.library.mkdir(exist_ok=True);self.audio.mkdir(exist_ok=True);self.games.mkdir(exist_ok=True);self.indexes.mkdir(exist_ok=True)
        for root,contents in ((self.library,GAMES),(self.indexes,INDEXES)):
            for name,value in contents.items():
                p=root/name;data=base64.b64decode(value)
                # App-owned copies: a damaged or older file is renewed, never fatal.
                if not p.is_file() or p.read_bytes()!=data:p.write_bytes(data)
        uci=configparser.ConfigParser(interpolation=None);uci.optionxform=str;uci.read_dict(self.levels());profile=self.engine_dir/(PROFILE+'.uci')
        with profile.open('w',encoding='utf-8') as f:uci.write(f)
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
        for name,options in c.items():
            if name=='DEFAULT':continue
            v=dict(options);game=v['pgn_game_file'];v['pgn_game_file']=str((self.library if '/pgn_games/' in game else self.games)/Path(game).name)
            v['engine_path']=str(self.stockfish) # native 1.1 still accepts legacy harmless option
            v['pgn_audio_file']=str(self.audio/Path(v['pgn_audio_file']).name) if 'pgn_audio_file' in v else ''
            v['pgn_audio_index']=str(self.indexes/Path(v['pgn_audio_index']).name) if 'pgn_audio_index' in v else ''
            v.setdefault('pgn_audio_sync','false');v.setdefault('game_sequence','backward');v['Analysis']='false';result[name]=v
        return result
    def launch_id_for(self,path):return PROFILE if Path(path).resolve()==(self.engine_dir/PROFILE) else None
    def open(self):return PgnProcess(self)
    def publish(self,imports):
        from dgt.api import Dgt
        from uci.engine_provider import EngineProvider as provider
        if PROFILE in provider.profiles_by_id:return
        display=Dgt.DISPLAY_TEXT(web_text='PGN Engine',large_text='PGN Engine',medium_text='PGN Eng.',small_text='PGN',wait=True,beep=False,maxtime=0,devs={'ser','i2c','web'})
        previous=imports._selection(provider);provider.favorite_engines.append({'profile_id':PROFILE,'file':str(self.engine_dir/PROFILE),'name':'PGN Engine','elo':'','manufacturer':'Other','level_dict':self.levels(),'text':display});imports._reindex(provider,previous)
