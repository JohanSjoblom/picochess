"""Private, explicitly allowlisted preferences. Original PicoChess owns the INI."""

import json, re, configparser  # noqa: E401
from pathlib import Path
from configobj import ConfigObj
from uci.architecture import local_engine_directory

DEFAULTS = {
    "narrator-voice": "off",
    "narrator-output": "voice",
    "narrator-watcher-voice": "off",
    "narrator-frequency": "medium",
    "narrator-long-comments": "off",
    "theme": "light",
    "pieces": "merida",
    "web-board-theme": "natural_wood",
    "web-audio-backend-remote": "True",
    "volume-voice": "14",
    "speed-voice": "2",
    "computer-voice": "en:christina",
    "user-voice": "en:christina",
    "tutor-watcher": "False",
    "tutor-coach": "off",
    "tutor-explorer": "False",
    "language": "en",
    "engine-menu-sort": "file",
    "engine-favorites": "[]",
    "book": "books/a-nobook.bin",
    "time": "1",
    "depth": "0",
    "node": "0",
    "engine": "",
    "engine-level": "",
    "rdisplay": "False",
    "rsound": "False",
    "clockside": "left",
    "disable-short-notation": "False",
    "disable-confirm-message": "False",
    "enable-capital-letters": "False",
    "show-engine": "True",
    "ponder-interval": "3",
    "continue-game": "False",
    "alt-move": "False",
}
CHOICES = {
    "narrator-voice": {
        "off",
        "nicole",
        "hal",
        "dmitri",
        "maurice",
        "yasser",
        "zugaddict",
        "danny",
        "duo_yasser_john",
        "duo_danny_nicole",
    },
    "narrator-output": {"voice", "text", "both"},
    "narrator-watcher-voice": {"off", "on"},
    "narrator-frequency": {"low", "medium", "high"},
    "narrator-long-comments": {"off", "on"},
    "theme": {"light", "dark"},
    "pieces": {"alpha", "berlin", "leipzig", "merida", "neo", "uscf"},
    "web-board-theme": {"natural_wood", "blue", "green", "metal", "newspaper", "soft", "wood"},
    "web-audio-backend-remote": {"true", "false", "on", "off", "1", "0", "yes", "no"},
    "tutor-watcher": {"true", "false", "on", "off", "1", "0", "yes", "no"},
    "tutor-coach": {"on", "off", "lift", "brain", "hand"},
    "tutor-explorer": {"true", "false", "on", "off", "1", "0", "yes", "no"},
    "volume-voice": set(map(str, range(21))),
    "speed-voice": set(map(str, range(10))),
    "language": {"en", "de", "nl", "fr", "es", "it"},
    "engine-menu-sort": {"file", "engine", "manufacturer"},
    "clockside": {"left", "right"},
    "ponder-interval": set(map(str, range(1, 9))),
    **{
        key: {"true", "false", "on", "off", "1", "0", "yes", "no"}
        for key in (
            "disable-short-notation",
            "disable-confirm-message",
            "enable-capital-letters",
            "show-engine",
            "continue-game",
            "alt-move",
            "rdisplay",
            "rsound",
        )
    },
    "depth": set(map(str, range(99))),
    "node": set(map(str, range(99))),
}
PATH = Path("/upstream/picochess.ini")


def catalog():
    return json.loads(Path("/upstream/engine-catalog.json").read_text())


def books():
    return json.loads(Path("/upstream/private-books.json").read_text())


def levels(entry):
    if "profileText" in entry:
        parser = configparser.ConfigParser()
        parser.read_string(entry["profileText"])
        return parser.sections()
    return list(entry.get("profiles", {}))


def favorite_ids(value):
    """Favorites are inert profile IDs, not paths to read or execute.
    Preserve unavailable IDs so a removed pack or own engine can return.
    """
    from uci.engine_provider import EngineProvider
    return [i for i in EngineProvider.parse_starred_ids(value)
            if isinstance(i, str) and len(i) <= 180 and
            re.fullmatch(r"(?:[A-Za-z0-9_][A-Za-z0-9._-]*/)*[A-Za-z0-9_][A-Za-z0-9._-]*", i)][:100]


def normalized(k, v):
    if k in ("computer-voice", "user-voice") and str(v).strip().lower() in ("", "none", "mute"):
        return "mute"
    if k == "engine-favorites":
        ids = favorite_ids(v)
        return json.dumps(ids, separators=(",", ":"))
    return str(v)


