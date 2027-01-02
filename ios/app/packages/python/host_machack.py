"""Host of one engine family; loaded by the generic adapter."""
import ast,inspect
from historic_host import send
from adapter_base import ThreadFacade,session

def create(channel,module,hooks):
    emit=lambda line:send(channel,str(line))
    console=hooks.get("console")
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
    stdin=module._browser_uci_session();next(stdin)
    def protocol(line):
        try:stdin.send(line+"\n")
        except StopIteration:
            if line!="quit":raise
    return session(protocol,"go depth 1",hooks.get("console"))
