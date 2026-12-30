"""Optional exact-provider Turk presentation gate. No global UCI policy.
A held bytestring is the actual legal bestmove. The viewer receives only a private
read-only proposal; it cannot choose, alter or commit a move. All state is local.
"""
import time, secrets
import chess
from android_historic_art import HistoricCapture
TURK_ID='oex:de.molli.picochess.chessturk:libpico_python_chess_turk.so'


def physical_context(daemon, provider):
    """Strictly derive this from the live core, not the WebView's claims."""
    try:
        from dgt.util import EBoard
        from pgn import ModeInfo
        s=daemon.state; game=s.game; board_type=daemon.board_type
        if (provider!=TURK_ID or not isinstance(board_type,EBoard) or board_type==EBoard.NOEBOARD
                or ModeInfo.get_eboard_type()!=board_type or s.interaction_mode.name!='NORMAL'
                or s.play_mode.name not in {'USER_WHITE','USER_BLACK'} or s.variant!='chess' or game.chess960
                or not getattr(daemon.engine,'_android_show_artwork',False)
                or not getattr(daemon.engine,'_android_heritage_view',False)
                or daemon.online_mode() or daemon.pgn_mode() or daemon.emulation_mode()
                or s.game_declared or ModeInfo.get_game_ending() not in (None,'*') or game.is_game_over()
                or getattr(getattr(s,'_android_lifecycle',None),'gated',False)
                or s.dgtmenu.inside_main_menu() or getattr(s,'position_mode',False)
                or getattr(s,'takeback_active',False) or getattr(s,'position_checkpoint_restore_pending',False)
                or getattr(s,'set_position_ack_target_fen',False) or getattr(s,'error_fen',False)):
            return None
        generation=s.game_generation
        if type(generation) is not int:return None
        return {'fen':game.fen(),'generation':generation,'engine_turn':s.is_not_user_turn(),
                'pending':bool(s.done_computer_fen)}
    except Exception:
        return None

