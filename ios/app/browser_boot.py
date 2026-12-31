"""Experimental browser bootstrap for the original PicoChess 4.x application.

Only OS-facing boundaries are overridden. picochess.main(), MainLoop,
configuration, DgtMenu, DgtDisplay, Dispatcher, PicoTutor, PicoTalker,
PgnDisplay, WebDisplay and the original event stream are not rewritten.
"""
import asyncio, json, os, sys, signal, types, time
from pathlib import Path
import browser_host
import browser_platform as bp

bp.install_import_adapters()
import chess
import picochess
import mainloop
from dgt.api import Event
from dgt.menu import DgtMenu
import dgt.menu as browser_menu
from utilities import Observable
from uci.architecture import local_engine_directory
from picotalker import PicoTalkerDisplay
# Original event and clip selection remain unchanged; only the browser's
# encoding boundary selects a compatible copy when present.
_original_voice_encoder=PicoTalkerDisplay._encode_voice_file_for_web
def _encode_voice_file_for_web(voice_file,speed_factor):
    p=Path(voice_file)
    compatible=p.with_suffix(".mp3")
    return _original_voice_encoder(str(compatible if p.suffix.lower()==".ogg" and compatible.is_file() else p),speed_factor)
PicoTalkerDisplay._encode_voice_file_for_web=staticmethod(_encode_voice_file_for_web)
import pairing_ipc
import server, web_history
import browser_http
import browser_board
import browser_ini
import browser_narrator
browser_narrator.install(picochess)
bp.install_engine_transport()

upstream_revision="8be2c412ad34dedba4e9b30c33d95527acb2a5f4"
main_instance=None
initialized=asyncio.Event()
web_events=[]
original_thread=asyncio.to_thread

