"""Finite-search UCI host for the unmodified desktop sources.
Browser workers replace stdin and native threads; both algorithms remain unchanged.
"""
import io,sys,chess,importlib,types,json
from historic_host import send
def paper_host(channel,module,hooks):
    paper_hook=hooks.get("paper")
    emit=lambda line:send(channel,line)
    module.SYNC_MODE=True
    class PaperHost(module.UciEngine):
        def send(self,line):
            if paper_hook is not None:paper_hook.on_line(self,module,line,emit)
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

def pionier_host(channel,pn):
    class PionierHost(pn.UCI):
        def send(self,line): send(channel,line)
        def start(self,limits):
            board=self.board.copy()
            limits=limits.at_skill(self.skill)
            cap=0.35 if limits.infinite or limits.ponder else 4.0
            limits.seconds=cap if limits.seconds is None else min(limits.seconds,cap)
            limits.infinite=False
            limits.ponder=False
            if self.historical:
                if self.adaptive or self.positional or self.safety or self.linked:
                    cls=pn.LinkedGoalSearch if self.linked else pn.EnhancedSearch
                    search=cls(board,limits,self.width,self.send,self.trace,self.trace_depth,
                               self.promotion_review,self.adaptive,self.positional,self.safety,
                               self.safety_depth,self.safety_reserve)
                else:
                    search=pn.HistoricalSearch(board,limits,self.width,self.send,self.trace,self.trace_depth,
                                               self.promotion_review)
            else:
                search=pn.Search(board,limits,self.width,self.send,self.trace,self.tactical_extension)
            self.search=search
            try:
                result=search.run()
                if result not in self.board.legal_moves and not self.board.is_game_over():
                    raise RuntimeError("Pionier returned no legal move")
                self.send(f"bestmove {result.uci() if result else '0000'}")
            finally:
                search.static_scores.cache_clear()
                if isinstance(search,pn.HistoricalSearch):
                    search.models.cache_clear();search.square_results.cache_clear()
                if isinstance(search,pn.EnhancedSearch):search.position_bonus.cache_clear()
                self.search=None
        def handle(self,line):
            # Reuse the desktop protocol parser unchanged for each complete UCI line.
            old=sys.stdin
            try:
                sys.stdin=io.StringIO(line+"\n")
                self.run()
            finally: sys.stdin=old

    return PionierHost()

class InlineThread:
    """A worker is already an isolated execution thread. Run its engine search
    there, without spawning unavailable operating-system threads."""
    def __init__(self,target=None,args=(),kwargs=None,daemon=None,**other):
        self.target=target;self.args=args;self.kwargs=kwargs or {};self.running=False
    def start(self):
        self.running=True
        try:
            if self.target:self.target(*self.args,**self.kwargs)
        finally:self.running=False
    def join(self,timeout=None):pass
    def is_alive(self):return self.running

class ThreadFacade:
    Thread=InlineThread
    def __init__(self,real):self.real=real
    def __getattr__(self,key):return getattr(self.real,key)

def finite_analysis(line,kind):
    if line.startswith("go ") and any(x in line.split() for x in ("infinite","ponder")):
        return "go depth 1" if kind in ("bernstein","machack") else "go movetime 350"
    return line

def extra_host(channel,module,kind,hooks):
    """Preserve algorithms/emulated CPU and original protocol code.
    Only replace the native thread/stdio adapter at runtime."""
    import ast,inspect
    emit=lambda line:send(channel,str(line))
    console=hooks.get("console")
    if kind=="bernstein":
        module.threading=ThreadFacade(module.threading)
        instance=module.UciEngine()
        instance.send=emit
        protocol=instance.handle
    elif kind=="chess46":
        module._threading=ThreadFacade(module._threading)
        if console:console.install(module,module.__file__.split("/")[-1],emit)
        instance=module.Engine(out=emit)
        protocol=instance.command
    elif kind=="duchess":
        module.threading=ThreadFacade(module.threading)
        instance=module.Engine(out=emit)
        protocol=instance.handle
    elif kind=="chess05":
        module.threading=ThreadFacade(module.threading)
        module.print=lambda *items,**kwargs:emit(" ".join(map(str,items)))
        instance=module.UciHandler()
        def protocol(line):
            if line=="quit":instance._stop_command();return
            return instance._handle_command(line)
    elif kind=="machack":
        module.threading=ThreadFacade(module.threading)
        module.say=emit
        if console:console.install(module,module.__file__.split("/")[-1],emit)
        tree=ast.parse(inspect.getsource(module.main));main=tree.body[0]
        # Turn only the literal stdin loop into a resumable channel. Keep its
        # locals (engine, worker and pending) and its real UCI parser.
        loop=next(n for n in main.body if isinstance(n,ast.For) and isinstance(n.iter,ast.Attribute) and n.iter.attr=="stdin")
        receive=ast.Assign(targets=[loop.target],value=ast.Yield(value=None))
        main.body[main.body.index(loop)]=ast.While(test=ast.Constant(True),body=[receive,*loop.body],orelse=[])
        main.body=[n for n in main.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Attribute) and n.value.func.attr=="_exit")]
        main.name="_browser_uci_session";ast.fix_missing_locations(tree)
        exec(compile(tree,module.__file__,"exec"),module.__dict__)
        session=module._browser_uci_session();next(session)
        def protocol(line):
            try:session.send(line+"\n")
            except StopIteration:
                if line!="quit":raise
    else:raise ValueError("Unsupported bundled engine adapter")
    class Session:
        def handle(self,line):
            if console and console.before(line):return
            result=protocol(finite_analysis(line,kind))
            if console:console.after(line)
            return result
    return Session()

engine=None
engine_channel=None
def initialize(channel,source,kind,config_json="{}"):
    config=json.loads(config_json)
    hooks={"native_paper_search":config.get("nativePaperSearch") is True}
    for key in ("paper","console"):
        name=config.get(key)
        if name:
            if not isinstance(name,str) or not name.endswith(".py") or not name[:-3].isidentifier():raise ValueError("Invalid optional adapter module")
            hooks[key]=importlib.import_module(name[:-3])
    global engine,engine_channel
    if not source.endswith(".py") or not source[:-3].isidentifier():raise ValueError("Invalid bundled Python source")
    module=importlib.import_module(source[:-3])
    engine=paper_host(channel,module,hooks) if kind=="paper" else pionier_host(channel,module) if kind=="pionier" else extra_host(channel,module,kind,hooks)
    engine_channel=channel

def handle_command(channel,line):
    if channel!=engine_channel:raise ValueError("Wrong engine channel")
    try:
        engine.handle(line)
    except Exception as e:
        send(channel,"info string Python engine error: "+repr(e))
        if line.startswith("go"):send(channel,"bestmove 0000")
