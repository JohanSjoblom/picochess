# Copyright (C) 2013-2018 Jean-Francois Romang (jromang@posteo.de)
#                         Shivkumar Shivaji ()
#                         Jürgen Précour (LocutusOfPenguin@posteo.de)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

import logging
import os
import platform
import shlex
import shutil
import urllib.request
import socket
import json
import copy
import configparser
import subprocess
import asyncio
import time
import ctypes

from subprocess import Popen, PIPE

from dgt.translate import DgtTranslate
from dgt.api import Dgt, Message
from dgt.pi_clock_service import CLOCK_LOCK, CLOCK_STOPPED, open_dgtpicom
from dgt.util import game_ending_from_result

from configobj import ConfigObj, ConfigObjError, DuplicateError  # type: ignore

from typing import MutableMapping, Optional

from pathlib import Path

# picochess version
version = "4.4.2"

logger = logging.getLogger(__name__)

_WINDOW_CONTROL_BACKEND_PREFERENCE = "auto"

evt_queue: asyncio.Queue = asyncio.Queue()
dispatch_queue: asyncio.Queue = asyncio.Queue()

msgdisplay_devices: list["DisplayMsg"] = []
dgtdisplay_devices: list["DisplayDgt"] = []


class Observable(object):
    """Input devices are observable."""

    def __init__(self):
        super(Observable, self).__init__()

    @staticmethod
    async def fire(event):
        """Put an event on the Queue."""
        event_copy = copy.deepcopy(event) if event is not None else None
        await Observable._add_to_queue(event_copy)

    @staticmethod
    async def _add_to_queue(event):
        """Put an event on the Queue."""
        await evt_queue.put(event)
        #  logger.debug("added event to queue %s", event)


class DispatchDgt(object):
    """Input devices are observable."""

    def __init__(self):
        super(DispatchDgt, self).__init__()

    @staticmethod
    async def fire(dgt):
        """Put an event on the Queue."""
        await DispatchDgt._add_to_queue(copy.deepcopy(dgt))

    @staticmethod
    async def _add_to_queue(dgt):
        """Put an event on the Queue."""
        await dispatch_queue.put(dgt)
        logger.debug("added dgt to queue %s", dgt)


class DisplayMsg(object):
    """Display devices (DGT XL clock, Piface LCD, pgn file...)."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        super(DisplayMsg, self).__init__()
        self.msg_queue: asyncio.Queue[object] = asyncio.Queue()
        self.loop = loop  # everyone to use main loop
        msgdisplay_devices.append(self)

    async def add_to_queue(self, message):
        """Put an event on the Queue."""
        await self.msg_queue.put(message)

    @staticmethod
    async def show(message):
        """Send a message on each display device."""
        if isinstance(message, Message.GAME_ENDS):
            DisplayMsg._record_game_ending(message)
        for display in msgdisplay_devices:
            await display.add_to_queue(copy.deepcopy(message))
        # logger.debug("added message to %d queues %s", len(msgdisplay_devices), message)

    @staticmethod
    def _record_game_ending(message):
        """Record the game result when GAME_ENDS is sent, not when a display handles it.

        Display queues can lag behind the main loop, for example while voice or
        clock texts play. A result written from a queue could then land on a new
        game started in the meantime and make it refuse moves.
        """
        from pgn import ModeInfo  # pgn imports utilities, so import here

        ending = game_ending_from_result(message.result, message.game)
        if ending is not None:
            ModeInfo.set_game_ending(result=ending)


class DisplayDgt(object):
    """Display devices (DGT XL clock, Piface LCD, pgn file...)."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        super(DisplayDgt, self).__init__()
        self.dgt_queue: asyncio.Queue[object] = asyncio.Queue()
        self.loop = loop  # everyone to use main loop
        dgtdisplay_devices.append(self)

    async def add_to_queue(self, message):
        """Put an event on the Queue."""
        await self.dgt_queue.put(message)
        # logger.debug("added message to dgt queue %s", message)

    @staticmethod
    async def show(message):
        """Send a message on each display device."""
        for display in dgtdisplay_devices:
            await display.add_to_queue(copy.deepcopy(message))


