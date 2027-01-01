"""Interim fixes for the shared PicoChess core, applied to the packed copy only.

#701: after an engine change, New Game showed the name of the previous engine.
#700: a computer move that was only announced was still played into the new
      position after New Game, a take-back or an engine change.
MM V: a transport may ask for a longer, bounded forced-move reply time.
MAME: a failed switch to another MAME engine keeps the running game and clock.
      If the machine cannot replay the position, moves are refused until the
      user starts a new game or chooses another engine.
Artwork: the web client treats the app's own page as local, so the board
      gesture can open MAME artwork.

Each step does nothing when the core already contains the same fix, so this
file can be removed as soon as the shared core has its own solution. A changed
core without a matching place stops the build.
"""

ENGINE_NAME = (
    """\
            self.state.engine_text = self.state.dgtmenu.get_current_engine_name()
            self.state.dgtmenu.exit_menu()

            self.state.old_engine_level""",
    """\
            # ENGINE_READY may still be queued on the DGT consumer.
            if not engine_fallback:
                self.state.engine_text = event.eng.get("text") or event.eng_text
            self.state.dgtmenu.exit_menu()

            self.state.old_engine_level""",
)
ANNOUNCED_MOVE = (
    """\
                        game_copy = self.state.game.copy()
                        game_copy.push(event.move)
                        self._prepare_engine_move(
                            game_copy,
                            event.move,
""",
    """\
                        announced_game = self.state.game
                        announced_key = (self.state.game_generation, announced_game.fen(), event.move)
                        game_copy = self.state.game.copy()
                        game_copy.push(event.move)
                        self._prepare_engine_move(
                            game_copy,
                            event.move,
""",
)
STALE_MOVE = (
    """\
                            await asyncio.sleep(0.5)
                            # Push the move and sync variant boards (e.g. 3check counter)
""",
    """\
                            await asyncio.sleep(0.5)
                            # New Game, take-back, set position or an engine change may have
                            # run while the move was only announced. Never push it onto
                            # another position; the interrupting event owns the state now.
                            if self.state.game is not announced_game or announced_key != (
                                self.state.game_generation,
                                self.state.game.fen(),
                                self.state.done_move,
                            ):
                                logger.info("engine move [%s] became stale before execution", event.move)
                                return
                            # Push the move and sync variant boards (e.g. 3check counter)
""",
)