def install_browser_bootstrap():
    # Browser/Pyodide already owns the event loop; there is no underlying OS
    # selector to register separately.
    class ExistingBrowserLoop:
        def install(self): return None
    picochess.AsyncIOMainLoop=ExistingBrowserLoop
    # Host operations not meaningful in a PWA. No OS calls are silently
    # redirected to the machine running the test.
    def volume(self, factor):
        browser_host.web_event(json.dumps({"event":"BrowserVolume","factor":factor}))
    DgtMenu._set_volume_voice=volume
    async def no_unix_pairing(self):
        raise OSError("Native pairing IPC requires a board bridge")
    pairing_ipc.PairingBridge.start=no_unix_pairing
    def browser_location():return ("Local browser","","")
    mainloop.get_location=browser_location
    # Browser artwork is handled by the existing iframe controls. Native OS
    # window-switch commands are unavailable in WebAssembly and must not run.
    mainloop.get_window_command=lambda *_:None
    def browser_tags():return []
    browser_menu.get_tags=browser_tags
    class PortMainLoop(mainloop.MainLoop):
        def __init__(self,*args,**kwargs):
            global main_instance
            super().__init__(*args,**kwargs)
            main_instance=self
            self.artwork_overlay.show_artwork=lambda: browser_host.web_event(json.dumps({"event":"BrowserShowArtwork"}))
            self.browser_artwork_visible=False
        def artwork_shown(self):
            return super().artwork_shown()
        async def switch_artwork_window(self):
            from dgt.util import EBoard
            if self.board_type != EBoard.NOEBOARD:
                browser_host.web_event(json.dumps({"event": "BrowserToggleArtwork"}))
        async def restart_retro_engine(self):
            self.browser_retro_restarting=True
            try:
                await super().restart_retro_engine()
                # No physical board sends a fresh starting-position scan in a
                # screen-only browser; sync DgtMenu's duplicate-FEN filter.
                from dgt.util import EBoard
                if self.board_type==EBoard.NOEBOARD:
                    self.state.dgtmenu.set_dgt_fen(self.state.game.board_fen())
            finally:
                self.browser_retro_restarting=False
        async def process_main_events(self,event):
            if isinstance(event,Event.SET_VOICE):
                speaker=getattr(event,"speaker","")
                if speaker and speaker!="mute":
                    voice_id=str(event.lang)+":"+str(speaker)
                    if not await browser_host.ensure_voice(voice_id):
                        print("Private voice unavailable: "+voice_id)
                        return
            if isinstance(event,Event.SET_OPENING_BOOK):
                book_file=event.book["file"]
                if not await browser_host.ensure_book(book_file):
                    print("Private opening book unavailable: "+book_file)
                    return
            switching=isinstance(event,Event.NEW_ENGINE)
            if switching and replay_media_engine(event.eng.get('file','')) and not await browser_host.ensure_pgn_games():
                print('Prepare the private PGN library while connected before selecting PGN Engine.')
                return
            if switching:self.browser_engine_switching=True
            try:
                result=await super().process_main_events(event)
                if isinstance(event,Event.NEW_GAME) or (switching and self.emulation_mode()):
                    # No physical board sends a fresh scan after a screen-only
                    # new game or MAME engine selection (which resets the board).
                    # Match the existing Retro-restart adapter and reset the
                    # duplicate-FEN filter only to the actual canonical game.
                    from dgt.util import EBoard
                    if self.board_type==EBoard.NOEBOARD and self.state.game:
                        self.state.dgtmenu.set_dgt_fen(self.state.game.board_fen())
                return result
            finally:
                if switching:self.browser_engine_switching=False
        def get_last_update_status(self):return None
        def get_git_status(self):return "PWA "+upstream_revision[:8]
        async def initialise(self,time_text):
            await super().initialise(time_text)
            initialized.set()
    picochess.MainLoop=PortMainLoop
    # Persist precisely the files the original PGN display saves. The
    # original PGN generator, game event handling, and replay stay unchanged.
    from pgn import PgnDisplay
    save_slot=PgnDisplay._save_pgn
    save_finished=PgnDisplay._save_and_email_pgn
    process_pgn=PgnDisplay._process_message
    def mark_slot(self,message):
        save_slot(self,message);self._browser_archive_dirty=True
    async def mark_finished(self,message):
        await save_finished(self,message);self._browser_archive_dirty=True
    async def persistent_pgn(self,message):
        await process_pgn(self,message)
        if getattr(self,"_browser_archive_dirty",False):
            self._browser_archive_dirty=False
            await browser_host.persist_archive()
    PgnDisplay._save_pgn=mark_slot
    PgnDisplay._save_and_email_pgn=mark_finished
    PgnDisplay._process_message=persistent_pgn
    # async thread calls must be limited to known virtual-FS / UI operations.
    # This is deliberately fail-closed for unsupported OS behavior.
    approved={"get_last_update_status","get_git_status","_set_volume_voice","volume","_encode_voice_file_for_web","browser_location","browser_tags"}
    async def browser_to_thread(func,*a,**kw):
        if func is mainloop._read_pgn_engine_games:
            # This exact upstream reader can use the browser-owned virtual FS;
            # don't allow arbitrary host file paths or OS thread calls.
            if len(a)!=1 or kw:return []
            p=Path(a[0])
            catalog=json.loads(Path('pgn-catalog.json').read_text()) if Path('pgn-catalog.json').is_file() else {'games':[]}
            if any((p.parent==directory and p.name in catalog['games']) or (p.parent==Path('/upstream/games') and p.name in archives) for _,directory,archives in replay_media_entries()):
                await asyncio.sleep(0)
                return func(*a,**kw)
            return []
        if func is server._save_engine_favorite:
            await asyncio.sleep(0)
            return func(*a,**kw)
        if getattr(func,"__name__","") in approved:
            await asyncio.sleep(0)
            return func(*a,**kw)
        # Only the actual DGT hardware facade bound to our virtual transport,
        # not hardware or arbitrary host functions, may run inline.
        instance=getattr(func,"__self__",None)
        if browser_board.board is not None and type(instance).__name__=="DgtHw" and getattr(instance,"dgtboard",None) is browser_board.board and getattr(func,"__name__","") in {"light_squares_on_revelation","light_square_on_revelation","clear_light_on_revelation","display_text_on_clock","display_move_on_clock","display_time_on_clock","_resume_clock","set_clock"}:
            await asyncio.sleep(0)
            return func(*a,**kw)
        # Emailer is disabled by the test config; never send in this proof.
        if getattr(func,"__name__","")=="send" and type(getattr(func,"__self__",None)).__name__=="Emailer":
            if getattr(func.__self__,"email",False): raise NotImplementedError("Email requires a native connector")
            return None
        raise NotImplementedError("Browser thread adapter has not been implemented for "+str(func))
    asyncio.to_thread=browser_to_thread
    loop=asyncio.get_running_loop()
    old_executor=loop.run_in_executor
    def browser_executor(executor,func,*args):
        bound=getattr(func,"__self__",None)
        name=getattr(func,"__name__","")
        if isinstance(bound,server.BookHandler) and name in {"_get_obooksrv_moves_sync","_get_polyglot_moves"}:
            async def local_book_lookup():
                path="obooksrv/opening.data" if name=="_get_obooksrv_moves_sync" else args[0]
                if not await browser_host.ensure_book(path,False):return []
                return func(*args)
            return asyncio.create_task(local_book_lookup())
        return old_executor(executor,func,*args)
    loop.run_in_executor=browser_executor
    # Keep the original web display, handlers, and event payloads, replace only
    # the network listener with a direct JS event sink.
    # The virtual request is local, but its output device is a browser.
    # Preserve the original server flag and event queue, never claim that
    # a native system speaker exists in the WASM runtime.
    server.ChessBoardHandler._get_web_audio_backend_setting=lambda handler: bool(handler.shared.get("web_audio_backend_remote", False))
    old_make=server.WebServer.make_app
    class BrowserWebSink:
        def __init__(self,shared):
            self.shared=shared
            self.request=types.SimpleNamespace(remote_ip="browser")
        def write_message(self,message):
            if isinstance(message,str):message=json.loads(message)
            web_events.append(message.get("event"))
            browser_host.web_event(json.dumps(message,default=str))
    def make_app(self,theme,pieces,board,shared,theme_resolver=None):
        app=old_make(self,theme,pieces,board,shared,theme_resolver)
        server.EventHandler.clients.add(BrowserWebSink(shared))
        browser_http.configure(app,shared)
        return app
    server.WebServer.make_app=make_app
    def in_process_listener(_app,requested_port):
        print("PWA transport: original web handlers constructed; no TCP listener.")
        return requested_port
    picochess._listen_web_app=in_process_listener

