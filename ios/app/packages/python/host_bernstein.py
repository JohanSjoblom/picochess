"""Host of one engine family; loaded by the generic adapter."""
from historic_host import send
from adapter_base import ThreadFacade,session

def create(channel,module,hooks):
    emit=lambda line:send(channel,str(line))
    module.threading=ThreadFacade(module.threading)
    instance=module.UciEngine()
    instance.send=emit
    protocol=instance.handle
    return session(protocol,"go depth 1",hooks.get("console"))
