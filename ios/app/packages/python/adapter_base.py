"""Helpers shared by the engine family hosts."""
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

def session(protocol,finite,console=None):
    class Session:
        def handle(self,line):
            if console and console.before(line):return
            command=line
            if line.startswith("go ") and any(x in line.split() for x in ("infinite","ponder")):command=finite
            result=protocol(command)
            if console:console.after(line)
            return result
    return Session()
