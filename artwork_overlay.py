"""Artwork controls for the local noeboard kiosk.

GTK runs under the system Python, outside the PicoChess event loop. The
private pipe also ties the overlay lifetime to that of its parent.
"""
import asyncio
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# Keep the button clear of the MAME speed readout, including on HD displays.
BUTTON_SIZE = 48
TOP_MARGIN = 44
RIGHT_MARGIN = 6


async def restore_xwayland_authority() -> bool:
    """Resolve the current GNOME login's Xauthority before starting SDL and GTK."""
    authority = os.getenv("XAUTHORITY")
    if not os.getenv("XDG_RUNTIME_DIR") or (authority and Path(authority).is_file()):
        return False
    try:
        process = await asyncio.create_subprocess_exec(
            "systemctl", "--user", "show-environment",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=2)
    except asyncio.TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        return False
    if process.returncode:
        return False
    # Only inherit the display credential for the same display and user.
    session = dict(line.split("=", 1) for line in os.fsdecode(output).splitlines()
                   if line.startswith(("DISPLAY=", "XAUTHORITY=", "XDG_CURRENT_DESKTOP=")))
    path = Path(session.get("XAUTHORITY", ""))
    if (session.get("DISPLAY") == os.getenv("DISPLAY") and "GNOME" in session.get("XDG_CURRENT_DESKTOP", "")
            and path.parent == Path(os.environ["XDG_RUNTIME_DIR"]) and path.is_file()):
        os.environ["XAUTHORITY"] = str(path)
        logger.info("Using the GNOME session's XWayland authority for local artwork")
        return True
    return False


def overlay_backend(preference):
    # Backend selection runs in PicoChess. The standalone GTK helper uses
    # system Python and does not need PicoChess's dependencies.
    from utilities import window_control_is_disabled

    if window_control_is_disabled(preference):
        return None
    if preference != "xdotool" and (os.getenv("WAYLAND_DISPLAY") or preference in ("ydotool", "swaymsg")):
        if shutil.which("wlrctl") and (preference != "auto" or "GNOME" not in os.getenv("XDG_CURRENT_DESKTOP", "")):
            return "wayland"
        if preference != "auto":
            return None
    # GNOME can run both the kiosk and SDL via XWayland.
    if os.getenv("DISPLAY") and shutil.which("xdotool"):
        return "x11"
    return None


