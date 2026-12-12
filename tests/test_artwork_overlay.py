"""Local web artwork gestures, window selection and move isolation."""
import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import artwork_overlay
from dgt.api import Event, EventApi
from dgt.util import EBoard
from mainloop import MainLoop
from server import ChannelHandler


class TestArtworkWindows(unittest.TestCase):
    def test_desktop_fullscreen_applied_once_per_window_and_mode(self):
        windows = object.__new__(artwork_overlay.X11Windows)
        windows.fullscreen = None
        windows.last_request = None
        academy = Mock()
        windows.apply_fullscreen(academy)
        academy.set_fullscreen.assert_not_called()
        windows.fullscreen = True
        windows.apply_fullscreen(academy)
        windows.apply_fullscreen(academy)
        academy.set_fullscreen.assert_called_once_with(True)
        windows.fullscreen = False
        windows.apply_fullscreen(academy)
        academy.set_fullscreen.assert_called_with(False)
        replacement = Mock()
        windows.apply_fullscreen(replacement)
        replacement.set_fullscreen.assert_called_once_with(False)

    def test_return_requires_a_press_and_release_inside(self):
        sample = artwork_overlay.ReturnClick().sample
        self.assertFalse(sample(True, True))  # button already held when mapped
        self.assertFalse(sample(True, False))
        self.assertFalse(sample(False, True))  # drag into the button
        self.assertFalse(sample(True, True))
        self.assertFalse(sample(True, False))
        self.assertFalse(sample(True, True))  # drag away and back
        self.assertFalse(sample(False, True))
        self.assertFalse(sample(True, False))
        self.assertFalse(sample(True, True))
        self.assertFalse(sample(True, True))
        self.assertTrue(sample(True, False))
        self.assertFalse(sample(True, False))

    @patch.dict(os.environ, {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0", "XDG_CURRENT_DESKTOP": "labwc"})
    def test_backend(self):
        with patch("artwork_overlay.shutil.which", return_value="/usr/bin/tool"):
            self.assertIsNone(artwork_overlay.overlay_backend("none"))
            self.assertEqual("wayland", artwork_overlay.overlay_backend("auto"))
            self.assertEqual("x11", artwork_overlay.overlay_backend("xdotool"))
        with patch("artwork_overlay.shutil.which", side_effect=lambda name: name == "xdotool"):
            self.assertEqual("x11", artwork_overlay.overlay_backend("auto"))
            self.assertIsNone(artwork_overlay.overlay_backend("ydotool"))

    def test_wayland_targets(self):
        windows = artwork_overlay.WaylandWindows()
        web = "chromium: Webserver Picochess 4 - Chromium"
        mame = "mess: Academy - MAME"
        with patch("artwork_overlay.run", side_effect=[web, web + "\n" + mame, ""]) as run:
            active, browser, target = windows.targets()
            self.assertEqual(browser, active)
            windows.focus(target)
            run.assert_called_with("wlrctl", "toplevel", "focus", "app_id:mess", "title:Academy - MAME")
        with patch("artwork_overlay.run", side_effect=[web, "\n".join([web, mame, mame])]):
            self.assertIsNone(windows.targets()[2])

    def test_ignore_duplicate_or_unavailable_requests(self):
        overlay = artwork_overlay.ArtworkOverlay()
        self.assertFalse(overlay.show_artwork())
        pipe = overlay.pipe = Mock()
        pipe.is_closing.return_value = False
        self.assertTrue(overlay.show_artwork())
        self.assertFalse(overlay.show_artwork())
        pipe.write.assert_called_once_with(b"S")


class TestShowArtwork(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_mode_keeps_sdl_windowed_and_uses_no_keys(self):
        controller = object.__new__(MainLoop)
        menu = Mock()
        menu.get_engine_rwindow.return_value = False
        menu.get_engine_rspeed.return_value = 1.0
        controller.state = SimpleNamespace(artwork_in_use=True, dgtmenu=menu, position_checkpoint_restore_pending=False)
        controller.emulation_mode = Mock(return_value=True)
        overlay = controller.artwork_overlay = artwork_overlay.ArtworkOverlay()
        self.assertIn("-nowindow", controller.calc_engine_mame_par())
        overlay.desktop_managed = True
        self.assertIn("-window", controller.calc_engine_mame_par())
        overlay.control = Mock()
        overlay.control.is_closing.return_value = False
        with patch("mainloop.get_window_command") as keys:
            for windowed, command in [(True, b"W"), (False, b"F")]:
                await controller.process_main_events(Event.SET_RETRO_WINDOW(windowed=windowed))
                overlay.control.write.assert_called_with(command)
            keys.assert_not_called()
        controller.state.artwork_in_use = False
        self.assertIn("-nowindow", controller.calc_engine_mame_par())

    async def test_service_uses_only_matching_gnome_display_authority(self):
        with tempfile.TemporaryDirectory() as runtime, patch.dict(
            os.environ, DISPLAY=":0", XDG_RUNTIME_DIR=runtime, XAUTHORITY=runtime + "/missing"
        ):
            authority = Path(runtime) / ".mutter-Xwaylandauth.test"
            authority.touch()
            session = f"XDG_CURRENT_DESKTOP=GNOME\nXAUTHORITY={authority}\n"
            process = Mock(returncode=0, communicate=AsyncMock())
            with patch("artwork_overlay.asyncio.create_subprocess_exec", return_value=process) as start:
                process.communicate.return_value = ((session + "DISPLAY=:1\n").encode(), None)
                await artwork_overlay.restore_xwayland_authority()
                self.assertEqual(runtime + "/missing", os.environ["XAUTHORITY"])
                process.communicate.return_value = ((session + "DISPLAY=:0\n").encode(), None)
                await artwork_overlay.restore_xwayland_authority()
                self.assertEqual(str(authority), os.environ["XAUTHORITY"])
                await artwork_overlay.restore_xwayland_authority()
                self.assertEqual(2, start.await_count)

    async def test_helper_lifetime_and_focus_changes(self):
        overlay = artwork_overlay.ArtworkOverlay()
        state = SimpleNamespace(artwork_in_use=True, dgtmenu=Mock())
        process = Mock(returncode=None, stdout=asyncio.StreamReader(), wait=AsyncMock())
        process.stdin.is_closing.return_value = False

        async def wait_for_pipe(expected):
            async with asyncio.timeout(1):
                while overlay.pipe is not expected:
                    await asyncio.sleep(0.01)

        with patch("artwork_overlay.asyncio.create_subprocess_exec", return_value=process):
            task = asyncio.create_task(overlay.supervise(state, "x11"))
            try:
                process.stdout.feed_data(b"ready\n")
                await wait_for_pipe(process.stdin)
                process.stdout.feed_data(b"idle\n")
                await wait_for_pipe(None)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        process.terminate.assert_called_once()
        process.wait.assert_awaited_once()
        self.assertFalse(overlay.show_artwork())

    async def test_local_only(self):
        handler = Mock()
        handler.shared = {}
        handler.get_argument.side_effect = lambda name, default=None: {"action": "show_artwork", "next_view": "1"}.get(
            name, default
        )
        with patch("server.Observable.fire", new_callable=AsyncMock) as fire:
            handler.request.remote_ip = "192.168.1.15"
            await ChannelHandler.post(handler)
            handler.set_status.assert_called_once_with(403)
            fire.assert_not_awaited()
            handler.request.remote_ip = "::1"
            await ChannelHandler.post(handler)
            event = fire.await_args.args[0]
            self.assertEqual(EventApi.SHOW_ARTWORK, repr(event))
            self.assertTrue(event.next_view)

    async def test_king_only_advances_when_switch_available(self):
        controller = object.__new__(MainLoop)
        controller.state = SimpleNamespace(position_checkpoint_restore_pending=False)
        controller.artwork_shown = Mock(return_value=True)
        controller.artwork_overlay = Mock()
        controller.engine = Mock()
        controller.board_type = EBoard.DGT
        king = Event.SHOW_ARTWORK(next_view=True)
        await controller.process_main_events(king)
        controller.board_type = EBoard.NOEBOARD
        controller.artwork_shown.return_value = False
        await controller.process_main_events(king)
        controller.artwork_overlay.show_artwork.assert_not_called()
        controller.artwork_shown.return_value = True
        controller.artwork_overlay.show_artwork.side_effect = [False, True, True]
        await controller.process_main_events(king)
        await controller.process_main_events(Event.SHOW_ARTWORK(next_view=False))
        controller.engine.next_mame_view.assert_not_called()
        await controller.process_main_events(king)
        controller.engine.next_mame_view.assert_called_once_with()


@unittest.skipUnless(shutil.which("node"), "Node.js is required for browser JavaScript tests")
class TestArtworkGesture(unittest.TestCase):
    def test_drag_and_return(self):
        app = (Path(__file__).parents[1] / "web/picoweb/static/js/app.js").read_text(encoding="utf-8")
        gesture = app[app.index("function installArtworkGesture("):app.index("installArtworkGesture(document")]
        program = gesture + """
const assert = require('node:assert/strict');
const h = {}, info = {has_board:false, is_mame:true}, requests = [];
const window = {_picoSystemInfo:info, addEventListener:(name,fn)=>h[name]=fn};
const $ = {post:(url,params)=>requests.push([url,params.action,params.next_view])};
let local=true, live=true, webExploreMode=false, fen='start', cancelled=0;
function isLocalWebClient(){return local;}
function isLiveMoveEntryPosition(){return live;}
const piece = {role:'pawn'};
const ground = {
    getKeyAtDomPos:([x])=> x<40?'a2':'b2', getFen:()=>fen, cancelMove:()=>cancelled++,
    state:{pieces:{a2:piece},dom:{bounds:()=>({width:320})}}
};
installArtworkGesture({contains:()=>true},ground);
function drag(distance=50, end=20, time=500, during=()=>{}) {
    const e={pointerId:1,isPrimary:true,button:0,clientX:20,clientY:20,timeStamp:0};
    h.pointerdown(e);
    h.pointermove({...e,clientX:20+distance});
    during();
    h.pointerup({...e,clientX:end,timeStamp:time});
}
drag(0); drag(20); drag(50,70); drag(50,20,3100);
drag(50,20,500,()=>h.pointercancel());
drag(50,20,500,()=>fen='changed');
local=false; drag(); local=true;
live=false; drag(); live=true;
webExploreMode=true; drag(); webExploreMode=false;
info.has_board=true; drag(); info.has_board=false;
info.is_mame=false; drag(); info.is_mame=true;
assert.equal(cancelled,0);
drag(); piece.role='king'; drag();
assert.equal(cancelled,2);
assert.deepEqual(requests,[['/channel','show_artwork',0],['/channel','show_artwork',1]]);
"""
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)
