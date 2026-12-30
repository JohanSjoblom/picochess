"""One-use screen move lease over PicoChess's original REMOTE_MOVE event.

No second board/game clock, direct engine command, or speculative move.
The event is checked again at Android queue dispatch before the original
mainloop handles it, including mode changes while the request was in flight.
"""
import re
import secrets
import chess

MOVE = re.compile(r"[a-h][1-8][a-h][1-8][qrbn]?\Z")
MARK = "_android_heritage_move_authority"
LOCAL_MODES = {"NORMAL", "BRAIN", "TRAINING"}

def heritage_enabled(daemon):
    return bool(getattr(getattr(daemon,"engine",None),"_android_heritage_view",False))

def coordinate(d):
    """Fail closed on missing/conflicting physical-board configuration."""
    try:
        from dgt.util import EBoard
        from pgn import ModeInfo
        return d.board_type == EBoard.NOEBOARD and ModeInfo.get_eboard_type() == EBoard.NOEBOARD
    except Exception:
        return False

def authority(daemon, provider):
    """Read only authoritative PicoChess state, no independent chess game."""
    if not provider or not heritage_enabled(daemon):
        return None
    state=daemon.state
    game=state.game
    mode=getattr(getattr(state,"interaction_mode",None),"name","")
    player=getattr(getattr(state,"play_mode",None),"name","")
    no_board=coordinate(daemon)
    pending=getattr(state,"done_computer_fen",None)
    try:
        from pgn import ModeInfo
        ending=ModeInfo.get_game_ending()
        lifecycle=getattr(state,"_android_lifecycle",None)
        permitted=bool(
            no_board and mode in LOCAL_MODES and player in {"USER_WHITE","USER_BLACK"}
            and getattr(state,"variant",None)=="chess" and not game.chess960
            and not getattr(lifecycle,"gated",False)
            and not daemon.online_mode() and not daemon.pgn_mode() and not daemon.emulation_mode()
            and state.time_control is not None
            and not state.game_declared and ending in (None,"*")
            and not getattr(state,"position_checkpoint_restore_pending",False)
            and not any(getattr(state,name,False) for name in (
                 "done_computer_fen","position_mode","set_position_ack_target_fen","takeback_active","error_fen"))
            and not state.dgtmenu.inside_main_menu()
            and state.is_user_turn() and not daemon.engine.is_thinking()
            and not game.is_game_over()
            and state.get_move_check_board().fen()==game.fen())
    except Exception:
        permitted=False
    fen=game.fen()
    generation=getattr(state,"game_generation",None)
    user_revision=getattr(state,"user_move_revision",None)
    permitted=bool(permitted and type(generation) is int and type(user_revision) is int)
    key=(provider,id(daemon.engine),generation,user_revision,fen,mode,player,no_board,permitted)
    return (key,game,permitted,no_board,pending,player)

def display_game(state):
    """Project only a confirmed legal engine announcement; never commit it.

    Physical-board acknowledgment commits the same already displayed move. This
    preserves animation identity, and deliberately leaves move authority locked.
    """
    game = state.game
    expected = getattr(state, "done_computer_fen", None)
    move = getattr(state, "done_move", None)
    if not expected or not move or getattr(state, "variant", "chess") != "chess" or game.chess960:
        return game
    try:
        if move not in game.legal_moves:
            return game
        shown = game.copy(stack=True)
        shown.push(move)
        return shown if shown.board_fen() == expected else game
    except (ValueError, AssertionError, TypeError):
        return game


def validated_move(daemon,provider,key,move,fen_after=None):
    """Verify same authority even if a different event was already queued."""
    data=authority(daemon,provider)
    if data is None or data[0]!=key or not data[2]:
        return None
    board=data[1]
    if not isinstance(move,str) or not MOVE.fullmatch(move):
        return None
    try:
        parsed=chess.Move.from_uci(move)
        if parsed not in board.legal_moves:return None
        after=board.copy(stack=False);after.push(parsed)
        actual=after.fen()
        if fen_after is not None and actual!=fen_after:return None
        return parsed,actual
    except (ValueError,AssertionError):
        return None