def engine_role(role):
    import re
    value=json.loads(Path('/upstream/engine-roles.json').read_text()).get(role)
    if not isinstance(value,dict) or not isinstance(value.get('id'),str) or not isinstance(value.get('file'),str) or not re.fullmatch(r'([a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+',value['file']) or '..' in value['file']:
        raise ValueError('Required engine role unavailable: '+role)
    return value

def create_local_catalog():
    engine_dir=local_engine_directory()
    engine_dir.mkdir(parents=True,exist_ok=True)
    catalog=json.loads(Path("engine-catalog.json").read_text())
    for category, filename in (("modern","engines.ini"),("retro","retro.ini"),("special","favorites.ini")):
        entries=[]
        for entry in catalog:
            if entry["category"]!=category:continue
            if entry.get("manufacturer"):entries.append("; Manufacturer: "+entry["manufacturer"])
            entries.append("["+entry["file"]+"]")
            entries.extend(k+" = "+entry[k] for k in ("name","large","medium","small","elo"))
            entries.append("web = "+entry.get("web",entry["name"]))
            for k in ("levels","ponder/brain","comments"):
                if entry.get(k):entries.append(k+" = "+str(entry[k]))
            path=engine_dir/entry["file"]
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()
            # Original MainLoop selects _art according to rdisplay. The
            # browser transport maps the marker directly to a MAME option.
            if entry["kind"]=="retro":Path(str(path)+"_art").touch()
            if "profileText" in entry:
                profile_text=entry["profileText"]
                if entry["kind"]=="python":
                    import configparser,io
                    parser=configparser.ConfigParser();parser.optionxform=str
                    parser.read_string(profile_text)
                    parser["DEFAULT"]["Analysis"]="false"
                    output=io.StringIO();parser.write(output);profile_text=output.getvalue()
            else:
                profile_text="".join("["+name+"]\n"+"".join(key+" = "+value+"\n" for key,value in options.items()) for name,options in entry["profiles"].items())
            Path(str(path)+".uci").write_text(profile_text)
        (engine_dir/filename).write_text("\n".join(entries)+"\n")
    tutor_path=engine_dir/engine_role("tutor")["file"]
    tutor_path.parent.mkdir(parents=True,exist_ok=True)
    tutor_path.touch(exist_ok=True)
    Path("games").mkdir(exist_ok=True)
    Path("books").mkdir(exist_ok=True)
    Path("talker/voices").mkdir(parents=True,exist_ok=True)
    # Full verified upstream voice catalogue has already been installed by the browser worker.
    return engine_dir

