#!/usr/bin/env python3
"""Read-only, advisory MAME Retro inventory. Never starts an emulator."""
import argparse
import configparser
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

NAME = re.compile(r"[a-z0-9_]+")


def devices(xml_files):
    result = {}
    for path in xml_files:
        for _, machine in ET.iterparse(path, events=("end",)):
            if machine.tag != "machine":
                continue
            result[machine.attrib["name"]] = dict(
                parents=[machine.get(k) for k in ("cloneof", "romof") if machine.get(k)],
                devices=[d.get("name") for d in machine.findall("device_ref")],
                media=any(a.get("optional") != "yes"
                          for tag in ("rom", "disk") for a in machine.findall(tag)),
                software=[a.get("name") for a in machine.findall("softwarelist")],
            )
            machine.clear()
    return result


def dependencies(name, systems):
    required, parents, unknown, software = set(), set(), set(), set()
    seen = set()

    def visit(key):
        if key in seen:
            return
        seen.add(key)
        info = systems.get(key)
        if info is None:
            unknown.add(key)
            return
        if info["media"]:
            required.add(key)
        software.update(info["software"])
        for parent in info["parents"]:
            parents.add(parent)
            visit(parent)
        for device in info["devices"]:
            visit(device)

    visit(name)
    return dict(media=sorted(required), parents=sorted(parents),
                unknown=sorted(unknown), software_lists=sorted(software))


def files(root, folder):
    try:
        children = list((root / folder).iterdir())
    except FileNotFoundError:
        return set()
    return {p.name for p in children if p.is_file() or p.is_dir()}


def scan(ini, root, systems):
    cfg = configparser.ConfigParser(interpolation=None)
    with ini.open(encoding="utf-8-sig") as file:
        cfg.read_file(file)
    roms, artwork = files(root, "roms"), files(root, "artwork")
    plugin = root / "plugins" / "chessengine"
    plugin_files = all((plugin / f).is_file() for f in ("plugin.json", "init.lua"))
    items, skipped = [], []
    for section in cfg.sections():
        prefix, sep, name = section.partition("/")
        if not sep or prefix != "mame" or not NAME.fullmatch(name):
            skipped.append(section)
            continue
        deps = dependencies(name, systems)
        has = lambda listing, key: any(key+s in listing for s in ("", ".zip", ".7z"))
        items.append(dict(id=section, machine=name, title=cfg[section].get("name", name),
                          manifest=deps, direct_rom_candidate=has(roms, name),
                          media_not_seen_by_name=[k for k in deps["media"] if not has(roms, k)],
                          artwork_candidate=has(artwork, name),
                          interface_candidate=plugin_files and
                              (plugin / "interfaces" / (name+".lua")).is_file(),
                          state="inspection_only"))
    return dict(schema=1, rom_directory_seen=(root/"roms").is_dir(),
                chessengine_plugin_candidate=plugin_files, profiles=items,
                skipped_sections=skipped, transport="unverified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retro-ini", type=Path, required=True)
    parser.add_argument("--mame-data", type=Path, required=True)
    parser.add_argument("--listxml", type=Path, action="append", default=[])
    args = parser.parse_args()
    if not args.mame_data.is_dir():
        parser.error("--mame-data is not a readable directory")
    print(json.dumps(scan(args.retro_ini, args.mame_data, devices(args.listxml)),
                     ensure_ascii=False, indent=2))