class AsyncRepeatingTimer:
    """Call function on a given interval - Async version to replace RepeatedTimer"""

    lag_warning_seconds: float | None = None  # Enable only for event-loop diagnostics.

    def __init__(self, interval, callback, loop: asyncio.AbstractEventLoop, repeating=True, args=None, kwargs=None):
        self.interval = interval  # Interval between each execution
        self.callback = callback  # Function to be repeatedly called
        self._task = None  # Reference to the asynchronous task
        self._running = False  # Keeps track of whether the timer is running
        self._generation = 0
        self._task_generation = 0
        self.loop = loop  # run callback in callers eventloop
        self.repeating = repeating  # repeat is default, set false to run only once
        self.args = args if args is not None else []
        self.kwargs = kwargs if kwargs is not None else {}

    def is_running(self):
        """Return the running status."""
        return self._running

    async def _run(self, generation, requested, created):
        self._log_handoff("task-start", created, generation)
        first_expiry = True
        while self._running and generation == self._generation:
            threshold = self.lag_warning_seconds
            scheduled = self.loop.time() + self.interval if threshold is not None else None
            try:
                await asyncio.sleep(self.interval)
            except asyncio.CancelledError:
                # Timer cancelled during shutdown; exit quietly.
                break
            # stop() invalidates this generation immediately, even when its
            # cancellation request is still waiting in the event-loop queue.
            if not self._running or generation != self._generation:
                break
            if first_expiry and requested is not None:
                self._log_handoff("first-expiry", requested + self.interval, generation)
            first_expiry = False
            callback_name = None
            if scheduled is not None:
                actual = self.loop.time()
                if actual - scheduled >= threshold:
                    callback_name = self._callback_name()
                    logging.warning(
                        "event-loop timer late callback=%s timer=%x generation=%s "
                        "scheduled=%.3f actual=%.3f late=%.3fs interval=%.3fs",
                        callback_name,
                        id(self),
                        generation,
                        scheduled,
                        actual,
                        actual - scheduled,
                        self.interval,
                    )
            callback_is_async = asyncio.iscoroutinefunction(self.callback)
            callback_started = self.loop.time() if scheduled is not None and not callback_is_async else None
            if not self._running or generation != self._generation:
                break
            try:
                if callback_is_async:
                    await self.callback(*self.args, **self.kwargs)
                else:
                    self.callback(*self.args, **self.kwargs)  # sync callback
            except asyncio.CancelledError:
                break
            except Exception:
                logging.exception("repeating timer callback failed")
            finally:
                if callback_started is not None:
                    elapsed = self.loop.time() - callback_started
                    if elapsed >= threshold:
                        logging.warning(
                            "event-loop timer callback slow callback=%s elapsed=%.3fs",
                            callback_name or self._callback_name(),
                            elapsed,
                        )
            if not self.repeating:
                if generation == self._generation:
                    self._running = False
                break
        if self._task is asyncio.current_task():
            self._task = None

    def _log_handoff(self, stage, scheduled, generation):
        threshold = self.lag_warning_seconds
        if threshold is None or scheduled is None:
            return
        actual = time.monotonic()
        delay = actual - scheduled
        logging.log(
            logging.WARNING if delay >= threshold else logging.DEBUG,
            "event-loop timer handoff stage=%s callback=%s timer=%x generation=%s "
            "current_generation=%s scheduled=%.3f actual=%.3f delay=%.3fs",
            stage,
            self._callback_name(),
            id(self),
            generation,
            self._generation,
            scheduled,
            actual,
            delay,
        )

    def _callback_name(self):
        owner = getattr(self.callback, "__self__", None)
        name = getattr(self.callback, "__name__", type(self.callback).__name__)
        return f"{type(owner).__name__}.{name}" if owner is not None else name

    def _running_in_target_loop(self):
        try:
            return asyncio.get_running_loop() is self.loop
        except RuntimeError:
            return False

    def _start_task(self, generation, requested):
        created = time.monotonic() if requested is not None else None
        self._log_handoff("start-dispatch", requested, generation)
        if self._running and generation == self._generation:
            if self._task is not None:
                self._task.cancel()
            self._task_generation = generation
            self._task = self.loop.create_task(
                self._run(generation, requested, created),
                name=f"timer:{self._callback_name()}:{id(self):x}:{generation}",
            )

    def _stop_task(self, generation, requested):
        self._log_handoff("stop-dispatch", requested, generation)
        # A delayed stop must not cancel a more recent start of this timer.
        if self._task is not None and self._task_generation < generation:
            self._task.cancel()
            self._task = None

    def start(self):
        """Start the RepeatingTimer."""
        if not self._running:
            requested = time.monotonic() if self.lag_warning_seconds is not None else None
            self._generation += 1
            generation = self._generation
            self._running = True
            if self._running_in_target_loop():
                self._start_task(generation, requested)
            else:
                self.loop.call_soon_threadsafe(self._start_task, generation, requested)
        else:
            logging.info("repeated timer already running - strange!")

    def stop(self):
        """Stop the RepeatingTimer."""
        if self._running:
            requested = time.monotonic() if self.lag_warning_seconds is not None else None
            self._running = False
            self._generation += 1
            generation = self._generation
            if self._running_in_target_loop():
                self._stop_task(generation, requested)
            else:
                self.loop.call_soon_threadsafe(self._stop_task, generation, requested)
        else:
            logging.debug("repeated timer already stopped - strange!")


