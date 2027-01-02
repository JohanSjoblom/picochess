"""Android-only synthetic MAME artwork input. The original PicoChess core owns all moves."""
import asyncio, os, re, secrets, time
from pathlib import Path
import chess

MARK = '_android_retro_board_authority'
TICKET = re.compile(r'[a-f0-9]{32}\Z')
MOVE = re.compile(r'[a-h][1-8][a-h][1-8][qrbn]?\Z')

def session_directory(engine):
    """Resolve the actual native process's app-private mailbox, never scan arbitrary sessions.

    This is the app's own Java class and fields, not Android hidden APIs. An absent
    field or unauthorized session fails closed. Keep existing DEX unchanged.
    """
    try:
        from java import cast, jclass
        proc = engine.transport._process
        if str(proc.getClass().getName()) != 'de.molli.picochess.original.RetroUciProcess' or not proc.hasArtworkView():
            return None
        def get(obj, name):
            field = obj.getClass().getDeclaredField(name)
            field.setAccessible(True)
            return field.get(obj)
        mailbox = get(proc, 'artworkMailbox')
        if mailbox is None:return None
        session = cast(jclass('java.io.File'), get(mailbox, 'session'))
        path = Path(str(session.getAbsolutePath()))
        if path.name != 'session' or not TICKET.fullmatch(path.parent.name) or path.parent.parent.name != 'retro-runs':return None
        if not path.is_dir() or path.is_symlink() or path.parent.is_symlink():return None
        if not (path/'plugins'/'picochessbridge'/'artwork_board.lua').is_file():return None
        return path
    except Exception:
        return None

def authority(daemon,retro):
    """Read exact active game/engine/clock revision; no independent game is played."""
    try:
        from dgt.util import EBoard, Mode
        from pgn import ModeInfo
        s=daemon.state; engine=daemon.engine; game=s.game
        profile=retro.launch_id_for(s.engine_file)
        if not profile or not getattr(engine,'_android_retro_transport',False) or not getattr(engine,'_android_retro_artwork_available',False):return None
        path=session_directory(engine)
        if path is None:return None
        no_board=daemon.board_type==EBoard.NOEBOARD and ModeInfo.get_eboard_type()==EBoard.NOEBOARD
        no_pending=not any(getattr(s,n,False) for n in ('done_computer_fen','position_mode','set_position_ack_target_fen','takeback_active','error_fen','position_checkpoint_restore_pending'))
        mode=s.interaction_mode; player=s.play_mode
        normal=mode==Mode.NORMAL and s.variant=='chess' and not game.chess960 and s.artwork_in_use
        lifecycle=getattr(s,'_android_lifecycle',None)
        ready=bool(normal and no_board and no_pending and not getattr(lifecycle,'gated',False)
            and not s.dgtmenu.inside_main_menu() and not engine.is_thinking()
            and s.is_user_turn() and s.get_move_check_board().fen()==game.fen()
            and not s.game_declared and ModeInfo.get_game_ending() in (None,'*') and not game.is_game_over())
        caps=engine.get_mame_capabilities()
        setup=bool(ready and (caps.position or caps.edit))
        generation=s.game_generation; revision=s.user_move_revision
        if type(generation) is not int or type(revision) is not int:return None
        key=(str(path),profile,id(engine),generation,revision,game.fen(),str(mode),str(player),ready,setup)
        # The verified mobile MAME bridge supports queen promotions for all normal profiles;
        # do not expose unsupported underpromotion before a machine capability is proven.
        legal={m.uci() for m in game.legal_moves if not m.promotion or m.promotion==chess.QUEEN} if ready else set()
        return key,game.copy(stack=False),legal,setup,path
    except Exception:
        return None

def snapshot_text(board,token,legal,setup):
    items=[f'{chess.square_name(sq)} {p.piece_type+(0 if p.color else 6)}' for sq,p in board.piece_map().items()]
    return '\n'.join([token,'1' if legal else '0',' '.join(sorted(legal)),board.fen(),'1' if setup else '0',str(int(time.time())),*items])+'\n'

