"""Host of one engine family; loaded by the generic adapter."""
from historic_host import send
from adapter_base import ThreadFacade,session

def create(channel,module,hooks):
    emit=lambda line:send(channel,str(line))
    module.threading=ThreadFacade(module.threading)
    module.print=lambda *items,**kwargs:emit(" ".join(map(str,items)))
    instance=module.UciHandler()
    def protocol(line):
        if line=="quit":instance._stop_command();return
        return instance._handle_command(line)
    return session(protocol,"go movetime 350",hooks.get("console"))