def valid(k, v):
    if k in ("computer-voice", "user-voice"):
        return str(v) in ("mute", "en:christina") or str(v) in json.loads(Path("/upstream/private-voices.json").read_text())
    if k in CHOICES:
        return str(v).lower() in CHOICES[k]
    if k == "time":
        parts = str(v).split()
        return 1 <= len(parts) <= 4 and all(p.isdigit() and 0 <= int(p) < 999 for p in parts)
    if k == "book":
        return str(v) == "books/a-nobook.bin" or (str(v) in books() and str(v).startswith("books/"))
    if k == "engine":
        return not v or str(v) in {str(local_engine_directory() / e["file"]) for e in catalog()}
    if k == "engine-level":
        return not v or str(v) in {l for e in catalog() for l in levels(e)}  # noqa: E741
    if k == "engine-favorites":
        try:
            ids = json.loads(str(v))
            return (
                isinstance(ids, list)
                and len(ids) <= 100
                and ids == favorite_ids(ids)
            )
        except (ValueError, TypeError):
            return False
    return False


def read_preferences():
    result = {}
    if PATH.exists():
        try:
            active = ConfigObj(str(PATH), encoding="utf-8")
        except Exception:
            active = {}
        for line in PATH.read_text().splitlines():
            m = re.fullmatch(r"\s*(#\s*)?([a-zA-Z0-9_-]+)\s*=\s*(.*?)\s*", line)
            if not m or m[2] not in DEFAULTS:
                continue
            key = m[2]
            value = normalized(key, active.get(key, m[3]) if not m[1] else m[3])
            if valid(key, value):
                result[key] = {"value": value, "enabled": not bool(m[1])}
    return result


def latent_preferences(saved):
    """Retain inert unavailable selections separately from executable INI paths."""
    try:
        data = json.loads(saved or "{}")
    except (ValueError, TypeError):
        return "{}"
    if not isinstance(data, dict):
        return "{}"
    result = {}
    for key in ("user-voice", "computer-voice", "book"):
        pref = data.get(key)
        if not isinstance(pref, dict):
            continue
        value = pref.get("value")
        if not isinstance(value, str) or ".." in value or valid(key, value):
            continue
        safe = (
            re.fullmatch(r"[A-Za-z0-9_-]{1,24}:[A-Za-z0-9 _.-]{1,100}", value)
            if key != "book" else
            value == "books/opening.data" or re.fullmatch(r"books/[A-Za-z0-9_][A-Za-z0-9 _().+-]{0,135}\.bin", value)
        )
        if safe:
            result[key] = {"value": value, "enabled": bool(pref.get("enabled", True))}
    return json.dumps(result)


def restore(saved, defaults="{}"):
    try:
        local_defaults = json.loads(defaults)
    except (ValueError, TypeError):
        local_defaults = {}
    if not isinstance(local_defaults, dict):
        local_defaults = {}
    try:
        data = json.loads(saved or "{}")
    except (ValueError, TypeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    latent = json.loads(latent_preferences(saved))
    active = ConfigObj(encoding="utf-8")
    disabled = []
    for k, v in DEFAULTS.items():
        if k in ("narrator-voice", "narrator-frequency") and k in local_defaults and valid(k, local_defaults[k]):
            v = local_defaults[k]
        pref = data.get(k, {})
        if k == "engine-favorites" and isinstance(pref, dict) and "value" in pref:
            pref = {**pref, "value": normalized(k, pref["value"])}
        if isinstance(pref, dict) and "value" in pref and valid(k, pref["value"]):
            v = pref["value"]
            enabled = bool(pref.get("enabled", True))
        else:
            enabled = latent.get(k, {}).get("enabled", True)
        if k in ("computer-voice", "user-voice") and v == "mute":
            enabled = False
        if enabled and not (k in ("engine", "engine-level") and not v):
            active[k] = v
        else:
            disabled.append(f"#{k} = {v}")
    active.filename = str(PATH)
    active.write()
    if disabled:
        with PATH.open("a") as f:
            f.write("\n".join(disabled) + "\n")


def export():
    return json.dumps(read_preferences())


def validate_entries(body):
    try:
        entries = json.loads(body).get("entries")
    except (ValueError, AttributeError):
        return False
    return (
        isinstance(entries, list)
        and 0 < len(entries) <= len(DEFAULTS)
        and all(isinstance(e, dict) and valid(e.get("key"), e.get("value")) for e in entries)
    )
