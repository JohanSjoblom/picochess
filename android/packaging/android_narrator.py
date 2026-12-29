import re
"""Checked and deterministic Narrator assets and Android-specific integration."""
import json
from pathlib import Path
import importlib.util

HERE = Path(__file__).resolve().parent / "narrator"
spec = importlib.util.spec_from_file_location("_pico_android_narrator_seams", HERE / "seams.py")
seams = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seams)

PATCHES = {"mainloop.py": seams.mainloop, "picotalker.py": seams.talker, "picotutor.py": seams.tutor}


def patch(name, contents):
    patched = PATCHES[name](contents.decode("utf-8"))
    compile(patched, name, "exec")
    return patched.encode("utf-8")


def settings_template(contents):
    anchor = '            if (normalized === "tutor-comment") {'
    entry = (
        '            if (normalized === "narrator-voice") {\n'
        '                return ["off", "nicole", "hal", "dmitri", "maurice", "yasser", "zugaddict", "danny"];\n'
        '            }\n'
        '            if (normalized === "narrator-watcher-voice") {\n'
        '                return ["off", "on"];\n'
        '            }\n'
        '            if (normalized === "narrator-long-comments") {\n'
        '                return ["off", "on"];\n'
        '            }\n'
        '            if (normalized === "narrator-frequency") {\n'
        '                return ["low", "medium", "high"];\n'
        '            }\n'
    )
    return seams.swap(contents.decode("utf-8"), anchor, entry + anchor).encode("utf-8")


def settings_data(contents):
    line = '        self.write({"entries": payload})'
    extension = '''        for key, default, help_text in (
                ("narrator-voice", "off", "On-device game commentary: Nicole, HAL, Dmitri, Maurice, Yasser, John or Danny. Watcher analysis must stay enabled."),
                ("narrator-watcher-voice", "off", "Automatic Watcher announcements alongside Nicole, HAL, Dmitri, Maurice, Yasser, John or Danny: off (default) or on. Ignored when Narrator is off. Does not disable analysis or requested Coach advice."),
                ("narrator-long-comments", "off", "Permit longer reviewed idle remarks; ordinary voice unchanged."),
                ("narrator-frequency", "medium", "Narrator commentary frequency: low, medium (default), or high. Important chess events are still announced.")):
            row = next((row for row in payload if row["key"] == key), None)
            if row is None:
                payload.append({"key": key, "value": default, "enabled": True, "help": help_text})
            else:
                row["help"] = help_text
                if key == "narrator-frequency":
                    value = str(row["value"]).strip().lower()
                    row["value"] = value if value in ("low", "medium", "high") else default
        self.write({"entries": payload})'''
    source = seams.swap(contents.decode("utf-8"), line, extension)
    compile(source, "server.py", "exec")
    return source.encode("utf-8")


def dialogue(name, contents):
    """Apply dialogue.patch to one finished core file; every hunk must match exactly once."""
    text = contents.decode("utf-8")
    section = None
    hunks = []
    for line in (HERE / "dialogue.patch").read_text(encoding="utf-8").splitlines(True):
        if line.startswith("--- a/"):
            section = line[6:].strip()
        elif section != name or line.startswith("+++ b/"):
            continue
        elif line.startswith("@@"):
            hunks.append(([], []))
        else:
            if line[0] in " -":
                hunks[-1][0].append(line[1:])
            if line[0] in " +":
                hunks[-1][1].append(line[1:])
    if not hunks:
        raise ValueError(f"No Narrator dialogue changes for {name}")
    for old, new in hunks:
        text = seams.swap(text, "".join(old), "".join(new))
    if name == "mainloop.py":
        text = mainloop_text(text)
    if name.endswith(".py"):
        compile(text, name, "exec")
    return text.encode("utf-8")


