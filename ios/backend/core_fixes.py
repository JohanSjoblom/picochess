"""Interim fixes for the shared PicoChess core, applied to the packed copy only.

#701: after an engine change, New Game showed the name of the previous engine.
#700: a computer move that was only announced was still played into the new
      position after New Game, a take-back or an engine change.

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


def patch_mainloop(text):
    for old, new in (ENGINE_NAME, ANNOUNCED_MOVE, STALE_MOVE):
        if new in text:
            continue
        if text.count(old) != 1:
            raise ValueError("mainloop.py changed; review ios/backend/core_fixes.py")
        text = text.replace(old, new)
    return text
