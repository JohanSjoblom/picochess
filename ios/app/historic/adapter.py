"""Finite-search UCI host for the unmodified desktop sources.
Browser workers replace stdin and native threads; engine algorithms remain unchanged.
Each engine family brings its own host module (host_<adapter>.py).
"""
import importlib,json
from historic_host import send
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
    if not kind.isidentifier():raise ValueError("Unsupported engine adapter")
    engine=importlib.import_module("host_"+kind).create(channel,module,hooks)
    engine_channel=channel

def handle_command(channel,line):
    if channel!=engine_channel:raise ValueError("Wrong engine channel")
    try:
        engine.handle(line)
    except Exception as e:
        send(channel,"info string Python engine error: "+repr(e))
        if line.startswith("go"):send(channel,"bestmove 0000")
