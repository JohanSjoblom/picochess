"""Host of one engine family; loaded by the generic adapter."""
from historic_host import send
from adapter_base import ThreadFacade,session

def create(channel,module,hooks):
    emit=lambda line:send(channel,str(line))
    console=hooks.get("console")
    module._threading=ThreadFacade(module._threading)
    if console:console.install(module,module.__file__.split("/")[-1],emit)
    instance=module.Engine(out=emit)
    protocol=instance.command
    return session(protocol,"go movetime 350",hooks.get("console"))