def replay_media_entries():
    import re
    entries=json.loads(Path('/upstream/engine-catalog.json').read_text())
    for e in entries:
        decl=e.get('pgnReplay'); file=e.get('file')
        if not isinstance(decl,dict) or decl.get('protocol')!='pgn-replay-v1' or not isinstance(file,str) or not re.fullmatch(r'([a-zA-Z0-9_-]+/)+[a-zA-Z0-9_-]+',file):continue
        names=decl.get('archiveFiles')
        if not isinstance(names,list) or not all(isinstance(n,str) and re.fullmatch(r'[a-zA-Z0-9_.-]+\.pgn',n) and '..' not in n for n in names):continue
        yield e,Path('/opt/picochess/engines')/Path(file).parent/'pgn_games',names

def replay_media_engine(path):
    return any(str(path).endswith('/'+e['file']) for e,_,_ in replay_media_entries())

async def start_original(engine_choice=None,virtual_board=False):
    install_browser_bootstrap()
    if virtual_board:browser_board.install("chesslink" if virtual_board=="chesslink" else ("evo-wifi" if virtual_board=="evo-wifi" else "chessnut"))
    engines=create_local_catalog()
    catalog=json.loads(Path("engine-catalog.json").read_text())
    entry=next(e for e in catalog if e["id"]==(engine_choice or engine_role("default-opponent")["id"]))
    if entry.get('pgnReplay',{}).get('protocol')=='pgn-replay-v1' and not await browser_host.ensure_pgn_games():raise RuntimeError('Private PGN library unavailable; prepare the media pack while connected')
    main_engine=engines/entry["file"]
    selected_level=entry["level"]
    saved=browser_ini.read_preferences()
    if saved.get("engine",{}).get("value")==str(main_engine):
        level=saved.get("engine-level",{}).get("value")
        if saved.get("engine-level",{}).get("enabled") and level in browser_ini.levels(entry):selected_level=level
    sys.argv=["picochess.py","--board-type",("chesslink" if virtual_board=="chesslink" else "chessnut") if virtual_board else "noeboard","--web-server","80",
              "--location","Browser","--engine",str(main_engine),
              "--engine-level",selected_level,"--tutor-engine",str(engines/engine_role("tutor")["file"]),"--beep-config","none"]
    task=asyncio.create_task(picochess.main())
    init_wait=asyncio.create_task(initialized.wait())
    # Emulated historical mechanical self-tests legitimately exceed the normal 60 s browser startup.
    # Wait for the genuine original core initialization; do not bypass ready/reset.
    retro_startup_budget=240 if entry.get("kind")=="retro" else 60
    done,_=await asyncio.wait({task,init_wait},return_when=asyncio.FIRST_COMPLETED,timeout=retro_startup_budget)
    if task in done:
        await task
        raise RuntimeError("Original main returned before initializing")
    if init_wait not in done:raise TimeoutError("Original startup did not complete")
    print("ORIGINAL MAIN INITIALIZED",main_instance.state.game.fen(),main_instance.engine.get_name(),
          "Tutor engines",bool(main_instance.state.picotutor.best_engine),bool(main_instance.state.picotutor.obvious_engine))
    return task

def export_live_preferences():
    """Export the original INI plus the validated, active local opponent and level."""
    prefs=browser_ini.read_preferences()
    if main_instance is not None:
        s=main_instance.state
        path=str(s.engine_file)
        entry=next((e for e in browser_ini.catalog() if path==e["file"] or path.endswith("/"+e["file"])),None)
        if entry:
            level=str(s.engine_level)
            if level in browser_ini.levels(entry):
                prefs["engine"]={"value":str(local_engine_directory()/entry["file"]),"enabled":True}
                prefs["engine-level"]={"value":level,"enabled":True}
    return json.dumps(prefs)

