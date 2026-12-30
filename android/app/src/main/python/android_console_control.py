"""Authenticated signed console command adapter, no second board and no arbitrary UCI strings."""
import json,re,math
KINDS=frozenset(('machack_dec_enhanced','machack_its','chess46'))
BASE=1900001000
CMDS={1:('new',None),2:('back',None),3:('move',None),4:('speed','pdp6'),5:('speed','ka10'),6:('speed','pc'),7:('think',False),8:('think',True),9:('print',False),10:('print',True),11:('score',None),12:('printBoard',None),**{20+i:('level',i) for i in range(1,7)},27:('level','tournament')}
STATE_FIELDS={'seq','thinking','score','pv','ply','maxPly','speed','last','engineSide','generation','lastSearch','paper','lamps','used','fen','side','clockSide','elapsed','instr','level','adaptive','depth','over','running','log','nodes','board'}
def capture_line(c,s):
    if len(s.encode('utf-8'))>30000:return
    if not c.opted:return
    if s.startswith('info string pico-console-state '):
        d=json.loads(s[len('info string pico-console-state '):])
        if not isinstance(d,dict):return
        d={k:v for k,v in d.items() if k in STATE_FIELDS}
        if type(d.get('thinking')) is not bool: return
        if d.get('fen') is not None and not isinstance(d.get('fen'),str):return
        # The provider is signature-verified; still bound every collection sent to UI.
        for k,lim in [('paper',250),('log',160),('lamps',24)]:
            if k in d:
                if not isinstance(d[k],list):return
                d[k]=d[k][-lim:]
        c.console=d
    elif s.startswith('info string pico-console-reply '):
        d=json.loads(s[len('info string pico-console-reply '):])
        if isinstance(d,dict) and type(d.get('id')) is int and d['id']-BASE in CMDS:
            r=d.get('result')
            if isinstance(r,list):
                r=[x[:256] for x in r[-160:] if isinstance(x,str)]
            elif not isinstance(r,str):return
            c.consoleSerial+=1;c.consoleReply={'code':d['id'],'result':r}
async def dispatch(daemon,imports,provider,c,key):
    if type(key) is not int or key-BASE not in CMDS or not c.available() or c.kind not in KINDS:return False
    what,value=CMDS[key-BASE]
    if c.kind=='chess46' and what in {'speed','level','think','print'}:return False
    if c.kind!='chess46' and what in {'score','printBoard'}:return False
    e=daemon.engine
    if (getattr(e,'transport',None) is None or getattr(e.transport,'_historic',None) is not c
        or not getattr(e,'_android_show_artwork',False)):return False
    if what in {'new','back','move'}:
        if c.kind!='chess46' and e.is_thinking():return False
        from android_engine_view import game_action
        event=game_action(daemon,imports,provider,'take-back' if what=='back' else what)
        if event is False:return False
        if event is not None:
            from utilities import Observable
            await Observable.fire(event)
        c.consoleSerial+=1;c.consoleReply={'code':key,'result':'ok'}
        return True
    if not c.console:return False
    if (e.is_thinking() or c.console.get('thinking')) and what not in {'speed','level','think','print','score'}:return False
    if what=='printBoard':
        what='type';value={'fen':daemon.state.game.fen(),'text':'PRINT'}
    command={'id':key,'do':what,'value':value}
    e.transport.write(('pico-console-control '+json.dumps(command,separators=(',',':'))+'\n').encode())
    return True
