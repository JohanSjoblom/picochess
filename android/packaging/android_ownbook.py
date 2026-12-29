#!/usr/bin/env python3
"""PicoChess generic rule: explicitly enabled internal UCI OwnBook takes precedence.
Default dry run; apply only against exact known source anchors, preserving unrelated code.
"""
from pathlib import Path
import argparse, ast, hashlib, shutil, datetime, difflib
ORIG='''        book_res = None
        if self.bookreader and self.state.variant not in ("atomic", "racingkings", "antichess"):'''
NEW='''        book_res = None
        # An explicitly enabled native UCI book belongs to the engine. A selected
        # external PicoChess book must not silently override its opening choices.
        own_book_enabled = engine_uses_own_book(self.engine)
        allow_external_book = not own_book_enabled or (self.pgn_mode() and self.state.pgn_book_test)
        if self.bookreader and allow_external_book and self.state.variant not in ("atomic", "racingkings", "antichess"):'''
HELPER='''def engine_uses_own_book(engine) -> bool:
    """Honor an explicitly configured, actually advertised UCI OwnBook check.
    Missing/false/unsupported options leave the user's ordinary book unchanged.
    """
    try:
        options = engine.get_options() or {}
        selected = engine.get_pgn_options() or {}
        supported = any(str(name).casefold() == "ownbook" and getattr(option, "type", None) == "check"
                        for name, option in options.items())
        enabled = any(str(name).casefold() == "ownbook" and str(value).strip().casefold() == "true"
                      for name, value in selected.items())
        return supported and enabled
    except (AttributeError, TypeError, ValueError):
        return False


'''
def transform(s):
 if NEW in s and HELPER in s:return s
 assert s.count(ORIG)==1, "Source book gate changed: review rather than overwrite."
 tree=ast.parse(s)
 # Insert ahead of the actual top-level Mainloop class whose think method owns this gate.
 classes=[n for n in tree.body if isinstance(n,ast.ClassDef) and any(isinstance(m,ast.AsyncFunctionDef) and m.name=="think" for m in n.body)]
 assert len(classes)==1,'Mainloop class changed'
 # Find decorators too, so no change in decorator binding.
 n=classes[0];line=min([n.lineno]+[x.lineno for x in n.decorator_list])
 lines=s.splitlines(keepends=True);lines.insert(line-1,HELPER);s=''.join(lines)
 s=s.replace(ORIG,NEW,1);ast.parse(s);return s
def test(s):
 from types import SimpleNamespace
 tree=ast.parse(s);f=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='engine_uses_own_book')
 mod=ast.Module(body=[f],type_ignores=[]);env={};exec(compile(ast.fix_missing_locations(mod),'<policy>','exec'),env)
 h=env['engine_uses_own_book']
 def eng(options,config):return SimpleNamespace(get_options=lambda:options,get_pgn_options=lambda:config)
 check={'OwnBook':SimpleNamespace(type='check')}
 assert h(eng(check,{'OwnBook':'true'}))
 assert h(eng(check,{'ownbook':True}))
 assert not h(eng(check,{'OwnBook':'false'}))
 assert not h(eng(check,{}))
 assert not h(eng({}, {'OwnBook':True}))
 assert not h(eng({'OwnBook':SimpleNamespace(type='spin')},{'OwnBook':True}))
 assert not h(eng({},None))
 # Verify PGN book-training override and normal, internal, external conditions straight from patched think source.
 n=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='allow_external_book' for t in n.targets))
 expr=ast.Expression(n.value);expr=compile(ast.fix_missing_locations(expr),'<gate>','eval')
 for internal,pgn,train,expected in [(False,False,False,True),(True,False,False,False),(True,True,True,True),(True,True,False,False),(False,True,True,True)]:
  self=SimpleNamespace(pgn_mode=lambda:pgn,state=SimpleNamespace(pgn_book_test=train))
  assert eval(expr,{},dict(self=self,own_book_enabled=internal))==expected
 print('PASS explicit advertised OwnBook true skips external; false/missing/unsupported retain external; PGN Book Training unchanged')
def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('mainloop',type=Path);a.add_argument('--apply',action='store_true');a.add_argument('--patch',type=Path);c=a.parse_args()
 p=c.mainloop;old=p.read_text();new=transform(old);test(new)
 if c.patch:c.patch.write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='mainloop.py',tofile='mainloop.py')))
 print('Old/new sha256',hashlib.sha256(old.encode()).hexdigest(),hashlib.sha256(new.encode()).hexdigest())
 if c.apply and old!=new:
  stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');backup=p.with_name(p.name+'.before-ownbook-'+stamp);shutil.copy2(p,backup)
  assert p.read_text()==old,'Concurrent source update; abort'
  tmp=p.with_name(p.name+'.ownbook-tmp');tmp.write_text(new);tmp.chmod(p.stat().st_mode);tmp.replace(p);print('Applied, backup:',backup)
 else:print('Read-only or already applied')
if __name__=='__main__':main()