MAME_FALLBACK = (
    (
        '''\
        """start or stop engine analyser as needed (tutor handles this on its own)"""
        if self.engine:
''',
        '''\
        """start or stop engine analyser as needed (tutor handles this on its own)"""
        if getattr(self, "_mame_selection_recovery_blocked", False):
            return
        if self.engine:
''',
    ),
    (
        '''\
        this is executed periodically in the background_analyse_timer task"""
        checkpoint_restore_pending = self.state.position_checkpoint_restore_pending
''',
        '''\
        this is executed periodically in the background_analyse_timer task"""
        if getattr(self, "_mame_selection_recovery_blocked", False):
            return None
        checkpoint_restore_pending = self.state.position_checkpoint_restore_pending
''',
    ),
    (
        """\
            return
        if isinstance(event, (Event.NEW_DEPTH, Event.NEW_PV, Event.NEW_SCORE)):
""",
        """\
            return
        # A failed switch can restart a vintage machine that cannot replay
        # its previously played position. Keep the canonical game available
        # for Save Game and explicit engine/new-game choices; never send a
        # move to an unverified firmware board.
        if getattr(self, "_mame_selection_recovery_blocked", False):
            if isinstance(event, Event.NEW_GAME):
                self._mame_selection_recovery_blocked = False
            elif isinstance(event, (
                Event.FEN, Event.KEYBOARD_MOVE, Event.KEYBOARD_FEN, Event.BEST_MOVE,
                Event.SETUP_POSITION, Event.PAUSE_RESUME, Event.ALTERNATIVE_MOVE,
                Event.SWITCH_SIDES, Event.ENGINE_MATCH_MOVE, Event.REMOTE_MOVE,
                Event.START_SEARCH, Event.SET_INTERACTION_MODE, Event.TAKE_BACK,
                Event.READ_GAME, Event.CONTLAST, Event.RETRO_RESTART,
                Event.RESTORE_POSITION_CHECKPOINT, Event.PROMOTION, Event.OUT_OF_TIME,
            )):
                await DisplayMsg.show(Message.ENGINE_FAIL())
                return
        if isinstance(event, (Event.NEW_DEPTH, Event.NEW_PV, Event.NEW_SCORE)):
""",
    ),
    (
        """\
            was_emulation = self.emulation_mode()
            # Explicit engine selection is also an escape from pending Set Pos.
""",
        """\
            was_emulation = self.emulation_mode()
            if was_emulation:
                # The attempted replacement must not consume the old game's
                # clock while firmware/assets are being reloaded.
                await self.state.stop_clock()
            # Explicit engine selection is also an escape from pending Set Pos.
""",
    ),
    (
        """\
                    await asyncio.sleep(2)
            elif self.emulation_mode() or self.pgn_mode():
""",
        """\
                    await asyncio.sleep(2)
            elif engine_fallback and was_emulation and self.emulation_mode():
                # The selected replacement never committed. Preserve the old
                # canonical game/clock and explicitly restore its firmware
                # board when this exact machine can replay the position.
                await self.stop_search_and_clock()
                recovery_board = self.state.engine_board_copy()
                caps = self.engine.get_mame_capabilities()
                root_is_start = recovery_board.root().fen() == chess.STARTING_FEN
                replayable = (
                    (caps.edit or not recovery_board.move_stack)
                    and (root_is_start or caps.position)
                    and not self.state.done_computer_fen
                    and not self.state.done_move
                )
                self._mame_selection_recovery_blocked = not replayable
                if replayable:
                    try:
                        await self.engine.newgame(
                            recovery_board,
                            send_ucinewgame=True,
                            send_position_to_mame=True,
                        )
                    except Exception:
                        logger.exception("MAME fallback could not synchronize previous game")
                        self._mame_selection_recovery_blocked = True
                self.state.best_sent_depth.reset()
                self.state.pb_move = chess.Move.null()
                self.state.searchmoves.reset()
                if self._mame_selection_recovery_blocked:
                    logger.error("MAME fallback firmware cannot restore the preserved game; choose new game or another engine")
                await DisplayMsg.show(self.state.new_game_msg(newgame=False))
            elif self.emulation_mode() or self.pgn_mode():
""",
    ),
    (
        """\
                await self.set_picotutor_position(new_game=not self.state.game.move_stack)
            await self.engine_mode()

""",
        """\
                await self.set_picotutor_position(new_game=not self.state.game.move_stack)
            if not engine_fallback:
                self._mame_selection_recovery_blocked = False
            if not getattr(self, "_mame_selection_recovery_blocked", False):
                await self.engine_mode()

""",
    ),
    (
        """\

            if continue_pending_game:
                await self.set_wait_state(msg, start_search=False, preserve_play_mode=True)
""",
        """\

            if continue_pending_game or (engine_fallback and was_emulation and self.emulation_mode()):
                await self.set_wait_state(msg, start_search=False, preserve_play_mode=True)
""",
    ),
    (
        """\

            if self.emulation_mode():
                await self.set_emulation_tctrl()
""",
        """\

            if self.emulation_mode() and not (engine_fallback and was_emulation):
                await self.set_emulation_tctrl()
""",
    ),
)
FORCED_REPLY = (
    (
        """\
            timeout = 5.0 if self.is_mame else 2.0
        if timeout and timeout > 0:
""",
        """\
            timeout = 5.0 if self.is_mame else 2.0
            # A known transport may need bounded additional firmware/display
            # acknowledgement grace, without changing normal playing limits.
            # Ordinary MAME/native transports retain the original 5 seconds.
            if self.is_mame and self.transport is not None:
                try:
                    grace = self.transport.get_extra_info("pico_force_move_timeout")
                except (AttributeError, NotImplementedError):
                    grace = None
                if isinstance(grace, (int, float)) and 5.0 < grace <= 12.0:
                    timeout = float(grace)
        if timeout and timeout > 0:
""",
    ),
)
LOCAL_GESTURE = (
    (
        """\
        return isLocalWebClient() && info.has_board === false && info.is_mame &&
""",
        """\
        // The PWA's original UI runs in a same-origin srcdoc iframe, whose
        // location.hostname is empty despite its local browser-owned backend.
        // This is a narrow artwork-gesture exception; preserve all other
        // local/remote UI decisions and physical-board authority.
        const pwaLocalGesture = window.frameElement?.id === 'ui' &&
            typeof window.installPicoAjaxBridge === 'function' && info.rdisplay === true;
        return (isLocalWebClient() || pwaLocalGesture) && info.has_board === false && info.is_mame &&
""",
    ),
)

FIXES = {
    "mainloop.py": (ENGINE_NAME, ANNOUNCED_MOVE, STALE_MOVE, *MAME_FALLBACK),
    "uci/engine.py": FORCED_REPLY,
    "web/picoweb/static/js/app.js": LOCAL_GESTURE,
}


def patch_core(name, text):
    for old, new in FIXES.get(name, ()):
        if new in text:
            continue
        if text.count(old) != 1:
            raise ValueError(name + " changed; review ios/backend/core_fixes.py")
        text = text.replace(old, new)
    return text
