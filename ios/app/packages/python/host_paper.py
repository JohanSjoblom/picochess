"""Host of one engine family; loaded by the generic adapter."""
from historic_host import send
from uuid import uuid4
try:
    from js import BroadcastChannel, Object, performance, setInterval, clearInterval
    from pyodide.ffi import create_proxy, to_js
except ImportError:
    BroadcastChannel=None

class Presentation:
    """Wait with bestmove while the engine's own artwork shows the calculation.
    Without an answering artwork the move is sent at once; stop sends it at once."""
    AUTO_HOLD_MS=30000  # Full automatic seven-card replay (~16 s), plus startup/rendering margin.
    def __init__(self,channel):
        self.channel=channel;self.session=uuid4().hex;self.serial=0;self.held=None
        self.bus=BroadcastChannel.new("pico-engine-"+channel) if BroadcastChannel else None
        if self.bus is None:return
        self.listen=create_proxy(self.answer);self.tick=create_proxy(self.watch);self.bus.onmessage=self.listen
    def offer(self,line,trace):
        self.drop();self.serial+=1
        now=performance.now()
        self.held={"id":self.session+":"+str(self.serial),"line":line,"trace":trace,"seen":False,"heard":now,"deadline":now+self.AUTO_HOLD_MS,"manual":False}
        self.ask();self.held["timer"]=setInterval(self.tick,300)
    def ask(self):
        h=self.held
        self.bus.postMessage(to_js({"type":"proposal","id":h["id"],"move":h["line"].split()[1],"trace":h["trace"]},dict_converter=Object.fromEntries))
    def answer(self,event):
        h=self.held;data=event.data
        if not h or getattr(data,"id",None)!=h["id"]:return
        if data.type=="hold":
            now=performance.now()
            # Step mode is an explicit user-paced pause; only the real active
            # package renderer may report it. Returning to auto/final starts
            # a fresh bounded presentation, not an endlessly refreshed timer.
            manual=getattr(data,"manual",False) is True
            if h["manual"] and not manual:h["deadline"]=now+self.AUTO_HOLD_MS
            h["manual"]=manual;h["seen"]=True;h["heard"]=now
        elif data.type=="done":self.release()
    def watch(self,*args):
        h=self.held
        if not h:return
        now=performance.now()
        if now-h["heard"]>(3000 if h["seen"] else 1500) or (not h["manual"] and now>=h["deadline"]):self.release()
        else:self.ask()
    def drop(self):
        h,self.held=self.held,None
        if h and "timer" in h:clearInterval(h["timer"])
        return h
    def release(self):
        h=self.drop()
        if h:send(self.channel,h["line"])
def create(channel,module,hooks):
    paper_hook=hooks.get("paper")
    emit=lambda line:send(channel,line)
    module.SYNC_MODE=True
    view=Presentation(channel)
    class PaperHost(module.UciEngine):
        def handle(self,line):
            command=line.split()[:1]
            if command in (["stop"],["ponderhit"]):view.release()
            elif command in (["quit"],["position"],["ucinewgame"],["go"]):
                view.drop();self.trace_line=None
                if command==["go"]:self.timed=not any(x in line.split() for x in ("infinite","ponder"))
            return super().handle(line)
        def send(self,line):
            if paper_hook is not None:paper_hook.on_line(self,module,line,emit)
            if line.startswith("info string pico-turo-trace "):self.trace_line=line
            if line.startswith("bestmove ") and line!="bestmove 0000" and view.bus is not None and getattr(self,"timed",False) and getattr(self,"trace_line",None):
                view.offer(line,self.trace_line);return
            send(channel,line)
        def _search(self,board,limits,ctx):
            cap=0.35 if limits.infinite or limits.ponder else 4.0
            ctx.pondering=False
            ctx.hard=min(ctx.hard,cap) if ctx.hard is not None else cap
            ctx.soft=min(ctx.soft,ctx.hard) if ctx.soft is not None else ctx.hard
            if hooks.get("native_paper_search") is True and hasattr(ctx,"paper_trace"):
                return super()._search(board,limits,ctx)
            if paper_hook is not None:paper_hook.before_search(self,module,ctx)
            legal=list(board.legal_moves)
            if limits.searchmoves:legal=[m for m in legal if m in limits.searchmoves]
            if not legal:self.send("bestmove 0000");return
            result=module.think(board,limits,self.opts,ctx)
            if result is None or result.move not in legal:raise RuntimeError("Historical engine did not finish a legal candidate within its time budget")
            self.report(board,result,ctx)
            self.send("bestmove "+board.uci(result.move))
    return PaperHost()