def get_opening_books():
    """Build an opening book lib."""
    config = configparser.ConfigParser()
    config.optionxform = str
    program_path = os.path.dirname(os.path.realpath(__file__)) + os.sep
    book_path = program_path + "books"
    config.read(book_path + os.sep + "books.ini")

    library = []
    for section in config.sections():
        text = Dgt.DISPLAY_TEXT(
            web_text=config[section]["large"],
            large_text=config[section]["large"],
            medium_text=config[section]["medium"],
            small_text=config[section]["small"],
            wait=True,
            beep=False,
            maxtime=0,
            devs={"ser", "i2c", "web"},
        )
        library.append({"file": "books" + os.sep + section, "text": text})
    return library


def hms_time(seconds: int):
    """Transfer a seconds integer to hours,mins,secs."""
    if seconds < 0:
        logging.warning("negative time %i", seconds)
        return 0, 0, 0
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    return hours, mins, secs


def do_popen(command, log=True, force_en_env=False):
    """Connect via Popen and log the result."""
    if force_en_env:  # force an english environment
        force_en_env = os.environ.copy()
        force_en_env["LC_ALL"] = "C"
        stdout, stderr = Popen(command, stdout=PIPE, stderr=PIPE, env=force_en_env).communicate()
    else:
        stdout, stderr = Popen(command, stdout=PIPE, stderr=PIPE).communicate()
    if log:
        logging.debug([output.decode(encoding="UTF-8") for output in [stdout, stderr]])
    return stdout.decode(encoding="UTF-8")


def git_name():
    """Get the git execute name."""
    return "git.exe" if platform.system() == "Windows" else "git"


def get_tags():
    """Get the last 3 tags from git."""
    git = git_name()
    tags = [(tags, tags[1] + tags[-2:]) for tags in do_popen([git, "tag"], log=False).split("\n")[-4:-1]]
    return tags  # returns something like [('v0.9j', 09j'), ('v0.9k', '09k'), ('v0.9l', '09l')]


def checkout_tag(tag):
    """Update picochess by tag from git."""
    git = git_name()
    do_popen([git, "checkout", tag])
    do_popen(["pip3", "install", "-r", "requirements.txt"])