def assets(include_optional_metadata=False):
    for name in ("piconarrator.py", "narrator_board_motifs.py", "narrator_opening.py", "commentator_bank.py", "commentator_audio.py",
                 "dialogue_sequence.py", "narrator_material.py", "narrator_text.py"):
        body = (HERE / name).read_bytes()
        compile(body, name, "exec")
        yield name, body
    # A source-only build with no optional recordings needs no clip-specific
    # textual or gain metadata either. Explicit local packs retain their
    # existing metadata and may override it through --voice-packs.
    have_audio = any(any((HERE / folder).glob("*.ogg")) for folder in ("clips", "nicole-clips"))
    empty = {"nicole_duo_assets.json": {"schema": 1, "bank": {}},
             "narrator_text_index.json": {"schema": 1, "sha256_text": {}},
             "narrator_gain.json": {"schema": 1, "units": "dB-absolute-source", "sha256_gain_db": {}}}
    for name in empty:
        body = ((HERE / name).read_bytes() if have_audio or include_optional_metadata
                else json.dumps(empty[name], separators=(",", ":")).encode("utf-8"))
        if json.loads(body).get("schema") != 1:
            raise ValueError(f"Invalid Narrator data: {name}")
        yield name, body
    for folder in ("clips", "nicole-clips"):
        source = HERE / folder
        manifest = (source / "manifest.json").read_bytes()
        rows = json.loads(manifest)
        if not rows or not all(isinstance(v, list) and v for v in rows.values()):
            raise ValueError(f"{folder} has no Narrator clips")
        names = {row["file"] for group in rows.values() for row in group}
        if len(names) != sum(map(len, rows.values())):
            raise ValueError(f"{folder} has duplicate filenames")
        for name in sorted(names):
            if Path(name).name != name or not name.endswith(".ogg"):
                raise ValueError(f"Invalid Narrator file name: {name}")
        # Public source checkouts intentionally omit private audio recordings.
        # A completely absent pack is optional; a partially present pack is
        # an error. Explicit --voice-packs data is added separately.
        present = {name for name in names if (source / name).is_file()}
        if not present:
            continue
        if present != names:
            raise ValueError(f"Incomplete optional Narrator audio pack: {folder}")
        for name in sorted(names):
            body = (source / name).read_bytes()
            if not body.startswith(b"OggS"):
                raise ValueError(f"Invalid Narrator OGG: {name}")
            yield f"narrator-assets/{folder}/{name}", body
        yield f"narrator-assets/{folder}/manifest.json", manifest


def swap(s,old,new):
 if s.count(old)!=1:raise RuntimeError('unmatched anchor: '+repr(old[:110]))
 return s.replace(old,new,1)
def mainloop_text(s):
 for indent,game,generation,ply,name in [(24,'live_game','generation','live_ply','finish_current'),(12,'generic_game','generic_generation','generic_ply','generic_finish')]:
  ind=' '*indent
  # Existing code has identical semantic guard, but spacing of the ply assignment differs across hosts.
  pattern=rf'^{ind}{ply}\s*=\s*{game}\.ply\(\)\n(?:\n)?{ind}def {name}\(\):\n{ind}    # Ein begonnenes Zwiegespraech darf die Antwort des Gegners ueberdauern, sonst nichts\.\n{ind}    return \({game} is self\.state\.game and {generation}==self\.state\.game_generation\n{ind}            and {ply}<=self\.state\.game\.ply\(\)<={ply}\+1\n{ind}            and not self\.online_mode\(\) and getattr\(self\.state\.interaction_mode,"name",""\) != "EXTERNAL"\n{ind}            and not self\.state\.takeback_active and not self\.state\.automatic_takeback\)\n'
  s,n=re.subn(pattern,f'{ind}from piconarrator import confirmed_reply_guard\n{ind}{name}=confirmed_reply_guard(self,{game},{generation})\n',s,flags=re.M)
  if n!=1:raise RuntimeError(f'unmatched port guard {name}: {n}')
 return swap(s,'        return PILOT.material_proposal(game,((generation,id(game)),game.ply(),revision),current,strong=strong)','        from piconarrator import confirmed_reply_guard\n        finish_current=confirmed_reply_guard(self,game,generation) if user_move_owner is not None else None\n        return PILOT.material_proposal(game,((generation,id(game)),game.ply(),revision),current,strong=strong,finish_current=finish_current)')
