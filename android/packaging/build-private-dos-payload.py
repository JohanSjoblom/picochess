#!/usr/bin/env python3
"""Pack only the local signed-app DOS browser runtime; never package DOS games."""
from pathlib import Path
import hashlib
import zipfile
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'dos-browser'
OUTPUT=ROOT/'app/src/main/assets/dos-browser.payload'
EXPECTED={
 'index.html','page.js','page.css','launcher.js','dos-engine.js','fritz-engine.js','gambit-engine.js','battle88-engine.js','python-chess.zip',
 'dos-runtime/fflate.js','dos-runtime/emulators.js','dos-runtime/wdosbox.js','dos-runtime/wdosbox.wasm','dos-runtime/wlibzip.js','dos-runtime/wlibzip.wasm','dos-runtime/EMULATORS-LICENSE','dos-runtime/FFLATE-LICENSE',
 'battle4000-engine.js','chessmaster-engine.js','dos-runtime/battle4000-worker.js','dos-runtime/battle4000-browser-adapter.py','dos-runtime/chessmaster-worker.js','dos-runtime/chessmaster-browser-adapter.py',
 'dos-runtime/kaissa-worker.js','dos-runtime/kaissa-browser-adapter.py','dos-runtime/fritz-worker.js','dos-runtime/fritz-browser-adapter.py','dos-runtime/gambit-worker.js','dos-runtime/gambit-browser-adapter.py','dos-runtime/battle88-worker.js','dos-runtime/battle88-browser-adapter.py',
 'pyodide/pyodide.asm.js','pyodide/libopenssl-1.1.1w.zip','pyodide/pyodide-lock.json','pyodide/pyodide.asm.wasm','pyodide/lzma-1.0.0-cp313-cp313-pyodide_2025_0_wasm32.whl','pyodide/python_stdlib.zip','pyodide/ssl-1.0.0-cp313-cp313-pyodide_2025_0_wasm32.whl','pyodide/pyodide.js',
}
files={f.relative_to(SOURCE).as_posix():f for f in SOURCE.rglob('*') if f.is_file()}
if files.keys()!=EXPECTED:raise SystemExit(f'Runtime manifest mismatch: extra={files.keys()-EXPECTED}, missing={EXPECTED-files.keys()}')
if any(f.is_symlink() for f in files.values()):raise SystemExit('Runtime must not contain symlinks')
tmp=OUTPUT.with_suffix('.tmp')
with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
 for name,file in files.items():z.write(file,name)
tmp.replace(OUTPUT)
print(OUTPUT,OUTPUT.stat().st_size,hashlib.sha256(OUTPUT.read_bytes()).hexdigest())
