"""Signed-provider educational artwork bridge; native UCI remains authoritative.
Only exact historical provider IDs use this transport. No generic UCI delay.
"""
import asyncio, json, time, re
from collections import OrderedDict
import chess
CONSOLE_IDS=frozenset(('machack_dec_enhanced','machack_its','chess46'))
RULES={'R1': "R1: black king in the rook's zone - rook to the far edge", 'R2': 'R2: rook descends', 'R3': 'R3: king descends', 'R4': 'R4: waiting move of the rook', 'R5': 'R5: king steps towards the black king', 'R6': 'R6: rook descends with check'}
class HistoricCapture:
    def __init__(self,kind,loop,forward):
        self.kind=kind;self.loop=loop;self.forward=forward;self.opted=False;self.visible_at=0;self.buffer=b'';self.discard_line=False;self.position=None;self.go=None;self.go_time=0;self.pending=None;self.pending_trace=None;self.trace=None;self.seq=0;self.traces=OrderedDict();self.info={};self.searching=False;self.mode='historic';self.reason=None;self.pv=None;self.announcements=[];self.cancelled=False;self.console=None;self.consoleReply=None;self.consoleSerial=0
    def visible(self,on):
        if on and self.opted:self.visible_at=time.monotonic()
        else:self.visible_at=0;self.release()
    def available(self):return self.opted and time.monotonic()-self.visible_at<1.6
    def discard(self):
        if self.pending:
            self.pending[2].cancel();self.pending=None
    def release(self,key=None):
        if not self.pending or key is not None and key!=self.pending[0]:return False
        _,data,timer,deadline=self.pending;self.pending=None;timer.cancel();self.forward(data);return True
    def watchdog(self):
        if not self.pending:return
        if not self.available() or time.monotonic()>=self.pending[3]:self.release()
        else:self.pending=(self.pending[0],self.pending[1],self.loop.call_later(.25,self.watchdog),self.pending[3])
    def input(self,data):
        for raw in data.splitlines():
            s=raw.decode('utf-8','replace').strip()
            if s.startswith('setoption name Preset value '):self.mode='historic' if s.endswith('Historic') else 'modern'
            if s.startswith('setoption name PaperTrace value '):self.opted=s.lower().endswith('true')
            if s=='quit':self.discard();self.cancelled=True;self.searching=False;self.visible_at=0
            elif s=='stop':self.cancelled=True;self.release();self.searching=False
            elif s=='ucinewgame':self.console=None;self.consoleReply=None;self.consoleSerial+=1;self.discard();self.trace=None;self.seq+=1;self.traces.clear();self.searching=False;self.cancelled=True
            elif s.startswith('position '):
                self.discard();self.cancelled=True;self.searching=False
                try:
                    p=s.split(); k=2 if p[1]=='startpos' else 8; b=chess.Board() if p[1]=='startpos' else chess.Board(' '.join(p[2:8]));
                    if len(p)>k:
                        if p[k]!='moves':raise ValueError()
                        for m in p[k+1:]:b.push_uci(m)
                    self.position=b.fen()
                except Exception:self.position=None
            elif s=='go' or s.startswith('go '):
                self.discard();self.go=s;self.go_time=time.monotonic();self.pending_trace=None;self.reason=None;self.pv=None;self.announcements=[];self.cancelled=False;self.searching=True;self.info={}
    def hold_seconds(self):
        if not self.available() or not self.go or self.cancelled or not self.position:return 0
        p=self.go.split();
        if 'ponder' in p or 'infinite' in p:return 0
        n=lambda k:float(p[p.index(k)+1])/1000 if k in p and p.index(k)+1<len(p) and p[p.index(k)+1].isdigit() else None
        budget=n('wtime' if self.position.split()[1]=='w' else 'btime');fixed=n('movetime')
        lim=min([35]+[x-(time.monotonic()-self.go_time)-1.5 for x in (budget,fixed) if x is not None]);return max(0,lim)
    def handle(self,raw):
        s=raw.decode('utf-8','replace').strip()
        if self.kind in CONSOLE_IDS:
            # Optional, bounded signed console output; never forward private telemetry into ordinary UCI analysis.
            if s.startswith('info string pico-console-'):
                try:
                    from android_console_control import capture_line
                    capture_line(self,s)
                except Exception:
                    pass
                return
        if s.startswith('info string pico-turo-trace ') and self.kind=='turochamp':
            try:
                if len(s)>=17000:raise ValueError('Trace too long')
                t=json.loads(s[len("info string pico-turo-trace "):])
                if (not isinstance(t,dict) or t.get('schema')!='pico.turo.trace'
                    or t.get('fen')!=self.position or t.get('board_restored') is not True
                    or not isinstance(t.get('result'),dict)
                    or not isinstance(t['result'].get('bestmove'),str)
                    or not re.fullmatch(r'[a-h][1-8][a-h][1-8][qrbn]?',t['result']['bestmove'])):
                    raise ValueError('Invalid trace')
                self.pending_trace=t
            except Exception:self.pending_trace=None
        elif self.kind=='ajedrecista' and s.startswith('info string '):
            r=s[len('info string '):];rule=next((k for k,v in RULES.items() if v==r),None)
            if rule or r.startswith(('fallback: ','FastMate: ','searchmoves restriction: ')):self.reason=(r,rule)
            if r in ('Jaque al rey','Mate') and r not in self.announcements:self.announcements.append(r)
        elif s.startswith('info '):
            v=re.search(r'\bpv ([a-h][1-8][a-h][1-8][qrbn]?)',s)
            if v:self.pv=v[1]
            for k in ('nodes','time'):
                m=re.search(r'\b'+k+r' (\d+)',s)
                if m and len(m[1])<=20:self.info[k]=int(m[1])
        if s.startswith('bestmove '):
            self.searching=False;move=s.split()[1];t=self.pending_trace;self.pending_trace=None
            if self.kind=='ajedrecista' and self.position and self.reason and self.pv==move and not self.cancelled and move!='0000':
                self.seq+=1;self.traces[(self.position,move)]={'rule':self.reason[1],'reason':self.reason[0],'trace_id':self.seq,'trace_source':'uci_info_string'}
                while len(self.traces)>512:self.traces.popitem(last=False)
            if self.kind=='turochamp' and t and t['result']['bestmove']==move and not self.cancelled and move!='0000':
                self.trace=t;self.seq+=1;limit=self.hold_seconds()
                if limit>=.5:
                    self.pending=(self.seq,raw,self.loop.call_later(.25,self.watchdog),time.monotonic()+limit);return
        self.forward(raw)
    def output(self,payload):
        # preserve complete UCI framing, even fragmented JNI lines. Nontrace
        # overlong lines are passed through as chunks rather than truncated.
        for part in payload.splitlines(keepends=True):
            end=part.endswith(b'\n')
            if self.discard_line:self.forward(part)
            elif len(self.buffer)+len(part)>32768:
                self.forward(self.buffer+part);self.buffer=b'';self.discard_line=True
            else:
                self.buffer+=part
                if end:
                    raw=self.buffer;self.buffer=b''
                    self.handle(raw)
            if end:self.discard_line=False
    def eof(self):
        self.discard()
        if self.buffer:self.forward(self.buffer);self.buffer=b''
    def snapshot(self):
        return {'trace':self.trace,'traceSeq':self.seq,'pending':bool(self.pending),'traces':[{'fen':k[0],'move':k[1],**v} for k,v in self.traces.items()],'searching':self.searching,'seconds':round(time.monotonic()-self.go_time,2) if self.searching else 0,'info':self.info,'mode':self.mode,'console':self.console,'consoleReply':self.consoleReply,'consoleSerial':self.consoleSerial}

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
