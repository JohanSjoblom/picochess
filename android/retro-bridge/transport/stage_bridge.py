#!/usr/bin/env python3
"""Stage a separate MAME Lua plugin; no ROMs or source installer are modified."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile

def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unknown chessengine source, review anchor: {old!r}")
    return source.replace(old, new)

def patched(source, layer):
    source = once(source, 'exports.name = "chessengine"', 'exports.name = "picochessbridge"')
    source = once(source, 'local plugin_path = ""', 'local plugin_path = ""\n' + layer)
    source = once(source, "  if conth.yield then\n    return conth.result\n  end\n  return nil\nend",
                  "  return read_pico_line()\nend")
    source = once(source, '  io.stdout:write(cmd .. "\\n")\n  io.stdout:flush()',
                  "  write_pico_line(cmd)")
    source = once(source, "      conth:continue(conth.result)\n", "")
    source = once(source, "  conth = emu.thread()\n  conth:start(scr)\n", "")
    return source

def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("source", type=Path, help="directory with approved chessengine Lua sources")
    arg.add_argument("destination", type=Path, help="new picochessbridge directory; never an existing installation")
    arg.add_argument("--machine", action="append", default=[], help="copy only these interface IDs; omit for all")
    a = arg.parse_args()
    if a.destination.name != "picochessbridge" or a.destination.exists() or a.destination.is_symlink():
        arg.error("destination must be a new directory named picochessbridge")
    if any(not re.fullmatch(r"[a-z0-9_]+", n) for n in a.machine):
        arg.error("invalid interface ID")
    iface = a.source / "interfaces"
    if a.machine:
        files = [iface / (name + ".lua") for name in sorted(set(a.machine))]
    else:
        files = sorted(iface.glob("*.lua"))
    if not files or any(not f.is_file() for f in files):
        arg.error("missing device interfaces")
    source = patched((a.source / "init.lua").read_text(), Path(__file__).with_name("file_transport.lua").read_text())
    manifest = json.loads((a.source / "plugin.json").read_text())
    manifest["plugin"].update(name="picochessbridge", description="PicoChess local file UCI bridge", start="false")
    a.destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.destination.parent) as temp:
        out = Path(temp) / "picochessbridge"
        (out / "interfaces").mkdir(parents=True)
        for f in files:
            shutil.copyfile(f, out / "interfaces" / f.name)
        (out / "init.lua").write_text(source)
        (out / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n")
        out.rename(a.destination)
    print(f"Staged {len(files)} interfaces to {a.destination}")

if __name__ == "__main__":
    main()
