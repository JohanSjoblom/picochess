#!/usr/bin/env python3
"""Patch only the two exact 0.1.132 template members in the staged payload."""
import gzip, hashlib, io, tarfile
from pathlib import Path
import importlib.util
root=Path(__file__).resolve().parent
source=root/'app/src/main/assets/picochess-core.payload'
spec=importlib.util.spec_from_file_location('pico_popup',root/'packaging/android_select_popup.py')
patch=importlib.util.module_from_spec(spec); spec.loader.exec_module(patch)
expected={'web/picoweb/templates/clock.html': ('ee547943dffe033db3edcdf690ae4f7d4031977a8f783a0d913d13ed3bfc93a5', 'c64cb0b9b635f3e5e2d45c2bcaca79887847d1adcf6cb8c97026dcc1c3c6a8b7'), 'web/picoweb/templates/settings.html': ('0a3bba67ac906a82bab8ce6c2f25ac377814ebdcad55daaa6b9945bd3faaaa05', '5e6366bcc073903ae2863597b6018300c2ad1228be94c17dbcec9799f4a1defb')}
tmp=source.with_suffix('.popup-tmp')
assert not tmp.exists()
seen=set()
try:
 with tarfile.open(source,'r:gz') as old, tmp.open('xb') as f, gzip.GzipFile(fileobj=f,mode='wb',mtime=0) as g, tarfile.open(fileobj=g,mode='w') as new:
  for m in old:
   if not m.isfile():
    new.addfile(m); continue
   data=old.extractfile(m).read()
   if m.name in expected:
    oldhash,newhash=expected[m.name]
    h=hashlib.sha256(data).hexdigest()
    if h==oldhash:
     data=patch.patch(data.decode()).encode()
    assert hashlib.sha256(data).hexdigest()==newhash, ('Unexpected template; use normal staging workflow',m.name)
    seen.add(m.name)
   m.size=len(data);new.addfile(m,io.BytesIO(data))
 assert seen==set(expected)
 backup=source.with_suffix('.payload-0.1.132-backup')
 assert not backup.exists()
 source.rename(backup)
 try: tmp.rename(source)
 except Exception: backup.rename(source); raise
 print('Patched and verified exact template hashes; backup preserved.')
finally:
 if tmp.exists(): tmp.unlink()
