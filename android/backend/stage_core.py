#!/usr/bin/env python3
"""Stage an explicit upstream runtime snapshot, not the Mac user's checkout state."""
import argparse
import io
import gzip
from pathlib import Path
import subprocess
import tarfile
import hashlib
import re
import tempfile
from urllib.request import urlopen

PIN = "c4bb7f98ae2e25f5972d9c2c95aac7714c86e957"
TOP_DATA = {"LICENSE", "AUTHORS", "chess-eco_pos.txt", "opening_name_fen.txt", "online_game.txt", "voices-example.ini"}
DIRS = {"dgt", "eboard", "uci", "web", "talker", "manual", "relay"}
VOICE_DIRS = {"de/gust", "de/christina", "en/christina", "en/beeper"}
OUT = Path(__file__).resolve().parents[1] / "app/src/main/assets/picochess-core.payload"

def android_display_patch(name, data):
    """Mirror the actual WebVr pair and cache only a successfully loaded engine's label."""
    if name == "mainloop.py":
        changes = [(
            b"            self.state.engine_text = self.state.dgtmenu.get_current_engine_name()",
            b"            # ENGINE_READY may still be queued on the DGT consumer.\n"
            b"            if not engine_fallback:\n"
            b'                self.state.engine_text = event.eng.get("text") or event.eng_text',
        ), (
            # Interim fix for issue #700, until the shared core has its own.
            b"                        game_copy = self.state.game.copy()\n"
            b"                        game_copy.push(event.move)\n"
            b"                        self._prepare_engine_move(\n"
            b"                            game_copy,\n"
            b"                            event.move,\n",
            b"                        announced_game = self.state.game\n"
            b"                        announced_key = (self.state.game_generation, announced_game.fen(), event.move)\n"
            b"                        game_copy = self.state.game.copy()\n"
            b"                        game_copy.push(event.move)\n"
            b"                        self._prepare_engine_move(\n"
            b"                            game_copy,\n"
            b"                            event.move,\n",
        ), (
            b"                            await asyncio.sleep(0.5)\n"
            b"                            # Push the move and sync variant boards (e.g. 3check counter)\n",
            b"                            await asyncio.sleep(0.5)\n"
            b"                            # New Game, take-back, set position or an engine change may have\n"
            b"                            # run while the move was only announced. Never push it onto\n"
            b"                            # another position; the interrupting event owns the state now.\n"
            b"                            if self.state.game is not announced_game or announced_key != (\n"
            b"                                self.state.game_generation,\n"
            b"                                self.state.game.fen(),\n"
            b"                                self.state.done_move,\n"
            b"                            ):\n"
            b"                                logger.info(\"engine move [%s] became stale before execution\", event.move)\n"
            b"                                return\n"
            b"                            # Push the move and sync variant boards (e.g. 3check counter)\n",
        )]
    elif name == "server.py":
        publish = b'        self.shared["android_web_clock"] = (self.l_time, self.r_time)\n'
        # Publish even while a temporary move or text hides the numeric clock.
        changes = []
        for marker in (b"        self.l_time = time_left\n        self.r_time = time_right\n",
                       b"            self.r_time = time_right\n"):
            changes.append((marker, marker + publish))
    else:
        raise ValueError(name)
    for old, new in changes:
        if data.count(old) != 1:
            raise ValueError(f"Review Android clock adapter for changed {name}: {old!r}")
        data = data.replace(old, new)
    return data


def git(repo, *a):
    return subprocess.check_output(["git", "-C", str(repo), *a])

