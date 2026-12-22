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
        '                return ["off", "nicole", "hal"];\n'
        '            }\n'
    )
    return seams.swap(contents.decode("utf-8"), anchor, entry + anchor).encode("utf-8")


def settings_data(contents):
    line = '        self.write({"entries": payload})'
    extension = '''        if not any(row["key"] == "narrator-voice" for row in payload):
            payload.append({"key": "narrator-voice", "value": "off", "enabled": True,
                            "help": "On-device game commentary; Nicole or HAL replaces automatic Watcher speech, not analysis."})
        self.write({"entries": payload})'''
    source = seams.swap(contents.decode("utf-8"), line, extension)
    compile(source, "server.py", "exec")
    return source.encode("utf-8")


def assets():
    for name in ("piconarrator.py", "narrator_board_motifs.py", "narrator_opening.py"):
        body = (HERE / name).read_bytes()
        compile(body, name, "exec")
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