async def overlay_supported(backend):
    """Check optional GTK dependencies and the display before changing MAME startup."""
    try:
        process = await asyncio.create_subprocess_exec(
            "/usr/bin/python3", str(Path(__file__).resolve()), backend, "--probe",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False
    try:
        return await asyncio.wait_for(process.wait(), timeout=3) == 0
    except asyncio.TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        return False


class ArtworkOverlay:
    def __init__(self):
        self.stdin: asyncio.StreamWriter | None = None
        self.ready_to_switch = False
        self.desktop_backend: str | None = None

    @property
    def desktop_managed(self) -> bool:
        return self.desktop_backend is not None

    def set_windowed(self, windowed):
        if self.desktop_managed and self.stdin is not None and not self.stdin.is_closing():
            self.stdin.write(b"W" if windowed else b"F")
            return True
        return False

    def show_artwork(self):
        if not self.ready_to_switch or self.stdin is None or self.stdin.is_closing():
            return False
        self.stdin.write(b"S")
        self.ready_to_switch = False  # Ignore duplicate requests until the kiosk is active again.
        return True

    async def supervise(self, state, backend, next_view):
        def enabled():
            return state.artwork_in_use and state.dgtmenu.get_engine_rdisplay()

        while True:
            while not enabled():
                await asyncio.sleep(0.5)
            try:
                process = await asyncio.create_subprocess_exec(
                    "/usr/bin/python3", str(Path(__file__).resolve()), backend,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                )
            except OSError:
                logger.exception("Could not start artwork overlay")
                return
            try:
                self.stdin = process.stdin
                if self.desktop_managed:
                    self.set_windowed(state.dgtmenu.get_engine_rwindow())
                while enabled():
                    try:
                        status = await asyncio.wait_for(process.stdout.readline(), 0.5)
                    except asyncio.TimeoutError:
                        continue
                    if not status:
                        logger.warning("Artwork overlay unavailable until the next artwork session")
                        break
                    if status == b"next-view\n":
                        if enabled():
                            next_view()
                    elif status in (b"ready\n", b"idle\n"):
                        self.ready_to_switch = status == b"ready\n"
            finally:
                self.ready_to_switch = False
                self.stdin = None
                process.stdin.close()
                if process.returncode is None:
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                await process.wait()
            while enabled():
                await asyncio.sleep(1)


def run(*args):
    return subprocess.check_output(args, text=True, timeout=1, stderr=subprocess.PIPE).strip()


def web_title(title):
    return title.lower().startswith(("webserver picochess", "picochess webserver"))


def unique_targets(active, browsers, artworks):
    # Do not switch an unrelated window if several sessions are open.
    web = browsers[0] if len(browsers) == 1 else None
    mame = artworks[0] if len(artworks) == 1 else None
    return active, web, mame


class ReturnClick:
    """Require a complete primary click inside the overlay, ignoring drags into it."""

    def __init__(self):
        self.down = None
        self.armed = False

    def sample(self, inside, down):
        if not inside:
            self.armed = False
        elif self.down is False and down:
            self.armed = True
        clicked = self.armed and not down
        if not down:
            self.armed = False
        self.down = down
        return clicked


class X11Windows:
    def __init__(self):
        import gi  # type: ignore[import-not-found]
        gi.require_version("Wnck", "3.0")
        from gi.repository import Wnck  # type: ignore[import-not-found]
        self.screen = Wnck.Screen.get_default()
        self.screen.force_update()
        self.fullscreen = None
        self.last_request = None

    def targets(self):
        active = self.screen.get_active_window()
        browsers, artworks = [], []
        for win in self.screen.get_windows_stacked():
            if (win.get_class_group_name() or "").lower() == "mess":
                artworks.append(win)
            elif web_title(win.get_name() or ""):
                browsers.append(win)
        active, web, mame = unique_targets(active, browsers, artworks)
        self.apply_fullscreen(mame)
        return active, web, mame

    def apply_fullscreen(self, mame):
        if mame is None:
            self.last_request = None
        elif self.fullscreen is not None and self.last_request != (mame, self.fullscreen):
            # Leave SDL windowed so MAME never grabs the touchscreen.
            mame.set_fullscreen(self.fullscreen)
            self.last_request = (mame, self.fullscreen)

    def focus(self, win):
        run("xdotool", "windowactivate", str(win.get_xid()))

    def position(self, window, win):
        x, y, width, _ = win.get_geometry()
        scale = window.get_scale_factor()
        window.move((x + width) // scale - BUTTON_SIZE - RIGHT_MARGIN, y // scale + TOP_MARGIN)


class WaylandWindows:
    def __init__(self):
        self.fullscreen = False
        self.fullscreen_target = None

    @staticmethod
    def windows(*filters):
        for line in run("wlrctl", "toplevel", "list", *filters).splitlines():
            app, sep, title = line.partition(": ")
            if sep:
                yield app, title

    def targets(self):
        active = next(self.windows("state:active"), None)
        windows = list(self.windows())
        browsers = [w for w in windows if web_title(w[1])]
        artworks = [w for w in windows if w[0].lower() == "mess" or w[1].startswith(("MAME ", "MESS "))]
        active, web, mame = unique_targets(active, browsers, artworks)
        self.apply_fullscreen(mame)
        return active, web, mame

    def apply_fullscreen(self, mame):
        if not self.fullscreen or mame is None:
            # wlrctl can enter fullscreen. Windowed takes effect on the next launch.
            self.fullscreen_target = None
        elif self.fullscreen_target != mame:
            self.fullscreen_target = mame
            try:
                run("wlrctl", "toplevel", "fullscreen", "app_id:" + mame[0], "title:" + mame[1])
            except (OSError, subprocess.SubprocessError) as exc:
                # The overlay still works on a windowed MAME if fullscreen fails.
                error = (getattr(exc, "stderr", None) or str(exc)).strip()
                print(f"Artwork overlay could not enter Wayland fullscreen: {error}", file=sys.stderr)

    def focus(self, win):
        run("wlrctl", "toplevel", "focus", "app_id:" + win[0], "title:" + win[1])

    def position(self, window, win):
        pass  # Anchored to the output by GTK Layer Shell.


def main(backend, probe=False):
    os.environ["GDK_BACKEND"] = backend
    import gi  # type: ignore[import-not-found]
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, Gdk, GLib  # type: ignore[import-not-found]

    if Gdk.Display.get_default() is None:
        sys.exit(f"Artwork overlay cannot connect to the {backend} display. Check the desktop session environment.")

    if backend == "wayland":
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import GtkLayerShell as Layer  # type: ignore[import-not-found]
        if not Layer.is_supported():
            raise RuntimeError("Compositor lacks GTK Layer Shell support")
        windows = WaylandWindows()
        if probe:
            list(windows.windows())
            return
        window = Gtk.Window()
        Layer.init_for_window(window)
        Layer.set_layer(window, Layer.Layer.OVERLAY)
        for edge, margin in ((Layer.Edge.TOP, TOP_MARGIN), (Layer.Edge.RIGHT, RIGHT_MARGIN)):
            Layer.set_anchor(window, edge, True)
            Layer.set_margin(window, edge, margin)
    else:
        windows = X11Windows()
        if probe:
            return
        window = Gtk.Window(type=Gtk.WindowType.POPUP)
    window.set_accept_focus(False)
    window.set_name("return-window")
    visual = window.get_screen().get_rgba_visual()
    if visual:
        window.set_visual(visual)

    def artwork_button(symbol, name):
        button = Gtk.Button()
        button.set_size_request(BUTTON_SIZE, BUTTON_SIZE)
        button.set_tooltip_text(name)
        button.get_accessible().set_name(name)
        button.add(Gtk.Label(label=symbol))
        return button

    controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
    return_button = artwork_button("↩", "Return to PicoChess")
    next_button = artwork_button("→", "Next artwork view")
    for button in (return_button, next_button):
        controls.pack_start(button, False, False, 0)
    window.add(controls)
    css = Gtk.CssProvider()
    css.load_from_data(b"""
        #return-window, button { background: transparent; padding: 0; border: 0; box-shadow: none; }
        label {
            color: white; background: rgba(24,24,24,0.88);
            font: bold 28px "DejaVu Sans"; border: 2px solid #f5f5f5;
            border-radius: 10px; margin: 4px; padding: 0;
        }
        button:hover label, button:active label { background: white; color: black; }
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    controls.show_all()

    ready = False
    last_error = None

    def update(action=None):
        nonlocal ready, last_error
        try:
            active, web, mame = windows.targets()
            last_error = None
            available = bool(web and mame and active == web and action != "show")
            if available != ready:
                ready = available
                print("ready" if ready else "idle", flush=True)
            if web and mame and active == web and action == "show":
                windows.focus(mame)
            if web and mame and active == mame:
                if action == "return":
                    windows.focus(web)
                else:
                    if action == "next-view":
                        print("next-view", flush=True)
                    windows.position(window, mame)
                    window.show()
                    return True
        except (OSError, subprocess.SubprocessError) as exc:
            if ready:
                ready = False
                print("idle", flush=True)
            error = (getattr(exc, "stderr", None) or str(exc)).strip()
            if error != last_error:
                print(f"Artwork overlay: {error}", file=sys.stderr)
                last_error = error
        window.hide()
        return True

    def receive(source, condition):
        # One byte per request avoids buffering a second command in Python.
        command = os.read(source.fileno(), 1)
        if not command:
            Gtk.main_quit()
            return False
        if command in (b"W", b"F"):
            windows.fullscreen = command == b"F"
            update()
        elif command == b"S":
            update("show")
        return True

    if backend == "x11":
        # With fullscreen SDL on XWayland the pointer can be over our popup
        # with BUTTON1_MASK set but GTK receives no button-press event.
        # Sample only while mapped. Normal GTK clicks still handle touch.
        def watch_pointer(widget):
            if windows.fullscreen is not None:
                return
            pointer = widget.get_display().get_default_seat().get_pointer()
            click = ReturnClick()

            def sample():
                if not widget.get_mapped():
                    return False
                _, x, y, mask = widget.get_window().get_device_position(pointer)
                left, top = return_button.translate_coordinates(widget, 0, 0)
                inside = (
                    left <= x < left + return_button.get_allocated_width()
                    and top <= y < top + return_button.get_allocated_height()
                )
                if click.sample(inside, bool(mask & Gdk.ModifierType.BUTTON1_MASK)):
                    update("return")
                    return False
                return True

            GLib.timeout_add(25, sample)

        window.connect("map", watch_pointer)

    return_button.connect("clicked", lambda _: update("return"))
    next_button.connect("clicked", lambda _: update("next-view"))
    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, receive)
    GLib.timeout_add(350, update)
    Gtk.main()


if __name__ == "__main__":
    main(sys.argv[1], probe="--probe" in sys.argv[2:])