def update_pico_engines() -> bool:
    """Schedule an unattended large install only after checking the runtime."""
    if platform.system() != "Linux":
        logger.warning("engine updates are supported only on Linux")
        return False

    repo = Path("/opt/picochess")
    try:
        # The boot service has no terminal, even when PicoChess was started in one.
        selection = subprocess.run(
            ["/bin/sh", str(repo / "install-engines.sh"), "--select-only", "large"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
        )
        if selection.stdout.strip() != "large":
            logger.error("Unexpected unattended engine selection: %s", selection.stdout)
            return False
        subprocess.run(["/bin/sh", str(repo / "move-engines-to-backup.sh")],
                       check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        logger.error("Engine update cancelled: %s", error.stderr or error)
        return False
    except OSError:
        logger.exception("Could not prepare engine update")
        return False

    if update_pico_v4(reason="engines"):
        return True
    # The backup has already moved the live directories. No boot job will restore them.
    try:
        subprocess.run(["/bin/sh", str(repo / "restore-engines-from-backup.sh")], check=True)
    except (OSError, subprocess.CalledProcessError):
        logger.exception("Could not restore engines after failing to schedule the update")
    return False


def update_pico_v4(reason: Optional[str] = None) -> bool:
    """Use picochess-update.service on the next boot."""
    if platform.system() != "Linux":
        logging.warning("PicoChess updates are supported only on Linux")
        return False
    # Path to the update trigger flag
    flag_path = Path.home() / "run_picochess_update.flag"
    flag_reason = reason if reason else "pico"

    # Create the flag file if it doesn't exist
    try:
        flag_path.write_text(flag_reason, encoding="utf-8")
        logger.info("Update flag '%s' created. Will run on next boot.", flag_reason)
        return True
    except OSError:
        logger.exception("Failed to create update flag. Cannot update picochess on next boot.")
        return False


def update_picochess_now(web_port: int | None = None):
    """Run install-picochess.sh twice in the background, then restart PicoChess.

    The install script must be run twice: the first pass may update the script
    itself; the second pass uses the updated version to update the application code.
    After both passes, PicoChess is restarted via systemctl (no full reboot
    required). The kiosk supervisor closes and relaunches its own Chromium process
    across the service restart. A narrow fallback closes legacy unsupervised
    kiosks immediately before the restart.
    """
    if platform.system() != "Linux":
        logging.warning("immediate PicoChess updates are supported only on Linux")
        return

    from legacy_kiosk import configured_kiosk_port

    # Capture the current endpoint before the installer can replace its config.
    kiosk_port = int(web_port if web_port is not None else (configured_kiosk_port() or 0))
    script = "/opt/picochess/install-picochess.sh"
    logfile = "/var/log/picochess-update.log"
    cmd = (
        # Keep the helper across the install: the update may switch to a branch
        # that does not yet contain legacy_kiosk.py.
        "legacy_kiosk_helper=$(mktemp /tmp/picochess-legacy-kiosk.XXXXXX.py) && "
        'cp /opt/picochess/legacy_kiosk.py "$legacy_kiosk_helper" ; '
        f"echo \"$(date): Update pass 1/2...\" >> '{logfile}' 2>&1 && "
        f"sh '{script}' pico noengines >> '{logfile}' 2>&1 && "
        f"echo \"$(date): Update pass 2/2...\" >> '{logfile}' 2>&1 && "
        f"sh '{script}' pico noengines >> '{logfile}' 2>&1 ; "
        f"echo \"$(date): Restarting PicoChess...\" >> '{logfile}' 2>&1 ; "
        f'python3 "$legacy_kiosk_helper" --web-port {kiosk_port} ; '
        'rm -f "$legacy_kiosk_helper" ; '
        f"systemctl restart picochess"
    )
    try:
        subprocess.Popen(
            ["sudo", "sh", "-c", cmd],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("PicoChess update started in background (2-pass install + service restart).")
    except Exception as exc:
        logger.error("Failed to start PicoChess update: %s", exc)


async def update_picochess(dgtpi: bool, auto_reboot: bool, dgttranslate: DgtTranslate):
    """Update picochess from git."""
    git = git_name()

    branch = do_popen([git, "rev-parse", "--abbrev-ref", "HEAD"], log=False).rstrip()
    if branch == "master":
        # Fetch remote repo
        do_popen([git, "remote", "update"])
        # Check if update is needed - need to make sure, we get english answers
        output = do_popen([git, "status", "-uno"], force_en_env=True)
        if "up-to-date" not in output and "Your branch is ahead of" not in output:
            await DispatchDgt.fire(dgttranslate.text("Y25_update"))
            # Update
            logging.debug("updating picochess")
            do_popen([git, "pull", "origin", branch])
            do_popen(["pip3", "install", "-r", "requirements.txt"])
            if auto_reboot:
                reboot(dgtpi, dev="web")
        else:
            logging.debug("no update available")
    else:
        logging.warning("wrong branch %s", branch)


def shutdown(dgtpi: bool, dev: str):
    """Shutdown picochess."""
    logging.debug("shutting down system requested by (%s)", dev)

    system_name = platform.system()
    if system_name == "Windows":
        os.system("shutdown /s")
    elif system_name != "Linux":
        logging.warning("system shutdown is not supported on %s", system_name)
    elif dgtpi:
        shutdown_dgtpi()
        os.system("sudo shutdown -h now")
    else:
        os.system("sudo shutdown -h now")


PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4


def drop_inherited_capabilities():
    """Keep the capabilities picochess.service grants for this process only.

    AmbientCapabilities would otherwise pass CAP_NET_BIND_SERVICE on to every
    engine and script PicoChess starts. Clearing the ambient set leaves this
    process's own capabilities in place.
    """
    if platform.system() != "Linux":
        return
    try:
        ctypes.CDLL(None, use_errno=True).prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0)
    except (OSError, AttributeError) as e:
        logging.debug("could not clear ambient capabilities: %s", e)


def shutdown_dgtpi():
    """Shutdown and close communication to DGTPI, clearing the clock screen.

    Blocks for up to several clock-service timeouts: call it off the event loop.
    """
    logging.debug("shutting down dgtpi system")
    try:
        com = open_dgtpicom()
        with CLOCK_LOCK:  # keep the clock driver's polling out of this sequence
            # Init and configure
            if com.init() < 0:
                logging.debug("dgtpicom_init failed in shutdown")
            if com.configure() < 0:
                logging.debug("dgtpicom_configure may have failed in shutdown")

            time.sleep(0.2)  # allow clock to settle
            max_retries = 3
            for attempt in range(max_retries):
                result = com.off(1)
                if result == 0:
                    logging.debug("dgtpicom succesfully closed on attempt %d", attempt + 1)
                    break
                else:
                    logging.debug("dgtpicom_off attempt %d failed with return code %s", attempt + 1, result)
                time.sleep(0.2)
            com.stop()
            # Still holding the lock: the clock driver makes no call after stop.
            CLOCK_STOPPED.set()
            time.sleep(0.2)
    except Exception as e:
        logging.error("Exception during shutdown_dgtpi: %s", e)


def exit_pico(dgtpi: bool, dev: str):
    """exit picochess."""
    logging.debug("exit picochess requested by (%s)", dev)

    system_name = platform.system()
    if system_name == "Windows":
        logging.info("no host exit command configured for Windows")
    elif system_name != "Linux":
        logging.info("no host exit command configured for %s", system_name)
    elif dgtpi:
        shutdown_dgtpi()
        os.system("sudo systemctl stop dgtpi")
    # The kiosk launcher owns and closes only the Chromium process it started.
    # No browser should be stopped here because PicoChess may not be in kiosk mode.


def reboot(dgtpi: bool, dev: str):
    """Reboot picochess."""
    logging.debug("rebooting system requested by (%s)", dev)

    system_name = platform.system()
    if system_name == "Windows":
        os.system("shutdown /r")
    elif system_name != "Linux":
        logging.warning("system reboot is not supported on %s", system_name)
    elif dgtpi:
        os.system("sudo reboot")
    else:
        os.system("sudo reboot")


def _get_internal_ip() -> Optional[str]:
    # Connecting a UDP socket sends nothing; it only selects the route and the local address.
    # The "ip" command does not work everywhere: Android denies it to apps.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def get_internal_ip() -> Optional[str]:
    """Return the current internal IPv4 address, if available."""
    return _get_internal_ip()


def get_location():
    """Return the location of the user and the external and internal ip adr."""
    # TODO: The internal IP lookup uses a route to 8.8.8.8. Consider switching
    # to `ip -4 addr show` (e.g., wlan0/eth0) for offline-friendly IP display.
    if int_ip := get_internal_ip():
        for attempt in (1, 2):  # the first request can time out while the system is still busy starting
            try:
                with urllib.request.urlopen("https://ipv4.geojs.io/v1/ip/geo.json", timeout=4) as response:
                    j = json.loads(response.read().decode())

                country_name = j.get("country", "")
                country_code = j.get("country_code", "")
                city = j.get("city", "")
                ext_ip = j.get("ip", None)

                return f"{city}, {country_name} {country_code}", ext_ip, int_ip
            except Exception as exc:
                logging.warning("location lookup failed (attempt %d of 2): %r", attempt, exc)
    return "?", None, None


# picochess.service restarts PicoChess when it exits with this status (RestartForceExitStatus).
RESTART_EXIT_STATUS = 75

# Each saved eboard choice gets a number. A choice that a later one replaced while
# systemctl answered must not restart PicoChess.
_eboard_selection = 0


def new_eboard_selection() -> int:
    global _eboard_selection
    _eboard_selection += 1
    return _eboard_selection


def is_latest_eboard_selection(selection: int) -> bool:
    return selection == _eboard_selection


async def eboard_change_requires_manual_restart(dgtpi: bool) -> bool:
    """Return True when PicoChess cannot restart itself to use a new eboard type."""
    system_name = platform.system()
    if system_name != "Linux":
        # Desktop launchers own the PicoChess process on Windows and macOS.
        return True
    if dgtpi:
        return False  # the DGT Pi reboots instead
    try:
        process = await asyncio.create_subprocess_exec(
            "systemctl",
            "show",
            "picochess",
            "--property=MainPID,RestartForceExitStatus",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=5)
    except (OSError, asyncio.TimeoutError) as exc:
        logging.warning("Cannot query picochess.service: %s", exc)
        return True
    service = dict(line.split("=", 1) for line in stdout.decode(errors="replace").splitlines() if "=" in line)
    if service.get("MainPID") != str(os.getpid()):
        logging.info("PicoChess was not started by picochess.service; the new eboard applies at the next start")
        return True
    if str(RESTART_EXIT_STATUS) not in service.get("RestartForceExitStatus", "").split():
        logging.info("picochess.service is from an older installation; the new eboard applies at the next start")
        return True
    return False


def write_picochess_ini(key: str, value) -> bool:
    """Update picochess.ini config file with key/value."""
    try:
        config = ConfigObj(os.path.join(os.path.dirname(__file__), "picochess.ini"), default_encoding="utf8")
        config[key] = value
        config.write()
    except (ConfigObjError, DuplicateError) as conf_exc:
        logging.exception(conf_exc)
        return False
    return True


def set_window_control_backend_preference(backend: str) -> None:
    global _WINDOW_CONTROL_BACKEND_PREFERENCE
    _WINDOW_CONTROL_BACKEND_PREFERENCE = (backend or "auto").strip().lower()


def get_window_control_backend_preference() -> str:
    return _WINDOW_CONTROL_BACKEND_PREFERENCE


def window_control_is_disabled(preference: str) -> bool:
    return preference.strip().lower() in {"none", "off", "disabled"}


def is_wayland_session() -> bool:
    preferred_backend = get_window_control_backend_preference()
    if preferred_backend in {"ydotool", "sway", "swaymsg"}:
        return True
    if preferred_backend == "xdotool":
        return False
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


# Window class (X11) and app_id (Wayland) of the MAME window: the binary in
# engines/mame_emulation is "mess".
_MAME_APP_ID = "mess"


def _after_mame_focus(focus_cmd: str, keys_cmd: str) -> str:
    """Send keys_cmd only once focus_cmd has brought MAME to the front.

    If focusing fails, the keys would go to whatever window has focus (the
    kiosk gets Alt+Enter), so the shell stops with a nonzero exit and a
    message on stderr for the caller to log.
    """
    return (
        f"{{ {focus_cmd}; }} || {{ echo 'could not focus the MAME window' >&2; exit 1; }}; "
        f"sleep 0.3; {keys_cmd}"
    )


# Alt+Enter is MAME's own fullscreen toggle (F11 only shows its FPS readout).
# MAME polls the keyboard once per frame and misses an instantaneous chord, so
# each key is held for a moment.
_WINDOW_COMMANDS = {
    "switch_window": "xdotool keydown alt key Tab; sleep 0.2; xdotool keyup alt",
    "switch_window_toggle_fullscreen": _after_mame_focus(
        f"xdotool search --class {_MAME_APP_ID} windowactivate",
        "xdotool keydown alt; sleep 0.1; xdotool keydown Return; sleep 0.15; "
        "xdotool keyup Return; sleep 0.1; xdotool keyup alt",
    ),
}


_WAYLAND_SWAY_COMMANDS = {
    "switch_window": "swaymsg --quiet focus next",
    "switch_window_toggle_fullscreen": ("swaymsg --quiet focus next; sleep 0.2; swaymsg --quiet fullscreen toggle"),
}


def _get_ydotool_prefix() -> str:
    ydotool_socket = os.environ.get("YDOTOOL_SOCKET", "").strip()
    if ydotool_socket:
        return f"YDOTOOL_SOCKET={shlex.quote(ydotool_socket)} ydotool"
    return "ydotool"


def _get_wayland_ydotool_commands() -> dict[str, str]:
    # evdev keycodes used by ydotool key injection.
    ydotool_prefix = _get_ydotool_prefix()
    # Keep Alt pressed briefly after releasing Tab.  labwc may miss an
    # instantaneous chord, while this mirrors the proven X11 timing above.
    ydotool_alt_tab = f"{ydotool_prefix} key 56:1 15:1 15:0; " f"sleep 0.2; {ydotool_prefix} key 56:0"
    # Alt+Enter with each key held, see _WINDOW_COMMANDS.
    ydotool_alt_enter = (
        f"{ydotool_prefix} key 56:1; sleep 0.1; {ydotool_prefix} key 28:1; sleep 0.15; "
        f"{ydotool_prefix} key 28:0; sleep 0.1; {ydotool_prefix} key 56:0"
    )
    if shutil.which("wlrctl"):
        # Bring the MAME window to the front by name: Alt+Tab would send it
        # behind the kiosk when it is already in front.
        focus_mame = f"wlrctl toplevel focus app_id:{_MAME_APP_ID}"
    else:
        # Same Alt+Tab, but a failed press must not be hidden by the Alt
        # release that follows it: Alt is still released, and the step fails
        # if either call failed.
        focus_mame = (
            f"{ydotool_prefix} key 56:1 15:1 15:0; alt_tab_status=$?; "
            f'sleep 0.2; {ydotool_prefix} key 56:0 && [ "$alt_tab_status" -eq 0 ]'
        )
    return {
        "switch_window": ydotool_alt_tab,
        "switch_window_toggle_fullscreen": _after_mame_focus(focus_mame, ydotool_alt_enter),
    }


def _choose_wayland_backend() -> Optional[str]:
    """Pick the best available Wayland window-control backend."""
    requested_backend = get_window_control_backend_preference()
    if requested_backend in {"", "auto"}:
        requested_backend = os.environ.get("PICOCHESS_WAYLAND_WINDOW_BACKEND", "").strip().lower()
    session_desktop = os.environ.get("XDG_SESSION_DESKTOP", "").lower()
    current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()

    if window_control_is_disabled(requested_backend):
        return None

    if requested_backend in {"sway", "swaymsg"}:
        if shutil.which("swaymsg"):
            return "swaymsg"
        logger.warning("PICOCHESS_WAYLAND_WINDOW_BACKEND=swaymsg but swaymsg is not available")
        return None

    if requested_backend == "ydotool":
        if shutil.which("ydotool"):
            return "ydotool"
        logger.warning("PICOCHESS_WAYLAND_WINDOW_BACKEND=ydotool but ydotool is not available")
        return None

    if shutil.which("swaymsg") and (
        os.environ.get("SWAYSOCK") or "sway" in session_desktop or "sway" in current_desktop
    ):
        return "swaymsg"

    if shutil.which("ydotool"):
        return "ydotool"

    return None


def _get_wayland_window_command(action: str) -> Optional[str]:
    """Resolve a window action command for Wayland sessions."""
    backend = _choose_wayland_backend()
    if backend == "swaymsg":
        cmd = _WAYLAND_SWAY_COMMANDS.get(action)
    elif backend == "ydotool":
        cmd = _get_wayland_ydotool_commands().get(action)
    else:
        logger.warning("Wayland window backend unavailable for action '%s' (looked for swaymsg/ydotool)", action)
        return None

    if cmd is None:
        logger.warning("Unknown window action '%s' for Wayland backend '%s'", action, backend)
    else:
        logger.debug("Wayland window action '%s' via backend '%s'", action, backend)
    return cmd


def get_window_command(action: str) -> Optional[str]:
    preferred_backend = get_window_control_backend_preference()
    if window_control_is_disabled(preferred_backend):
        logger.info("Window control disabled; skipping action '%s'", action)
        return None
    if preferred_backend == "xdotool":
        cmd = _WINDOW_COMMANDS.get(action)
        if cmd is None:
            logger.warning("Unknown window action '%s' for X11 backend", action)
        return cmd
    if is_wayland_session():
        return _get_wayland_window_command(action)
    cmd = _WINDOW_COMMANDS.get(action)
    if cmd is None:
        logger.warning("Unknown window action '%s'", action)
    return cmd


def get_engine_mame_par(engine_rspeed: float, engine_rsound=False, engine_rwindow: Optional[bool] = None) -> str:
    if engine_rspeed < 0.01:
        engine_mame_par = "-nothrottle"
    else:
        engine_mame_par = "-speed " + str(engine_rspeed)
    if not engine_rsound:
        engine_mame_par = engine_mame_par + " -sound none"
    if engine_rwindow is True:
        engine_mame_par = engine_mame_par + " -window"
    elif engine_rwindow is False:
        engine_mame_par = engine_mame_par + " -nowindow"
    return engine_mame_par


# Game pgn header keys we want to keep and ensure
important_header_keys = {"Event", "Site", "Date", "Round", "White", "Black", "WhiteElo", "BlackElo", "Result"}


def keep_essential_headers(headers: dict) -> dict:
    """Return a cleaned dict with only the standard PGN headers to keep."""
    return {k: v for k, v in headers.items() if k in important_header_keys}


def ensure_important_headers(headers: MutableMapping[str, str]) -> None:
    """Ensure standard PGN headers exist, filling headers dict with '?' if missing"""
    for key in important_header_keys:
        if key not in headers:
            headers[key] = "?"
