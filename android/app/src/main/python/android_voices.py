"""Private, additive voice overlay for the Android-distributed original core."""
import logging
import os
from pathlib import Path
import re
import tempfile

from configobj import ConfigObj, ConfigObjError

log = logging.getLogger(__name__)
LANG = re.compile(r"[a-z]{2}(?:[-_][a-zA-Z]{2,8})?\Z")
SPEAKER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_. +'-]{0,78}\Z")
LABELS = {"small": 6, "medium": 8, "large": 11}
MAX_FILES = 40000


def voice_file(name):
    # Unicode titles and spaces are okay; paths, hidden files, control chars
    # and query/fragment delimiters are not. PicoChess looks up flat OGG stems.
    return (5 <= len(name) <= 180 and name.lower().endswith(".ogg")
            and not name.startswith(".") and name.isprintable()
            and not any(c in name for c in "/\\?#<>"))


def config(path):
    if path.is_file() and not path.is_symlink() and path.stat().st_size <= 1_000_000:
        return ConfigObj(str(path), encoding="utf-8", interpolation=False)
    return ConfigObj(encoding="utf-8", interpolation=False)


def metadata(catalog, lang, name):
    language = catalog.get(lang, {})
    section = language.get(name, {}) if isinstance(language, dict) else {}
    row = {}
    for key, width in LABELS.items():
        value = section.get(key) if isinstance(section, dict) else None
        row[key] = value.strip() if (isinstance(value, str) and value.strip()
                                     and len(value) <= 80 and value.isprintable()) else name[:width]
    return row


def dirs(root):
    with os.scandir(root) as entries:
        return sorted((entry.name for entry in entries if entry.is_dir(follow_symlinks=False)))


def merge(core, extras):
    """Expose compatible missing files only. Neither upstream nor input audio is copied."""
    core, extras = Path(core), Path(extras)
    if not extras.is_dir() or extras.is_symlink():
        return (0, 0)
    extras = extras.resolve(strict=True)
    target = core / "talker" / "voices"
    if not target.is_dir() or target.is_symlink():
        return (0, 0)
    voice_ini = target / "voices.ini"
    baseline = core / ".android-original-voices.ini"
    if not baseline.exists():
        baseline.write_bytes(voice_ini.read_bytes())
    original = config(baseline)
    try:
        extra_conf = config(extras / "voices.ini")
    except (OSError, ConfigObjError, UnicodeError):
        log.warning("Custom Android voice labels unreadable; deriving labels from the folders")
        extra_conf = config(extras / ".no-voice-catalog")
    linked = added = seen = 0
    for lang in dirs(extras):
        if not LANG.fullmatch(lang):
            continue
        for speaker in dirs(extras / lang):
            if not SPEAKER.fullmatch(speaker):
                continue
            root = extras / lang / speaker
            destination = target / lang / speaker
            if destination.parent.is_symlink() or destination.is_symlink():
                continue
            usable = False
            with os.scandir(root) as items:
                for file in items:
                    if not voice_file(file.name) or not file.is_file(follow_symlinks=False):
                        continue
                    seen += 1
                    if seen > MAX_FILES:
                        break
                    destination.mkdir(parents=True, exist_ok=True)
                    dest = destination / file.name
                    try:
                        dest.symlink_to(file.path)
                        linked += 1
                    except FileExistsError:
                        continue
                    finally:
                        if dest.is_file():
                            usable = True
            if usable:
                if lang not in original:
                    original[lang] = {}
                if speaker not in original[lang]:
                    original[lang][speaker] = metadata(extra_conf, lang, speaker)
                    added += 1
            if seen > MAX_FILES:
                break
        if seen > MAX_FILES:
            break

    if added:
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=target, prefix=".voices-", delete=False) as file:
                tmp = Path(file.name)
                original.write(file)
            if tmp.read_bytes() != voice_ini.read_bytes():
                tmp.replace(voice_ini)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return linked, added
