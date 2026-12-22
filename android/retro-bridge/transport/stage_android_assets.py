#!/usr/bin/env python3
"""Regenerate built-in Retro Lua/config data from approved local sources.

No ROMs, device files, or credentials are read. The caller supplies MAME's
-listxml output and a Randy/PicoChess retro.ini for the target emulator release.
Always writes to a new candidate directory for review, never a live asset path.
"""
import argparse
import configparser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "catalog"))
from retro_inventory import dependencies

NAME = re.compile(r"[a-z0-9_]{1,48}")
REFERENCE = re.compile(r'load_interface\("([a-z0-9_]{1,48})"\)')
START = "function exports.startplugin()\n"
LEASE = """  -- A paused external session expires when emulation next resumes.
  local bridge_deadline = os.time() + 160
  emu.register_periodic(function()
    if not quitting and os.time() >= bridge_deadline then
      quitting = true
      manager.machine:exit()
    end
  end)

"""


def native_devices(xml):
    # This treats merged ROMs as belonging to their parent and still requires
    # a direct named archive to start the child via MAME4droid ACTION_VIEW.
    systems = {}
    for _, m in ET.iterparse(xml, events=("end",)):
        if m.tag != "machine":
            continue
        systems[m.attrib["name"]] = dict(
            parents=[m.get(k) for k in ("cloneof", "romof") if m.get(k)],
            devices=[d.get("name") for d in m.findall("device_ref")],
            media=any(a.get("optional") != "yes" and not a.get("merge")
                      for tag in ("rom", "disk") for a in m.findall(tag)),
            software=[a.get("name") for a in m.findall("softwarelist")],
        )
        m.clear()
    return systems


def interface_ready(machine, interfaces):
    frontier, seen = [machine], set()
    while frontier:
        name = frontier.pop()
        if name in seen:
            continue
        seen.add(name)
        file = interfaces / (name + ".lua")
        if not file.is_file() or file.stat().st_size > 196608 or len(seen) > 40:
            return False
        frontier.extend(REFERENCE.findall(file.read_text(encoding="utf-8", errors="replace")))
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="approved local chessengine Lua folder")
    parser.add_argument("--listxml", type=Path, required=True, help="MAME machine metadata: mame -listxml > file")
    parser.add_argument("--retro-ini", type=Path, required=True)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    args.destination.mkdir(parents=False, exist_ok=False)
    plugin = args.destination / "picochessbridge"
    subprocess.run([sys.executable, str(BASE / "stage_bridge.py"), str(args.source), str(plugin)], check=True)
    shutil.copyfile(BASE.parent / "Evo-Brückentest" / "app" / "src" / "main" / "assets" / "boot.lua",
                    args.destination / "boot.lua")
    f = plugin / "init.lua"
    text = f.read_text(encoding="utf-8")
    if text.count(START) != 1:
        raise ValueError("Missing or repeated Retro lease hook")
    live = (BASE.parents[1] / "app/src/main/assets/retro/picochessbridge/init.lua").read_text(encoding="utf-8")
    if live.count(START) != 1 or text.count("\nreturn exports") != 1 or live.count("\nreturn exports") != 1:
        raise ValueError("Missing or repeated Retro startup hooks")
    hook = live.split(START, 1)[1].split("\nreturn exports", 1)[0]
    f.write_text(text.split(START, 1)[0] + START + hook + "\nreturn exports\n", encoding="utf-8")
    cfg = configparser.ConfigParser(interpolation=None)
    with args.retro_ini.open(encoding="utf-8-sig") as file:
        cfg.read_file(file)
    systems = native_devices(args.listxml)
    entries = {}
    for section in cfg.sections():
        prefix, _, code = section.partition("/")
        if prefix != "mame" or not NAME.fullmatch(code) or not interface_ready(code, plugin / "interfaces"):
            continue
        if code not in systems or systems[code]["software"]:
            continue  # no plain ROM ACTION_VIEW argument for the configured variant
        deps = dependencies(code, systems)
        if deps["unknown"]:
            continue
        entries[code] = sorted({code, *deps["media"]})
    if entries.get("amsterd") != ["amsterd"]:
        raise ValueError("Expected direct Amsterdam smoke-test entry")
    (args.destination / "direct-roms.json").write_text(json.dumps(entries, sort_keys=True, indent=2) + "\n",
                                                        encoding="utf-8")
    print(f"Staged {len(entries)} direct-ROM Android profiles in {args.destination}")


if __name__ == "__main__":
    main()