def artwork_display_position(s):
    """Display-only projection of an announced, unacknowledged legal engine move.

    PicoChess game and PGN remain authoritative until the physical board confirms.
    Only normal chess is projected; variant-specific positions use the canonical view.
    """
    canonical_fen = s.game.fen()
    canonical_moves = [m.uci() for m in s.game.move_stack]
    pending = s.done_move
    expected = s.done_computer_fen
    if not pending or not isinstance(expected, str) or not expected:
        return canonical_fen, canonical_moves, False
    if getattr(s, "variant", "chess") != "chess" or s.game.chess960:
        return canonical_fen, canonical_moves, False
    try:
        b = s.game.copy(stack=False)
        if pending not in b.legal_moves:
            return canonical_fen, canonical_moves, False
        b.push(pending)
        if b.board_fen() != expected:
            return canonical_fen, canonical_moves, False
        return b.fen(), canonical_moves + [pending.uci()], True
    except (ValueError, TypeError, AssertionError):
        return canonical_fen, canonical_moves, False

def historical_artwork_detail(s, display_moves):
    b=s.game.root();history=[]
    files=['QR','QN','QB','Q','K','KB','KN','KR']
    def square_desc(x,side): return files[chess.square_file(x)]+str(chess.square_rank(x)+1 if side else 8-chess.square_rank(x))
    def descriptive(board,m):
        p=chess.piece_symbol(board.piece_type_at(m.from_square)).upper();side=board.turn
        if board.is_castling(m): return 'O-O' if board.is_kingside_castling(m) else 'O-O-O'
        others=[x for x in board.legal_moves if x.to_square==m.to_square and x.from_square!=m.from_square and board.piece_type_at(x.from_square)==board.piece_type_at(m.from_square)]
        orig='('+square_desc(m.from_square,side)+')' if others else '';dest=square_desc(m.to_square,side)
        victim='P' if board.is_en_passant(m) else (chess.piece_symbol(board.piece_type_at(m.to_square)).upper() if board.piece_type_at(m.to_square) else '')
        r=p+orig+(' X '+victim+'('+dest+')' if victim else '-'+dest)
        if m.promotion:r+='='+chess.piece_symbol(m.promotion).upper()
        return r+(' CH' if board.gives_check(m) else '')
    for u in display_moves:
        m=b.parse_uci(u);ks=list(b.pieces(chess.ROOK,chess.WHITE));krk=len(b.piece_map())==3 and len(ks)==1 and b.king(chess.WHITE) is not None and b.king(chess.BLACK) is not None
        cand=[{'uci':x.uci(),'san':b.san(x)} for x in b.legal_moves] if krk else []
        h={'before':b.fen(),'uci':u,'san':b.san(m),'number':b.fullmove_number,'side':'W' if b.turn else 'B','descriptive':descriptive(b,m),'candidates':cand};b.push(m)
        h.update(fen=b.fen(),check=b.is_check(),mate=b.is_checkmate());history.append(h)
    out=b.outcome(claim_draw=False)
    return {'history':history,'result':out.result() if out else '', 'outcome':{'result':out.result(),'winner':('white' if out.winner else 'black') if out.winner is not None else None,'reason':out.termination.name.lower().replace('_',' ')} if out else None,'valid':b.is_valid(),'candidates':[{'uci':m.uci(),'san':b.san(m)} for m in b.legal_moves]}