def official_archive(repo, commit, kind, filename, local_archive=None):
    """Use the exact asset and checksum in this upstream revision's installer."""
    installer = git(repo, "show", f"{commit}:install-books-games.sh").decode()
    var = kind.upper()
    url = re.search(r'^'+var+r'_URL="(https://github\.com/JohanSjoblom/picochess/releases/download/[\w.-]+)/\$\{'+var+r'_ARCHIVE\}"$', installer, re.M)
    name = re.search(r'^'+var+r'_ARCHIVE="('+re.escape(filename)+r')"$', installer, re.M)
    sha = re.search(r'^'+var+r'_SHA256="([a-f0-9]{64})"$', installer, re.M)
    if not all((url, name, sha)):
        raise ValueError("Upstream resource package definition changed; review before building")
    url = url[1] + "/" + name[1]
    expected = sha[1]
    cache = Path.home() / "Library/Caches/PicoChess-Android" / (expected + "-" + filename)

    def valid(path):
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == expected

    if local_archive is not None:
        if not valid(local_archive):
            raise ValueError("Local archive does not match the upstream installer checksum")
        archive = local_archive
    else:
        archive = cache
        if not valid(cache):
            cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as download:
                temp = Path(download.name)
                try:
                    with urlopen(url, timeout=60) as source:
                        total = 0
                        while chunk := source.read(1024 * 1024):
                            total += len(chunk)
                            if total > 128 * 1024 * 1024:
                                raise ValueError("Upstream resource archive exceeds expected size")
                            download.write(chunk)
                    download.flush()
                    if not valid(temp):
                        raise ValueError("Downloaded resource archive does not match upstream installer checksum")
                    temp.replace(cache)
                finally:
                    temp.unlink(missing_ok=True)
    return archive, f"{url}\nsha256 {expected}\n"


def official_books(repo, commit, local_archive=None):
    archive, provenance = official_archive(repo, commit, "books", "books.tar.gz", local_archive)
    pack = {}
    total = 0
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            path = Path(member.name)
            if member.isdir() and path == Path("."):
                continue
            if (not member.isfile() or len(path.parts) != 1
                    or not re.fullmatch(r"[a-zA-Z0-9_-]+\.bin|books\.ini", path.name)
                    or path.name in pack):
                raise ValueError(f"Unexpected member in official book package: {member.name}")
            total += member.size
            if total > 180_000_000:
                raise ValueError("The opening-book payload is too large")
            pack[path.name] = source.extractfile(member).read()
    names = set(re.findall(r"^\[([^\[\]\n]+)\]\s*$", pack["books.ini"].decode("utf-8-sig"), re.M))
    if names != pack.keys() - {"books.ini"} or pack.get("a-nobook.bin") != b"" or len(names) < 2:
        raise ValueError("Official book catalogue and files differ")
    if any(not body or len(body) % 16 for name, body in pack.items() if name.endswith(".bin") and name != "a-nobook.bin"):
        raise ValueError("Incomplete official Polyglot book")
    return pack, provenance

def official_games(repo, commit, local_archive=None):
    archive, provenance = official_archive(repo, commit, "games", "gamesdb.tar.gz", local_archive)
    files = {"games.si4", "games.sg4", "games.sn4", "get_games.tcl", "wapp.tcl", "README.md",
             "json/pkgIndex.tcl", "json/json.tcl", "json/jsonc.tcl", "json/json_tcl.tcl", "json/json_write.tcl"}
    pack = {}
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            name = Path(member.name).as_posix()
            if name in files:
                if not member.isfile() or name in pack or not 0 < member.size <= 16_000_000:
                    raise ValueError(f"Unexpected member in official Games package: {name}")
                pack[name] = source.extractfile(member).read()
    if pack.keys() != files:
        raise ValueError("Official Games resources are incomplete")
    return pack, provenance