def event_for(data,kind,payload):
    from dgt.api import Event
    key,board,legal,setup,path=data
    if kind=='move' and MOVE.fullmatch(payload) and payload in legal:
        m=chess.Move.from_uci(payload);board.push(m)
        event=Event.REMOTE_MOVE(move=m,fen=board.fen())
    elif kind=='setup' and setup:
        from server import _validate_setup_position_fen
        b,is960=_validate_setup_position_fen(payload,False)
        if is960 or b.castling_rights or b.ep_square is not None:return None
        event=Event.SETUP_POSITION(fen=b.fen(),uci960=False,game=None)
    else:return None
    setattr(event,MARK,(key,kind,payload))
    return event

class BoardSession:
    def __init__(self):self.key=None;self.token='locked';self.used=False;self.path=None;self.board=chess.Board();self.last_text=None
    def refresh(self,data):
        key=data[0] if data else None
        if key!=self.key:
            self.key=key;self.token=secrets.token_hex(16) if key else 'locked';self.used=False
        if data:self.board=data[1]
    def request(self,data,raw):
        self.refresh(data)
        if data is None or self.used or len(raw)>250:return None
        try:token,kind,payload=raw.rstrip('\n').split('|',2)
        except ValueError:return None
        if token!=self.token:return None
        try:event=event_for(data,kind,payload)
        except (ValueError,TypeError):return None
        if event is not None:self.used=True
        return event
    def write(self,path,text):
        if path!=self.path:self.path=path;self.last_text=None
        if text==self.last_text:return
        try:
            tmp=path/'state.tmp';tmp.write_text(text);os.replace(tmp,path/'state');self.last_text=text
        except OSError:pass
    def lock_old(self):
        if self.path:self.write(self.path,snapshot_text(self.board,'locked',set(),False))
        self.path=None;self.last_text=None;self.refresh(None)

async def poll(daemon,retro):
    from utilities import Observable
    session=BoardSession()
    while True:
        try:
            data=authority(daemon,retro)
            if data is None:
                session.lock_old()
            else:
                path=data[-1]
                if session.path is not None and path!=session.path:session.lock_old()
                session.refresh(data)
                session.write(path,snapshot_text(session.board,session.token,data[2] if not session.used else set(),data[3] and not session.used))
                request=path/'request'
                if request.is_file():
                    # No retry after an event is delivered; invalid/stale requests are discarded.
                    raw=request.read_text() if request.stat().st_size<=250 else ''
                    request.unlink()
                    fresh=authority(daemon,retro)
                    event=session.request(fresh,raw)
                    if event is not None:await Observable.fire(event)
        except asyncio.CancelledError:
            session.lock_old();raise
        except Exception:
            session.lock_old()
        await asyncio.sleep(.14)

def install(MainLoop,retro):
    if retro is None:return
    previous=MainLoop.process_main_events
    async def dispatch(daemon,event):
        tag=getattr(event,MARK,None)
        if tag is not None:
            fresh=authority(daemon,retro)
            if fresh is None or fresh[0]!=tag[0]:return
            try:
                check=event_for(fresh,tag[1],tag[2])
                if check is None:return
                if tag[1]=='move' and (check.move!=event.move or check.fen!=event.fen):return
                if tag[1]=='setup' and check.fen!=event.fen:return
            except Exception:return
        return await previous(daemon,event)
    MainLoop.process_main_events=dispatch
    original=MainLoop.initialise
    async def initialise(daemon,*args,**kwargs):
        result=await original(daemon,*args,**kwargs)
        task=asyncio.create_task(poll(daemon,retro))
        daemon.non_main_tasks.add(task);task.add_done_callback(daemon.non_main_tasks.discard)
        return result
    MainLoop.initialise=initialise