async def snapshot(detail=False):
    s=main_instance.state
    display_fen,display_moves,display_pending=artwork_display_position(s)
    legal_fens_are_current=False
    if not s.done_computer_fen and not s.is_not_user_turn() and s.game.legal_moves.count():
        from board_position import board_fen_after_move
        move=next(iter(s.game.legal_moves))
        legal_fens_are_current=board_fen_after_move(s.game,move) in s.legal_fens
    clock=None
    tc=s.time_control
    if tc is not None and not (tc.depth > 0 or tc.node > 0):
        # Project only actual durations, not the internal 671-second placeholder
        # used by Depth/Nodes. Fixed-time mode and genuine clocks are unchanged.
        remaining=dict(tc.internal_time)
        if tc.internal_running() and tc.start_time is not None:
            remaining[tc.active_color]=max(0,remaining[tc.active_color]-max(0,time.time()-tc.start_time))
        clock={"whiteSeconds":max(0,remaining[chess.WHITE]),"blackSeconds":max(0,remaining[chess.BLACK]),"running":tc.internal_running()}
    return json.dumps({"language":str(getattr(s.dgttranslate,"language","en")),"clock":clock,"fen":s.game.fen(),"moves":[x.uci() for x in s.game.move_stack],
                       "display_fen":display_fen,"display_moves":display_moves,"display_pending":display_pending,
                       "artwork_detail":historical_artwork_detail(s,display_moves) if detail else None, "root_fen":s.game.root().fen(), "legal_moves":[x.uci() for x in s.game.legal_moves],
                       "engine":main_instance.engine.get_name(),"events":web_events[-20:],
                       "accepts_move":legal_fens_are_current and not getattr(main_instance,"browser_retro_restarting",False) and not getattr(main_instance,"browser_engine_switching",False),
                       "tutor_engines":bool(s.picotutor and s.picotutor.best_engine and s.picotutor.obvious_engine),
                       "game_generation":s.game_generation,
                       "pending_move":s.done_move.uci() if s.done_move else None,
                       "pending_fen":s.done_computer_fen,
                       "virtual_board":browser_board.snapshot(),
                       "watcher_enabled":bool(s.dgtmenu.get_picowatcher()),
                       "tutor_depth":await s.picotutor.get_latest_seen_depth(),
                       "watcher_evaluations":list(s.picotutor.get_eval_moves().values()),
                       "watcher_mistakes":s.picotutor.get_eval_mistakes()},default=str)
async def import_pgn(text):
    import io,chess.pgn
    if not isinstance(text,str) or len(text.encode("utf-8"))>2*1024*1024:
        raise ValueError("PGN exceeds the 2 MB preview limit")
    game=chess.pgn.read_game(io.StringIO(text.lstrip("\ufeff")))
    if game is None or game.errors:raise ValueError("Invalid PGN")
    directory=Path("games/uploads");directory.mkdir(parents=True,exist_ok=True)
    (directory/"browser-import.pgn").write_text(text,encoding="utf-8")
    done=asyncio.get_running_loop().create_future()
    def complete(game_id):
        if not done.done():done.set_result(game_id)
    await Observable.fire(Event.READ_GAME(pgn_filename="uploads/browser-import.pgn",show_headers=False,on_complete=complete))
    game_id=await asyncio.wait_for(done,30)
    if not game_id:raise ValueError("PicoChess could not load this PGN")
    await browser_host.persist_archive()
    return json.dumps({"gameid":game_id})
# Private MAME artwork only: current authoritative state, no independent chess logic.
# The worker revalidates the exact position and mode immediately before dispatch.
_retro_consumed_revision = None

def retro_board_state():
    import hashlib
    from dgt.util import EBoard, Mode
    s=main_instance.state
    fen=s.game.fen(); display_fen,_,_=artwork_display_position(s)
    engine=main_instance.engine.get_name()
    identity=[s.game_generation,fen,engine,str(s.engine_file),getattr(s,"user_move_revision",None)]
    revision=hashlib.sha256(json.dumps(identity,default=str).encode()).hexdigest()[:24]
    allowed=bool(main_instance.board_type==EBoard.NOEBOARD and not browser_board.snapshot()['configured'] and s.interaction_mode==Mode.NORMAL and s.variant=='chess' and getattr(main_instance,'browser_artwork_visible',False) and main_instance.engine.is_mame_engine() and not getattr(main_instance,'browser_retro_restarting',False) and not getattr(main_instance,'browser_engine_switching',False) and not s.done_computer_fen and not s.done_move and not s.is_not_user_turn() and not s.game.is_game_over())
    if allowed:
        from board_position import board_fen_after_move
        move=next(iter(s.game.legal_moves),None)
        allowed=move is not None and board_fen_after_move(s.game,move) in s.legal_fens
    legal=[m.uci() for m in s.game.legal_moves] if allowed else []
    setup=allowed and main_instance.engine.get_mame_capabilities().position
    return {'revision':revision,'fen':fen,'display_fen':display_fen,'engine':engine,'legal':legal,'enabled':allowed,'setup':bool(setup)}