class HeritageMoveGate:
    def __init__(self):
        self.key=None;self.session="";self.used=False
    def _refresh(self,data):
        if data is None:
            self.key=None;self.session="";self.used=False;return
        if data[0]!=self.key:
            self.key=data[0];self.session=secrets.token_urlsafe(24);self.used=False
    def snapshot(self,daemon,provider,clocks=None):
        data=authority(daemon,provider)
        self._refresh(data)
        if data is None:return None
        key,game,permitted,no_board,pending,player=data
        enabled=bool(permitted and not self.used)
        status=("Your turn" if enabled else "Move sent; waiting for PicoChess" if permitted and self.used
                else "Play on the electronic board" if not no_board else "Waiting for PicoChess")
        def format_time(n):
            return f"{n//60:02d}:{n%60:02d}"
        language=str(getattr(getattr(daemon.state,"dgttranslate",None),"language","en"))
        clock=""
        if clocks and all(type(clocks.get(c)) is int for c in ("whiteSeconds","blackSeconds")):
            white,black=("Weiß ","Schwarz ") if language=="de" else ("White ","Black ")
            clock=white+format_time(clocks["whiteSeconds"])+" / "+black+format_time(clocks["blackSeconds"])
        # Display-only enrichment for any signed heritage provider that has its own moving artwork.
        try:
            opts=daemon.engine.get_pgn_options()
            def option_enabled(name):
                return next((str(value).strip().casefold()!="false" for key,value in opts.items() if str(key).casefold()==name.casefold()),True)
            graphics=bool(getattr(daemon.engine,"_android_show_artwork",False))
            overlay=option_enabled("Overlay")
        except Exception:
            graphics=overlay=False
        shown=display_game(daemon.state)
        return dict(fen=shown.fen(),initialFen=shown.root().fen(),moves=[m.uci() for m in shown.move_stack],
                    graphics=graphics,overlay=overlay,gameOver=game.is_game_over(),
                    whiteSeconds=(clocks or {}).get("whiteSeconds"),blackSeconds=(clocks or {}).get("blackSeconds"),
                    lastMove=shown.peek().uci() if shown.move_stack else "",
                    orientation="black" if player=="USER_BLACK" else "white",
                    status=status,clockText=clock,language=language,inputMode="no-eboard" if no_board else "eboard",
                    yourMove=enabled,pendingMove="pending" if pending else None,
                    generation=key[2],session=self.session,
                    legalMoves=[m.uci() for m in game.legal_moves] if enabled else [])
    def prepare(self,daemon,provider,request):
        if not isinstance(request,dict) or set(request)!={"session","generation","fen","move"}:
            return None
        data=authority(daemon,provider)
        self._refresh(data)
        if (data is None or not data[2] or self.used or
                request["session"]!=self.session or type(request["generation"]) is not int
                or request["generation"]!=data[0][2] or request["fen"]!=data[0][4]):
            return None
        checked=validated_move(daemon,provider,data[0],request["move"])
        if checked is None:return None
        from dgt.api import Event
        move,post=checked
        event=Event.REMOTE_MOVE(move=move,fen=post)
        # Observable copies events; the tag contains primitives only.
        setattr(event,MARK,data[0])
        self.used=True
        return event

def install_dispatch_guard(main_loop,provider_for,imports):
    original=main_loop.process_main_events
    async def guarded(daemon,event):
        key=getattr(event,MARK,None)
        if key is not None:
            try:
                current=provider_for(daemon,imports)
                if validated_move(daemon,current,key,event.move.uci(),event.fen) is None:
                    return
            except Exception:
                return
        return await original(daemon,event)
    main_loop.process_main_events=guarded