class TurkCapture(HistoricCapture):
    """Reuse proven byte-framing only, not the education-policy budget."""
    def __init__(self,loop,forward):
        super().__init__('turk',loop,forward)
        self.graphics=False; self.overlay=False; self.preference=False; self.render_visible=False
        self.seq=secrets.randbelow(1<<29)+1; self.probe=None; self.proposal=None; self.root_board=None; self.search_generation=None;self.reason=''
    def context(self):
        try:return self.probe() if self.probe else None
        except Exception:return None
    def capable(self):return self.graphics and self.overlay and self.context() is not None
    def available(self):return self.capable() and self.preference and self.render_visible and time.monotonic()-self.visible_at<1.6
    def visible(self,on):
        if on and self.capable():self.visible_at=time.monotonic()
        else:self.render_visible=False;self.visible_at=0;self.release()
    def set_visible(self,on):
        self.render_visible=bool(on and self.capable() and time.monotonic()-self.visible_at<1.6)
        if not self.render_visible:self.release()
        return self.render_visible or not on
    def set_order(self,on):
        if not self.capable() or not self.render_visible or time.monotonic()-self.visible_at>=1.6:return False
        self.preference=bool(on)
        if not self.preference:self.release()
        return True
    def release(self,key=None):
        if self.pending is None or key is not None and key!=self.pending[0]:return False
        if self.proposal:self.proposal['released']=True
        return super().release(key)
    def acknowledge(self,key):
        ctx=self.context();p=self.proposal
        if not self.available() or not p or not ctx or ctx['fen']!=p['before'] or ctx['generation']!=p['generation']:return False
        return self.release(key)
    def discard(self):
        super().discard();self.proposal=None
    def input(self,data):
        for raw in data.splitlines():
            s=raw.decode('utf-8','replace').strip();p=s.split()
            if not p:continue
            if s.lower().startswith('setoption name show artwork value '):self.graphics=s.lower().endswith('true')
            elif s.lower().startswith('setoption name overlay value '):self.overlay=s.lower().endswith('true')
            if not self.graphics or not self.overlay:self.release();self.render_visible=False
            if p[0]=='quit':self.discard();self.cancelled=True;self.searching=False;self.visible_at=0
            elif p[0]=='stop':self.cancelled=True;self.release();self.searching=False
            elif p[0]=='ucinewgame':self.discard();self.cancelled=True;self.searching=False;self.root_board=None;self.position=None
            elif p[0]=='position':
                self.discard();self.cancelled=True;self.searching=False
                self.root_board=None;self.position=None
                try:
                    k=2 if p[1]=='startpos' else 8
                    b=chess.Board() if p[1]=='startpos' else chess.Board(' '.join(p[2:8]))
                    if not b.is_valid():raise ValueError('bad root')
                    if len(p)>k:
                        if p[k]!='moves':raise ValueError('bad moves')
                        for m in p[k+1:]:b.push_uci(m)
                    self.root_board=b;self.position=b.fen()
                except Exception:pass
            elif p[0]=='go':
                self.discard();self.go=s;self.go_time=time.monotonic();self.cancelled=False;self.searching=True;self.reason=''
                ctx=self.context();self.search_generation=ctx['generation'] if ctx and ctx['fen']==self.position else None
    def budget(self,move):
        """Reserve real clock time. No delay in short, unknown, ponder/analysis searches."""
        if not self.available() or self.cancelled or not self.go or self.root_board is None:return 0
        p=self.go.split();side='wtime' if self.root_board.turn else 'btime'
        if any(x in p for x in ('ponder','infinite','mate','searchmoves')):return 0
        n=lambda k:float(p[p.index(k)+1])/1000 if k in p and p.index(k)+1<len(p) and p[p.index(k)+1].isdigit() else None
        clock=n(side); fixed=n('movetime'); elapsed=time.monotonic()-self.go_time
        duration=29 if self.root_board.is_capture(move) or self.root_board.is_castling(move) else 16
        if clock is None and fixed is None:return 0
        if clock is not None:
            remain=clock-elapsed
            if remain<max(90,duration+60) or duration>remain*.2:return 0
        if fixed is not None and fixed-elapsed<duration+2:return 0
        return duration
    def watchdog(self):
        p=self.proposal; ctx=self.context()
        if not self.pending:return
        if not ctx:
            self.release();return
        if not p or ctx['fen']!=p['before'] or ctx['generation']!=p['generation'] or not ctx['engine_turn'] or ctx['pending']:
            # End the already-issued UCI go (the core validates its original
            # search revision/FEN before accepting; a newer UCI position/go
            # command already invalidates the pending record in input()).
            self.release();self.proposal=None;return
        super().watchdog()
    def handle(self,raw):
        s=raw.decode('utf-8','replace').strip()
        if s.startswith('bestmove '):
            self.searching=False
            # An optional presentation gate must never raise into UCI pipe reader.
            try:
                ctx=self.context(); move=self.root_board.parse_uci(s.split()[1]); duration=self.budget(move)
                if (duration and move and move in self.root_board.legal_moves and ctx and ctx['engine_turn'] and not ctx['pending']
                        and ctx['fen']==self.position and ctx['generation']==self.search_generation):
                    after=self.root_board.copy(stack=False);after.push(move);self.seq+=1
                    self.proposal={'id':self.seq,'before':ctx['fen'],'after':after.fen(),'move':move.uci(),'generation':ctx['generation'],'released':False}
                    self.pending=(self.seq,raw,self.loop.call_later(.25,self.watchdog),time.monotonic()+duration);return
                if self.preference:self.reason='Immediate: time or presentation unavailable'
            except Exception:pass
        self.forward(raw)
    def snapshot(self):
        ctx=self.context();p=self.proposal
        if p and (not ctx or ctx['generation']!=p['generation'] or ctx['fen']!=p['before'] or ctx['pending']):p=None
        return {'capable':self.capable(),'preferred':self.preference,'renderVisible':self.render_visible,'proposal':p,'reason':self.reason}