async def retro_artwork_snapshot():
    return json.dumps(retro_board_state())

async def retro_artwork_intent(revision,kind,payload):
    from urllib.parse import urlencode
    global _retro_consumed_revision
    current=retro_board_state()
    if revision!=current['revision']:raise ValueError('Stale artwork revision')
    if revision==_retro_consumed_revision:raise ValueError('Artwork revision already consumed')
    if kind=='move':
        if not current['enabled'] or payload not in current['legal']:raise ValueError('Artwork move locked or illegal')
        _retro_consumed_revision = revision
        try: await submit_move(payload)
        except Exception:
            if _retro_consumed_revision == revision: _retro_consumed_revision = None
            raise
    elif kind=='setup':
        if not current['setup']:raise ValueError('Artwork setup locked')
        board=chess.Board(payload)
        if not board.is_valid() or board.chess960:raise ValueError('Invalid artwork position')
        _retro_consumed_revision = revision
        try: result=json.loads(await browser_http.request('POST','/channel',urlencode({'action':'set_position','fen':board.fen(),'uci960':'false'})))
        except Exception:
            if _retro_consumed_revision == revision: _retro_consumed_revision = None
            raise
        if result['status']!=200:
            if _retro_consumed_revision == revision: _retro_consumed_revision = None
            raise ValueError('PicoChess rejected artwork setup')
    else:raise ValueError('Unsupported artwork action')


async def submit_move(uci):
    await Observable.fire(Event.KEYBOARD_MOVE(move=chess.Move.from_uci(uci)))
async def new_game():
    await Observable.fire(Event.NEW_GAME(pos960=518))
async def take_back():
    await Observable.fire(Event.TAKE_BACK(take_back="TAKEBACK"))
async def artwork_visible(visible):
    main_instance.browser_artwork_visible=bool(visible)
async def next_artwork():
    await Observable.fire(Event.NEXT_RETRO_VIEW())
browser_main_task=None
async def boot_for_browser(engine_choice=None,virtual_board=False):
    global browser_main_task
    browser_main_task=await start_original(engine_choice,virtual_board)
    return await snapshot()

async def full_move_proof():
    async def wait_for_plies(n,limit=20):
        deadline=asyncio.get_running_loop().time()+limit
        while len(main_instance.state.game.move_stack)<n:
            if task.done(): await task
            if asyncio.get_running_loop().time()>=deadline:
                raise TimeoutError("Original game did not reach "+str(n)+" plies: "+await snapshot())
            await asyncio.sleep(.1)
    task=await start_original()
    try:
        # Send ordinary keyboard event used by the real web server.
        await new_game()
        await asyncio.sleep(1.0)
        await submit_move("e2e4")
        await wait_for_plies(2)
        print("ORIGINAL GAME PLAY PASS",await snapshot())
        # Wait for the original BEST_MOVE handler to finish its own commit,
        # clock and legal-FEN bookkeeping (stack push alone is not enough).
        from board_position import board_fen_after_move
        target=board_fen_after_move(main_instance.state.game,chess.Move.from_uci("d2d4"))
        deadline=asyncio.get_running_loop().time()+10
        while main_instance.state.done_computer_fen is not None or target not in main_instance.state.legal_fens:
            if asyncio.get_running_loop().time()>deadline: raise TimeoutError("Original legal FEN not ready")
            await asyncio.sleep(.1)
        await submit_move("d2d4")
        await wait_for_plies(4)
        print("ORIGINAL GAME CONTINUATION PASS",await snapshot())
        # Leave cleanup to test host only, not to OS commands.
    finally:
        # Cancel all owned consumers and virtual timers without invoking OS shutdown.
        for t in list(main_instance.non_main_tasks) + list(main_instance.event_tasks):
            t.cancel()
        main_instance.background_analyse_timer.stop()
        task.cancel()
        await asyncio.sleep(0)
