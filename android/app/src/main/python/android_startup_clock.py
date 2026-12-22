"""Android only: one-shot startup name on the web clock, never a timer owner."""

from html import escape

_NAME = "android_startup_clock_name"
_USED = "android_startup_clock_used"
_DEFERRED = "android_startup_clock_deferred"


def install(server):
    from dgt.api import Message

    previous_event = server._clock_event
    position_project = server._android_position_clock_event
    clock = server.WebVr
    original_text = clock.display_text_on_clock
    original_move = clock.display_move_on_clock
    original_task = server.WebDisplay.task

    def forget(shared):
        shared.pop(_NAME, None)

    def project(shared, event):
        name = shared.get(_NAME)
        if not name:
            return event
        if any(event.get(flag) for flag in (
                "running", "game_result", "menu_active", "position_correction")):
            forget(shared)
            return event
        msg = event.get("msg")
        # Android stays close to the upstream clock markup. Other text is
        # never replaced by this feature, including warnings and Coach groups.
        if msg == "" or (isinstance(msg, str) and msg.startswith('<span class="ctime-l')):
            return {**event, "msg": escape(name)}
        return event

    def clock_event(shared, text, running=False, game_result=False):
        return project(shared, previous_event(shared, text, running, game_result))

    def cached_clock(shared, event):
        return project(shared, position_project(shared, event))

    def display_text(self, message):
        if self.get_name() in message.devs:
            initial = getattr(message, "android_startup_engine_name", False)
            ready = getattr(message, "android_physical_position_new_game", False)
            if initial or (ready and self.shared.get(_DEFERRED)):
                # One startup announcement, optionally deferred while the
                # first physical board positions itself.
                # A stale duplicate must not re-arm it after any preemption.
                if self.shared.get(_USED):
                    return True
                physical = server.ModeInfo.get_eboard_type() != server.EBoardType.NOEBOARD
                status = self.shared.get("eboard_status", {}).get("eboard")
                pending = self.shared.get("android_position_pending")
                if (physical and status != "connected") or (pending and pending()):
                    # Search/setup is already visible. Do not display behind it,
                    # and do not consume the one eligible startup announcement.
                    self.shared[_DEFERRED] = True
                    return True
                self.shared.pop(_DEFERRED, None)
                self.shared[_USED] = True
                name = (message.web_text or message.large_text or "").strip()
                if name:
                    self.shared[_NAME] = name
                    # Upstream treats web_text as HTML. Make only this label
                    # safe; retain the exact original wording before escaping.
                    message.web_text = escape(name)
            else:
                forget(self.shared)
        return original_text(self, message)

    def display_move(self, message):
        if self.get_name() in message.devs:
            forget(self.shared)
        return original_move(self, message)

    async def task(self, message):
        # Not a DGT_FEN (physical reports include intermediate lifts), not
        # COMPUTER_MOVE (merely proposed), not browser-local Explore.
        accepted = (
            isinstance(message, (Message.USER_MOVE_DONE, Message.REVIEW_MOVE_DONE))
            or (isinstance(message, Message.COMPUTER_MOVE_DONE)
                and self.shared.get("pending_computer_move") is not None)
        )
        if accepted:
            self.shared[_USED] = True
        if accepted or isinstance(message, (Message.START_NEW_GAME, Message.GAME_ENDS,
                                            Message.RESTORE_GAME, Message.ENGINE_READY)):
            forget(self.shared)
        return await original_task(self, message)

    server._clock_event = clock_event
    server._android_position_clock_event = cached_clock
    clock.display_text_on_clock = display_text
    clock.display_move_on_clock = display_move
    server.WebDisplay.task = task
