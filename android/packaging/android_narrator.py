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
    if name.endswith(".py"):
        compile(text, name, "exec")
    return text.encode("utf-8")


def assets():
    for name in ("piconarrator.py", "narrator_board_motifs.py", "narrator_opening.py", "commentator_bank.py", "commentator_audio.py",
                 "dialogue_sequence.py", "narrator_material.py", "narrator_text.py"):
        body = (HERE / name).read_bytes()
        compile(body, name, "exec")
        yield name, body
    for name in ("nicole_duo_assets.json", "narrator_text_index.json", "narrator_gain.json"):
        body = (HERE / name).read_bytes()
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
            body = (source / name).read_bytes()
            if not body.startswith(b"OggS"):
                raise ValueError(f"Invalid Narrator OGG: {name}")
            yield f"narrator-assets/{folder}/{name}", body
        yield f"narrator-assets/{folder}/manifest.json", manifest
