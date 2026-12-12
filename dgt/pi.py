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

import asyncio
import logging

from utilities import DisplayMsg, hms_time, AsyncRepeatingTimer
from eboard.eboard import EBoard
from dgt.api import Message
from dgt.util import ClockIcons, ClockSide
from dgt.iface import DgtIface
from dgt.board import Rev2Info
from dgt.pi_clock_service import CLOCK_LOCK, CLOCK_STOPPED, open_dgtpicom
from pgn import ModeInfo


logger = logging.getLogger(__name__)


class DgtPi(DgtIface):
    """Handle the DgtPi communication."""

    # The ctypes I2C calls may wait for clock acks; keep them off the shared loop.
    offload_sync_io = True

    def __init__(self, dgtboard: EBoard, loop: asyncio.AbstractEventLoop):
        super(DgtPi, self).__init__(dgtboard, loop)

        self.lib_lock = CLOCK_LOCK  # shared with shutdown_dgtpi()
        self.com = open_dgtpicom()

        # keep the last time to find out errorous DGT_MSG_BWTIME messages (error: current time > last time)
        self.r_time = 3600 * 10  # max value cause 10h cant be reached by clock
        self.l_time = 3600 * 10  # max value cause 10h cant be reached by clock

        self.in_settime = False  # this is true between set_clock and clock_start => use set values instead of clock
        self._startup_complete = asyncio.Event()

        self.loop.create_task(self._startup_i2c_clock())

    def _startup_call(self, call):
        """Run one startup call under the clock lock; None once shutdown has stopped the clock."""
        with self.lib_lock:
            if CLOCK_STOPPED.is_set():
                return None
            return call()

    async def _startup_i2c_clock(self):
        try:
            while True:
                res = await asyncio.to_thread(self._startup_call, self.com.init)
                if res is None:
                    return
                if res >= 0:
                    break
                logger.warning("Init() failed - Jack half connected?")
                await DisplayMsg.show(Message.DGT_JACK_CONNECTED_ERROR())
                await asyncio.sleep(0.5)  # dont flood the log
            res = await asyncio.to_thread(self._startup_call, self.com.configure)
            if res is None:
                return
            if res < 0:
                logger.warning("Configure() failed - Jack connected back?")
                await DisplayMsg.show(Message.DGT_JACK_CONNECTED_ERROR())
            if not CLOCK_STOPPED.is_set():
                await DisplayMsg.show(Message.DGT_CLOCK_VERSION(main=2, sub=2, dev="i2c", text=None))
        finally:
            self._startup_complete.set()

    async def process_incoming_clock_forever(self):
        try:
            await self._startup_complete.wait()
            times = [0] * 6
            counter = 0
            failing = False
            logger.debug("incoming_clock ready")
            while True:
                res, ack3, times = await asyncio.to_thread(self._read_clock_blocking, times)
                if CLOCK_STOPPED.is_set():
                    logger.debug("incoming_clock stopped: the clock was switched off for shutdown")
                    return
                if res > 0:
                    if ack3 == 0x01:
                        logger.debug("(i2c) clock button 0 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=0, dev="i2c"))
                    if ack3 == 0x02:
                        logger.debug("(i2c) clock button 1 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=1, dev="i2c"))
                    if ack3 == 0x04:
                        logger.debug("(i2c) clock button 2 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=2, dev="i2c"))
                    if ack3 == 0x08:
                        logger.debug("(i2c) clock button 3 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=3, dev="i2c"))
                    if ack3 == 0x10:
                        logger.debug("(i2c) clock button 4 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=4, dev="i2c"))
                    if ack3 == 0x20:
                        logger.debug("(i2c) clock button on/off pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=0x20, dev="i2c"))
                    if ack3 == 0x11:
                        logger.debug("(i2c) clock button 0+4 pressed")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=0x11, dev="i2c"))
                    if ack3 == 0x40:
                        logger.debug("(i2c) clock lever pressed > right side down")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=0x40, dev="i2c"))
                    if ack3 == -0x40:
                        logger.debug("(i2c) clock lever pressed > left side down")
                        await DisplayMsg.show(Message.DGT_BUTTON(button=-0x40, dev="i2c"))
                if res < 0 and not failing:
                    logger.warning("GetButtonMessage returned error %i", res)
                elif res >= 0 and failing:
                    logger.info("GetButtonMessage works again")
                failing = res < 0

                counter = (counter + 1) % 10
                if counter == 0:
                    if ModeInfo.get_clock_side() == "left":
                        l_hms = times[:3]
                        r_hms = times[3:]
                    else:
                        l_hms = times[3:]
                        r_hms = times[:3]
                    logger.debug("(i2c) clock new time received l:%s r:%s", l_hms, r_hms)
                    if self.in_settime:
                        logger.debug("(i2c) clock still not finished set time, sending old time")
                    else:
                        # DgtPi needs 2secs for a stopped clock to return the correct(!) time
                        # we make it easy here and just set the time from the side counting down
                        if self.side_running == ClockSide.LEFT:
                            self.l_time = l_hms[0] * 3600 + l_hms[1] * 60 + l_hms[2]
                        if self.side_running == ClockSide.RIGHT:
                            self.r_time = r_hms[0] * 3600 + r_hms[1] * 60 + r_hms[2]
                    text = Message.DGT_CLOCK_TIME(
                        time_left=self.l_time, time_right=self.r_time, connect=True, dev="i2c"
                    )
                    await DisplayMsg.show(text)
                await asyncio.sleep(0.5 if failing else 0.05)  # poll a failing clock less often
        except asyncio.CancelledError:
            logger.debug("incoming_clock cancelled")

    def _read_clock_blocking(self, last_times):
        """Read the button and time events (worker thread)."""
        with self.lib_lock:
            if CLOCK_STOPPED.is_set():
                return 0, 0, last_times
            res, button, _ = self.com.get_button_message()
            if res > 0 and button == 0x20:
                self.com.configure()  # restart the clock - cause its OFF
            times = self.com.get_time() or last_times  # keep the last time if the service is down
        return res, button, times

    def _run_configure(self):
        res = self.com.configure()
        if res < 0:
            logger.warning("Configure() also failed %i, resetting the dgtpi clock", res)
            self.com.stop()
            self.com.init()

    def _display_on_dgt_pi(self, text: str, beep=False, left_icons=ClockIcons.NONE, right_icons=ClockIcons.NONE):
        if len(text) > 11:
            logger.warning("(i2c) clock message too long [%s]", text)
        logger.debug("[%s]", text)
        with self.lib_lock:
            if CLOCK_STOPPED.is_set():
                return True  # the clock stays off after shutdown
            res = self.com.set_text(
                text, 0x03 if beep else 0x00, left_icons.value, right_icons.value
            )
            if res < 0:
                logger.warning('SetText("%s") returned error %i, running configure', text, res)
                self._run_configure()
                res = self.com.set_text(
                    text,
                    0x03 if beep else 0x00,
                    left_icons.value,
                    right_icons.value,
                )
        if res < 0:
            logger.warning("finally failed %i", res)
            return False
        else:
            return True

    def display_text_on_clock(self, message):
        """Display a text on the dgtpi."""
        text = message.large_text
        if text is None:
            text = message.medium_text
        if not self._startup_complete.is_set():
            logger.debug("(i2c) clock not ready yet - drop text %s", text)
            return False
        if self.get_name() not in message.devs:
            logger.debug("ignored %s - devs: %s", text, message.devs)
            return
        left_icons = message.ld if hasattr(message, "ld") else ClockIcons.NONE
        right_icons = message.rd if hasattr(message, "rd") else ClockIcons.NONE
        return self._display_on_dgt_pi(text, message.beep, left_icons, right_icons)

    def display_move_on_clock(self, message):
        """Display a move on the dgtpi."""
        bit_board, text = self.get_san(message)
        if Rev2Info.get_new_rev2_mode():
            text = ". " + text
        text = "{:3d}{:s}".format(bit_board.fullmove_number, text)
        if not self._startup_complete.is_set():
            logger.debug("(i2c) clock not ready yet - drop move %s", text)
            return False
        if self.get_name() not in message.devs:
            logger.debug("ignored %s - devs: %s", text, message.devs)
            return True
        left_icons = message.ld if hasattr(message, "ld") else ClockIcons.DOT
        right_icons = message.rd if hasattr(message, "rd") else ClockIcons.NONE
        return self._display_on_dgt_pi(text, message.beep, left_icons, right_icons)

    def display_time_on_clock(self, message):
        """Display the time on the dgtpi."""
        if not self._startup_complete.is_set():
            logger.debug("(i2c) clock not ready yet - drop endText")
            return False
        if self.get_name() not in message.devs:
            logger.debug("ignored endText - devs: %s", message.devs)
            return True
        if self.side_running != ClockSide.NONE or message.force:
            with self.lib_lock:
                if CLOCK_STOPPED.is_set():
                    return True
                res = self.com.end_text()
                if res < 0:
                    logger.warning("EndText() returned error %i, running configure", res)
                    self._run_configure()
                    res = self.com.end_text()
            if res < 0:
                logger.warning("finally failed %i", res)
                return False
        else:
            logger.debug("(i2c) clock isnt running - no need for endText")
        return True

    def light_squares_on_revelation(self, uci_move: str):
        """Handle this by hw.py."""
        return True

    def light_square_on_revelation(self, square: str):
        """Handle this by hw.py."""
        return True

    def clear_light_on_revelation(self):
        """Handle this by hw.py."""
        return True

    async def stop_clock(self, devs: set):
        """Stop the dgtpi."""
        await self._startup_complete.wait()
        if self.get_name() not in devs:
            logger.debug("ignored stopClock - devs: %s", devs)
            return True
        logger.debug(
            "(%s) clock sending stop time to clock l:%s r:%s",
            ",".join(devs),
            hms_time(self.l_time),
            hms_time(self.r_time),
        )
        return await asyncio.to_thread(self._resume_clock, ClockSide.NONE)

    def _resume_clock(self, side: ClockSide):
        if self.l_time >= 3600 * 10 or self.r_time >= 3600 * 10:
            logger.warning("time values not set - abort function")
            return False

        l_run = r_run = 0
        if ModeInfo.get_clock_side() == "left":
            if side == ClockSide.LEFT:
                l_run = 1
            if side == ClockSide.RIGHT:
                r_run = 1
        else:
            if side == ClockSide.LEFT:
                r_run = 1
            if side == ClockSide.RIGHT:
                l_run = 1
        with self.lib_lock:
            if CLOCK_STOPPED.is_set():
                return True
            res = self.com.run(l_run, r_run)
            if res < 0:
                logger.warning("Run() returned error %i, running configure", res)
                self._run_configure()
                res = self.com.run(l_run, r_run)
        if res < 0:
            logger.warning("finally failed %i", res)
            return False
        else:
            self.side_running = side
            return True

    async def start_clock(self, side: ClockSide, devs: set):
        """Start the dgtpi."""
        await self._startup_complete.wait()
        if self.get_name() not in devs:
            logger.debug("ignored startClock - devs: %s", devs)
            return True
        l_hms = hms_time(self.l_time)
        r_hms = hms_time(self.r_time)
        logger.debug("(%s) clock sending start time to clock l:%s r:%s", ",".join(devs), l_hms, r_hms)

        l_run = r_run = 0
        if ModeInfo.get_clock_side() == "left":
            if side == ClockSide.LEFT:
                l_run = 1
            if side == ClockSide.RIGHT:
                r_run = 1
        else:
            if side == ClockSide.LEFT:
                r_run = 1
            if side == ClockSide.RIGHT:
                l_run = 1
        res = await asyncio.to_thread(self._set_and_run, l_run, r_run, l_hms, r_hms)
        if res < 0:
            logger.warning("finally failed %i", res)
            return False
        else:
            self.side_running = side
            AsyncRepeatingTimer(
                0.9, self.out_settime, self.loop, False
            ).start()  # delay abit cause the clock needs time to update its time result
            return True

    def _set_and_run(self, l_run: int, r_run: int, l_hms, r_hms):
        """Send the times and run flags to the clock (worker thread)."""
        with self.lib_lock:
            if CLOCK_STOPPED.is_set():
                return 0
            if ModeInfo.get_clock_side() == "left":
                res = self.com.set_and_run(
                    l_run, l_hms[0], l_hms[1], l_hms[2], r_run, r_hms[0], r_hms[1], r_hms[2]
                )
            else:
                res = self.com.set_and_run(
                    l_run, r_hms[0], r_hms[1], r_hms[2], r_run, l_hms[0], l_hms[1], l_hms[2]
                )
            if res < 0:
                logger.warning("SetAndRun() returned error %i, running configure", res)
                self._run_configure()
                if ModeInfo.get_clock_side() == "left":
                    res = self.com.set_and_run(
                        l_run, l_hms[0], l_hms[1], l_hms[2], r_run, r_hms[0], r_hms[1], r_hms[2]
                    )
                else:
                    res = self.com.set_and_run(
                        l_run, r_hms[0], r_hms[1], r_hms[2], r_run, l_hms[0], l_hms[1], l_hms[2]
                    )
        return res

    def out_settime(self):
        self.in_settime = False

    def set_clock(self, time_left: int, time_right: int, devs: set):
        """Set the dgtpi."""
        if self.get_name() not in devs:
            logger.debug("ignored setClock - devs: %s", devs)
            return True

        l_hms = hms_time(time_left)
        r_hms = hms_time(time_right)
        logger.debug(
            "(%s) clock received last time from clock l:%s r:%s [ign]",
            ",".join(devs),
            hms_time(self.l_time),
            hms_time(self.r_time),
        )
        logger.debug("(%s) clock sending set time to clock l:%s r:%s [use]", ",".join(devs), l_hms, r_hms)

        self.in_settime = True
        self.l_time = time_left
        self.r_time = time_right
        return True

    def promotion_done(self, uci_move: str):
        pass

    def get_name(self):
        """Get name."""
        return "i2c"
