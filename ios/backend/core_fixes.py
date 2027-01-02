"""Interim fixes for the shared PicoChess core, applied to the packed copy only.

#701: after an engine change, New Game showed the name of the previous engine.
#700: a computer move that was only announced was still played into the new
      position after New Game, a take-back or an engine change.
MM V: a transport may ask for a longer, bounded forced-move reply time.
#706: node limits from the menu reach the engine.
#707: no engine analysis on the old position during the engine turn.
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

# Johan's open pull requests #706 and #707: keep applying them until the core has them.
NODE_MENU = (
    (
        """\
            choices=range(0, 99),
            help="search nodes per move for the engine""",
        """\
            choices=range(0, 501),
            help="search nodes per move for the engine""",
    ),
)
NODE_LIMIT = (
    (
        """\
            if "node" in time_dict and int(time_dict["node"]) > 0:
                limit.nodes = int(time_dict["node"])
""",
        """\
            if "nodes" in time_dict and int(time_dict["nodes"]) > 0:
                limit.nodes = int(time_dict["nodes"]) * 1000
            elif "node" in time_dict and int(time_dict["node"]) > 0:
                limit.nodes = int(time_dict["node"])
""",
    ),
)
STALE_ANALYSIS = (
    (
        """\
        engine_thinking = bool(self.engine and self.engine.is_thinking())
        # reverse the first if in analyse(), meaning: it does not use tutor analysis
        result = not (
            self.is_coach_analyser()
            and self._require_picotutor().can_use_coach_analyser()
        )
        # skip engine analyser when engine is thinking about its move
        # (engine play will get info from PlayingContinuousAnalyser instead)
        result = result and not (self.eng_plays() and not self.state.is_user_turn() and engine_thinking)
""",
        """\
        # reverse the first if in analyse(), meaning: it does not use tutor analysis
        result = not (
            self.is_coach_analyser()
            and self._require_picotutor().can_use_coach_analyser()
        )
        # Skip engine analyser on the engine turn: PlayingContinuousAnalysis owns it.
        # Do not ask is_thinking() here. It is already False when the search is done
        # but BEST_MOVE has not updated the board yet, so the position is still stale.
        result = result and not (self.eng_plays() and not self.state.is_user_turn())
""",
    ),
)

FIXES = {
    "mainloop.py": (ENGINE_NAME, ANNOUNCED_MOVE, STALE_MOVE, *STALE_ANALYSIS),
    "uci/engine.py": (*FORCED_REPLY, *NODE_LIMIT),
    "configuration.py": NODE_MENU,
    "web/picoweb/static/js/app.js": LOCAL_GESTURE,
}


def patch_core(name, text):
    for old, new in FIXES.get(name, ()):
        matches = text.count(new)
        if matches:
            # Some replacements contain the original anchor. Ignore that
            # contained occurrence only; an independent old or second new
            # anchor signals a partial/ambiguous upstream integration.
            pos = text.index(new)
            if matches != 1 or old in text[:pos] or old in text[pos+len(new):]:
                raise ValueError(name + " ambiguous mixed/duplicate fix; review ios/backend/core_fixes.py")
            continue
        if text.count(old) != 1:
            raise ValueError(name + " changed; review ios/backend/core_fixes.py")
        text = text.replace(old, new, 1)
    return text