def tcl_runtime(archive):
    pack = {}
    total = 0
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            name = Path(member.name)
            if member.isdir():
                continue
            if (not member.isfile() or name.is_absolute() or ".." in name.parts
                    or not name.parts or name.parts[0] != "tcl8.6" or name.as_posix() in pack):
                raise ValueError(f"Unexpected Tcl member: {member.name}")
            total += member.size
            if total > 12_000_000:
                raise ValueError("Tcl library too large")
            pack[name.as_posix()] = source.extractfile(member).read()
    if "tcl8.6/init.tcl" not in pack:
        raise ValueError("Tcl init script missing")
    return pack


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--commit", default=PIN)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--resource-dir", type=Path, help="Optional installed ObookSrv resource, never user PGNs/config")
    parser.add_argument("--games-archive", type=Path, help="Optional verified local official Games archive")
    parser.add_argument("--books-archive", type=Path, help="Optional local copy of the exact official archive")
    parser.add_argument("--voice-packs", type=Path, help="Optional local folder with commentators/, nicole-clips/, moves/ and narrator_text_index.json")
    parser.add_argument("--pristine-web", action="store_true", help="Skip the small Android-only WebAudio patch")
    a = parser.parse_args()
    sha = git(a.repo, "rev-parse", a.commit+"^{commit}").decode().strip()
    books, books_source = official_books(a.repo, sha, a.books_archive)
    games, games_source = official_games(a.repo, sha, a.games_archive)
    scid = OUT.parents[4] / "backend/scid-android"
    tcl = tcl_runtime(scid / "tcl8.6.tar.gz")

    files = git(a.repo, "ls-tree", "-r", "--name-only", sha, "-z").decode().split("\0")
    selected = []
    for name in files:
        p = Path(name)
        if p.parts and (p.parts[0] in DIRS or (len(p.parts) == 1 and (name in TOP_DATA or
                (p.suffix == ".py" and not name.startswith(("check-", "update-")))))):
            if name.startswith("talker/voices/") and name.count("/") >= 4:
                if "/".join(name.split("/")[2:4]) not in VOICE_DIRS:
                    continue
            selected.append(name)
    import importlib.util
    viewport_spec = importlib.util.spec_from_file_location(
        "pico_android_viewport", OUT.parents[4] / "packaging/android_viewport.py")
    viewport = importlib.util.module_from_spec(viewport_spec)
    viewport_spec.loader.exec_module(viewport)
    spec = importlib.util.spec_from_file_location(
        "pico_android_narrator", OUT.parents[4] / "packaging/android_narrator.py")
    narrator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(narrator)
    select_spec = importlib.util.spec_from_file_location(
        "pico_android_select_popup", OUT.parents[4] / "packaging/android_select_popup.py")
    select_popup = importlib.util.module_from_spec(select_spec)
    select_spec.loader.exec_module(select_popup)
    a.output.parent.mkdir(exist_ok=True, parents=True)
    candidate = a.output.with_suffix(".tmp")
    with candidate.open("wb") as physical, gzip.GzipFile(fileobj=physical, mode="wb", mtime=0) as compressed, \
         tarfile.open(fileobj=compressed, mode="w") as out:
        process = subprocess.Popen(["git", "-C", str(a.repo), "archive", sha, "--", *selected], stdout=subprocess.PIPE)
        with tarfile.open(fileobj=process.stdout, mode="r|") as inner:
            for info in inner:
                if not (info.isfile() or info.isdir()):
                    raise ValueError(f"Unexpected special entry in upstream snapshot: {info.name}")
                if info.name == "web/picoweb/static/js/app.js" and not a.pristine_web:
                    import importlib.util
                    import tempfile
                    patch_path = OUT.parents[4] / "packaging/android_web_audio.py"
                    mod = importlib.util.spec_from_file_location("pico_web_audio_patch", patch_path)
                    patcher = importlib.util.module_from_spec(mod)
                    mod.loader.exec_module(patcher)
                    with tempfile.TemporaryDirectory() as work:
                        staged = Path(work) / info.name
                        staged.parent.mkdir(parents=True)
                        staged.write_bytes(inner.extractfile(info).read())
                        patcher.patch(Path(work))
                        js = staged.read_text()
                        board_js_spec = importlib.util.spec_from_file_location(
                            "pico_board_artwork_patch", OUT.parents[4] / "packaging/android_board_clock.py")
                        board_js_patcher = importlib.util.module_from_spec(board_js_spec)
                        board_js_spec.loader.exec_module(board_js_patcher)
                        js = board_js_patcher.patch_artwork_js(js)
                        battery_hidden = "    batteryEl.hidden = false;"
                        if js.count(battery_hidden) != 1 or js.count("Math.min(Number(match[1]), 99)") != 1:
                            raise ValueError("Upstream battery display changed; review Android footer")
                        js = js.replace(battery_hidden, (
                            "    if (navigator.userAgent.includes('PicoChessAndroid/') && "
                            "(!dgtBoardConnected || !/^[0-9]+%$/.test(sysInfo.battery))) {\n"
                            "        batteryEl.hidden = true;\n        return;\n    }\n" + battery_hidden
                        )).replace("Math.min(Number(match[1]), 99)", "Math.min(Number(match[1]), "
                                   "navigator.userAgent.includes('PicoChessAndroid/') ? 100 : 99)")
                        js = js.replace("    batteryEl.title = presentation.title;",
                            "    batteryEl.title = navigator.userAgent.includes('PicoChessAndroid/') "
                            "? (document.getElementById('picoFooterDgt')?.textContent || 'E-Board') "
                            "+ ': ' + presentation.text : presentation.title;")
                        clear = "                    case 'Clear':\n                        break;"
                        clock = "                        showBackendClockText(data.msg, data.game_result);"
                        if js.count(clear) != 1 or js.count(clock) != 1:
                            raise ValueError("Upstream clock or LED messages changed; review Android position correction")
                        js = js.replace(clear, (
                            "                    case 'Clear':\n"
                            "                        // Same-square Light is a position correction, not a game move.\n"
                            "                        if (computerMoveArrow && computerMoveArrow.slice(0, 2) === computerMoveArrow.slice(2, 4)) {\n"
                            "                            clearComputerMoveArrow();\n"
                            "                            removeHighlights();\n"
                            "                        }\n"
                            "                        break;"
                        )).replace(clock, (
                            "                        if (data.position_correction) dgtClockTextEl.html(data.msg);\n"
                            "                        else showBackendClockText(data.msg, data.game_result);"
                        ))
                        endpoint = "const GAMES_SERVER_PREFIX = 'http://' + SERVER_NAME + ':7778';"
                        if js.count(endpoint) != 1:
                            raise ValueError("Upstream Games endpoint changed")
                        js = js.replace(endpoint, "const GAMES_SERVER_PREFIX = navigator.userAgent.includes('PicoChessAndroid/')"
                                        " ? '/android/games' : 'http://' + SERVER_NAME + ':7778';")
                        contents = js.encode("utf-8")
                    contents = narrator.dialogue(info.name, contents)
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name == "web/picoweb/templates/clock.html" and not a.pristine_web:
                    import importlib.util
                    patch_path = OUT.parents[4] / "packaging/android_oex_clock.py"
                    mod = importlib.util.spec_from_file_location("pico_oex_clock_patch", patch_path)
                    patcher = importlib.util.module_from_spec(mod)
                    mod.loader.exec_module(patcher)
                    text = patcher.patch(inner.extractfile(info).read().decode("utf-8"))
                    options_path = OUT.parents[4] / "advanced-profiles/android_engine_options_clock.py"
                    options_mod = importlib.util.spec_from_file_location("pico_options_clock_patch", options_path)
                    options_patcher = importlib.util.module_from_spec(options_mod)
                    options_mod.loader.exec_module(options_patcher)
                    text = options_patcher.patch(text)
                    retro_path = OUT.parents[4] / "packaging/android_retro_clock.py"
                    retro_spec = importlib.util.spec_from_file_location("pico_retro_clock_patch", retro_path)
                    retro_patcher = importlib.util.module_from_spec(retro_spec)
                    retro_spec.loader.exec_module(retro_patcher)
                    text = retro_patcher.patch(text)
                    board_path = OUT.parents[4] / "packaging/android_board_clock.py"
                    board_spec = importlib.util.spec_from_file_location("pico_board_clock_patch", board_path)
                    board_patcher = importlib.util.module_from_spec(board_spec)
                    board_spec.loader.exec_module(board_patcher)
                    text = select_popup.patch(viewport.patch_clock(board_patcher.patch(text)))
                    shortcut_path = OUT.parents[4] / "packaging/android_engine_level_shortcut.py"
                    shortcut_spec = importlib.util.spec_from_file_location("pico_engine_level_shortcut", shortcut_path)
                    shortcut_patcher = importlib.util.module_from_spec(shortcut_spec)
                    shortcut_spec.loader.exec_module(shortcut_patcher)
                    text = shortcut_patcher.patch(text)
                    contents = text.encode("utf-8")
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name == "dgt/display.py":
                    original = inner.extractfile(info).read()
                    needle = b"                await DispatchDgt.fire(message.level_text)"
                    if original.count(needle) != 1:
                        raise ValueError("Upstream engine-level display changed; review Android fallback")
                    contents = original.replace(needle, b"                if message.level_text is not None:\n                    await DispatchDgt.fire(message.level_text)")
                    for expr in (b'self.dgttranslate.text("C10_setpieces")',
                                 b'self.dgttranslate.text("C10_position_fail", message.fen_result)'):
                        original_prompt = b"            await DispatchDgt.fire(" + expr + b")"
                        if contents.count(original_prompt) != 1:
                            raise ValueError("Upstream position warning changed")
                        contents = contents.replace(original_prompt, (
                            b"            prompt = " + expr + b"\n"
                            b'            prompt.android_position_prompt = "pending"\n'
                            b"            await DispatchDgt.fire(prompt)"
                        ))
                    if not a.pristine_web:
                        translated_name = b'            engine_text = self.dgttranslate.text("K20_enginename", message.engine_name)\n'
                        board_start = (
                            b'                    logger.debug("map: New game")\n'
                            b'                    await Observable.fire(Event.NEW_GAME(pos960=pos960))\n'
                        )
                        if any(contents.count(marker) != 1 for marker in (translated_name, board_start)):
                            raise ValueError("Upstream startup clock name changed; review Android name hold")
                        contents = contents.replace(translated_name, translated_name + (
                            b'            engine_text.android_startup_engine_name = getattr(message, "android_startup_engine_name", False)\n'
                            b'            engine_text.android_physical_position_new_game = getattr(message, "android_physical_position_new_game", False)\n'
                        )).replace(board_start, (
                            b'                    logger.debug("map: New game")\n'
                            b'                    new_game = Event.NEW_GAME(pos960=pos960)\n'
                            b'                    new_game.android_physical_position_new_game = not self.have_seen_a_fen\n'
                            b'                    await Observable.fire(new_game)\n'
                        ))
                    pos_ok = b"                await DispatchDgt.fire(hint_text)\n                if message.eval_str.startswith(\"BRAIN_\"):"
                    if contents.count(pos_ok) != 1:
                        raise ValueError("Upstream correction acknowledgement changed")
                    contents = contents.replace(pos_ok, (
                        b'                if message.eval_str == "POSOK":\n'
                        b'                    hint_text.android_position_prompt = "done"\n'
                        + pos_ok
                    ))
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name in ("picotalker.py", "picotutor.py"):
                    contents = narrator.patch(info.name, inner.extractfile(info).read())
                    if info.name == "picotalker.py":
                        contents = narrator.dialogue(info.name, contents)
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name == "web/picoweb/templates/settings.html" and not a.pristine_web:
                    contents = select_popup.patch(narrator.settings_template(inner.extractfile(info).read()).decode("utf-8")).encode("utf-8")
                    contents = narrator.dialogue(info.name, contents)
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name == "mainloop.py":
                    original = narrator.patch(info.name, inner.extractfile(info).read())
                    original = android_display_patch(info.name, original)
                    needle = b"level_name=self.state.old_engine_level,"
                    if original.count(needle) != 1:
                        raise ValueError("Upstream engine-level fallback changed; review Android fallback")
                    retro_lifecycle_spec = importlib.util.spec_from_file_location(
                        "pico_retro_lifecycle_patch", OUT.parents[4] / "packaging/android_retro_lifecycle.py")
                    retro_lifecycle = importlib.util.module_from_spec(retro_lifecycle_spec)
                    retro_lifecycle_spec.loader.exec_module(retro_lifecycle)
                    contents = retro_lifecycle.patch(original.replace(
                        needle, b'level_name=self.state.old_engine_level or "",'))
                    # A retro engine queues a time-control update during
                    # startup. It must not cancel the original setup warning.
                    clock_tail = (
                        b"            text = Message.TIME_CONTROL(time_text=event.time_text, show_ok=event.show_ok, tc_init=tc_init)\n"
                        b"            await DisplayMsg.show(text)\n"
                        b"            self.state.stop_fen_timer()\n\n"
                        b"        elif isinstance(event, Event.CLOCK_TIME):"
                    )
                    if contents.count(clock_tail) != 1:
                        raise ValueError("Upstream time-control timer handling changed; review MAME startup guard")
                    keep_mame_timer = (
                        b"            if not (\n"
                        b"                self.state.set_position_ack_mame_start\n"
                        b"                and self.state.fen_timer_running\n"
                        b'                and getattr(self.state.fen_timer, "callback", None) == self._check_mame_start_board\n'
                        b"            ):\n"
                        b"                self.state.stop_fen_timer()"
                    )
                    contents = contents.replace(clock_tail, clock_tail.replace(
                        b"            self.state.stop_fen_timer()", keep_mame_timer
                    ))
                    if not a.pristine_web:
                        startup_name = (
                            b'            msg = Message.ENGINE_NAME(engine_name=self.state.engine_text)\n'
                            b'            await DisplayMsg.show(msg)\n\n'
                            b'        # board connection wait moved to wait_for_board_connection'
                        )
                        if contents.count(startup_name) != 1:
                            raise ValueError("Upstream initializer changed; review Android startup clock name")
                        contents = contents.replace(startup_name, startup_name.replace(
                            b'            await DisplayMsg.show(msg)',
                            b'            msg.android_startup_engine_name = not getattr(self, "android_provisional_engine", False)\n'
                            b'            await DisplayMsg.show(msg)',
                        ))
                        startup_name_again = (
                            b'                    await asyncio.sleep(0.7)  # give time for ABORT message\n'
                            b'                    msg = Message.ENGINE_NAME(engine_name=self.state.engine_text)\n'
                            b'                    await DisplayMsg.show(msg)\n'
                        )
                        if contents.count(startup_name_again) != 1:
                            raise ValueError("Upstream physical-board startup changed; review Android name hold")
                        contents = contents.replace(startup_name_again, startup_name_again.replace(
                            b'                    await DisplayMsg.show(msg)',
                            b'                    msg.android_physical_position_new_game = getattr(event, "android_physical_position_new_game", False)\n'
                            b'                    await DisplayMsg.show(msg)',
                        ))
                    # Carry a speech-only marker on the two original boot
                    # messages, so the async talker can distinguish them from
                    # real engine changes without guessing by clip or timing.
                    startup_setup = (
                        b"        await DisplayMsg.show(Message.ENGINE_SETUP())\n"
                        b"        if startup_ok:"
                    )
                    startup_ok = b'            await DisplayMsg.show(Message.PICOCOMMENT(picocomment="ok"))\n            await self.show_loaded_mame_capabilities()'
                    ready = b"                msg = Message.ENGINE_READY("
                    cleanup = b"            # Schedule cleanup of old objects"
                    if any(contents.count(anchor) != 1 for anchor in (startup_setup, startup_ok, ready, cleanup)):
                        raise ValueError("Upstream engine startup messages changed; review Android speech markers")
                    contents = contents.replace(startup_setup, (
                        b"        setup = Message.ENGINE_SETUP()\n"
                        b'        setup.android_provisional_engine = getattr(self, "android_provisional_engine", False)\n'
                        b"        await DisplayMsg.show(setup)\n"
                        b"        if startup_ok:"
                    )).replace(startup_ok, (
                        b'            confirmation = Message.PICOCOMMENT(picocomment="ok")\n'
                        b"            confirmation.android_provisional_engine = setup.android_provisional_engine\n"
                        b"            await DisplayMsg.show(confirmation)\n"
                        b"            await self.show_loaded_mame_capabilities()"
                    )).replace(cleanup, (
                        b'                msg.android_restore_at_start = getattr(event, "android_restore_at_start", False)\n'
                        b"            # Schedule cleanup of old objects"
                    ))
                    contents = narrator.dialogue(info.name, contents)
                    own_book_spec = importlib.util.spec_from_file_location("pico_ownbook", OUT.parents[4] / "packaging/android_ownbook.py")
                    own_book = importlib.util.module_from_spec(own_book_spec)
                    own_book_spec.loader.exec_module(own_book)
                    contents = own_book.transform(contents.decode("utf-8")).encode("utf-8")
                    own_book.test(contents.decode("utf-8"))
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                elif info.name == "server.py":
                    original = inner.extractfile(info).read()
                    original = android_display_patch(info.name, original)
                    if not a.pristine_web:
                        original = narrator.settings_data(original)
                    needle = b'    return (system_name or platform.system()) == "Linux"'
                    if original.count(needle) != 1:
                        raise ValueError("Upstream Linux-only integration guard changed; review Android adaptation")
                    contents = original.replace(needle, b'    return not os.getenv("PICOCHESS_ANDROID_LOCAL") and (system_name or platform.system()) == "Linux"')
                    if not a.pristine_web:
                        battery_limit = b'min(max(pct, 0), 99)'
                        if contents.count(battery_limit) != 1:
                            raise ValueError("Upstream battery reporting changed; review Android adaptation")
                        contents = contents.replace(battery_limit, b'min(max(pct, 0), 100)')
                        cached_clock = (
                            b'        if self.shared and "clock_text" in self.shared:\n'
                            b"            try:\n                self.write_message(\n                    {\n"
                        )
                        cached_clock_end = (
                            b'                        "menu_active": _clock_menu_active(self.shared),\n'
                            b"                    }\n                )"
                        )
                        if contents.count(cached_clock) != 1 or contents.count(cached_clock_end) != 1:
                            raise ValueError("Upstream WebSocket clock snapshot changed")
                        contents = contents.replace(cached_clock, (
                            b'        if self.shared and "clock_text" in self.shared:\n'
                            b"            try:\n                event = {\n"
                        )).replace(cached_clock_end, (
                            b'                        "menu_active": _clock_menu_active(self.shared),\n'
                            b"                    }\n"
                            b'                project = globals().get("_android_position_clock_event")\n'
                            b"                self.write_message(project(self.shared, event) if project else event)"
                        ))
                        start = b"    def display_move_on_clock(self, message):"
                        end = b"    def display_text_on_clock(self, message):"
                        if contents.count(start) != 1 or contents.count(end) != 1:
                            raise ValueError("Upstream clock move handler changed")
                        before, body = contents.split(start, 1)
                        move_body, after = body.split(end, 1)
                        send = b"        EventHandler.write_to_clients(self._clock_event(text))"
                        if move_body.count(send) != 1:
                            raise ValueError("Upstream clock move event changed")
                        move_body = move_body.replace(send,
                            b"        from html import escape\n"
                            b"        text = f'<span class=\"pico-clock-move\">{escape(text)}</span>'\n" + send)
                        contents = before + start + move_body + end + after
                    if not a.pristine_web:
                        contents = narrator.dialogue(info.name, contents)
                    info.size = len(contents)
                    out.addfile(info, io.BytesIO(contents))
                else:
                    out.addfile(info, inner.extractfile(info) if info.isfile() else None)
        if process.wait():
            raise RuntimeError("git archive failed")
        def add_bytes(name, data):
            i = tarfile.TarInfo(name)
            i.size = len(data)
            out.addfile(i, io.BytesIO(data))
        extra = {}
        move_voices = {}
        if a.voice_packs:
            for path in sorted(a.voice_packs.rglob("*")):
                name = path.relative_to(a.voice_packs).as_posix()
                if path.is_symlink() or (path.is_file() and path.suffix not in (".ogg", ".mp3", ".json")):
                    raise ValueError(f"Unexpected file in voice packs: {name}")
                if path.is_file() and name.startswith("moves/"):
                    # moves/<language>/<voice>/*.ogg are spoken move announcements.
                    _, lang, voice, clip = name.split("/")
                    if lang not in ("de", "en") or f"{lang}/{voice}" in VOICE_DIRS:
                        raise ValueError(f"Unexpected move voice: {name}")
                    move_voices.setdefault((lang, voice), []).append(clip)
                    extra[f"talker/voices/{lang}/{voice}/{clip}"] = path.read_bytes()
                elif path.is_file():
                    extra[name if name == "narrator_text_index.json" else "narrator-assets/" + name] = path.read_bytes()
        for name, body in narrator.assets(include_optional_metadata=bool(a.voice_packs)):
            add_bytes(name, extra.pop(name, body))
        for name, body in extra.items():
            add_bytes(name, body)
        add_bytes("UPSTREAM-COMMIT.txt", (sha+"\n").encode())
        original = git(a.repo, "show", f"{sha}:voices-example.ini").decode("utf-8")
        filtered = []; lang = voice = ""
        for line in original.splitlines(keepends=True):
            h = line.strip()
            if h.startswith("[["): voice = h[2:-2]
            elif h.startswith("["):
                lang, voice = h[1:-1], ""
                if lang in ("de", "en"):
                    filtered.append(line)
                    for pack_lang, name in sorted(move_voices):
                        if pack_lang == lang:
                            label = name.removesuffix("_moves").replace("_", " ").title()
                            filtered.append(f"    [[{name}]]\n        small = {label[:6]}\n        medium = {label[:8]}\n        large = {label[:11]}\n")
                continue
            if f"{lang}/{voice}" in VOICE_DIRS: filtered.append(line)
        add_bytes("talker/voices/voices.ini", "".join(filtered).encode())
        for name, data in sorted(books.items()):
            add_bytes("books/" + name, data)
        add_bytes("BOOKS-SOURCE.txt", books_source.encode())
        for name, data in sorted({**games, **tcl}.items()):
            add_bytes("gamesdb/" + name, data)
        add_bytes("gamesdb/pico_android_games.tcl", (scid / "pico-scid-worker.tcl").read_bytes())
        add_bytes("GAMES-SOURCE.txt", games_source.encode())

        if a.resource_dir:
            opening_data = a.resource_dir / "obooksrv/opening.data"
            if opening_data.is_file():
                add_bytes("obooksrv/opening.data", opening_data.read_bytes())
    candidate.replace(a.output)
    print(f"Staged {sha}: {len(selected)} tracked files, {a.output.stat().st_size:,} compressed bytes -> {a.output}")

if __name__ == "__main__":
    main()
