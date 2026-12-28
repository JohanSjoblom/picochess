"""Source anchors shared with the tested Mac Narrator pilot; Android routes clips to WebAudio."""

def swap(src,old,new):
    if src.count(old)!=1:
        raise ValueError(f"Unmatched anchor: {old[:120]}")
    return src.replace(old,new,1)

def tutor(s):
    s=swap(s,"    def get_opening(self) -> Tuple[str, str, str, bool]:","    def get_opening(self) -> Tuple[str, str, str, bool]:\n        key = (self.board.fen(), tuple(self.op), self.expl_start_position, self.last_inside_book_moveno)\n        if getattr(self, \"_pilot_opening_key\", None) == key:\n            return self._pilot_opening_value\n        result = self._detect_opening()\n        self._pilot_opening_key = (*key[:3], self.last_inside_book_moveno)\n        self._pilot_opening_value = result\n        return result\n\n    def _detect_opening(self) -> Tuple[str, str, str, bool]:")
    s=swap(s,"    def get_user_move_eval(self, allow_low_depth_blunder: bool = False) -> tuple:","    def get_user_move_eval(self, allow_low_depth_blunder: bool = False, *, capture_narrator=False) -> tuple:")
    s=swap(s,'        eval_string = ""\n        best_mate = 0','        self.narrator_snapshot = None\n        eval_string = ""\n        best_mate = 0')
    marker="        # remember this evaluation for later pgn generation in PgnDisplay"
    return swap(s,marker,'''        if (capture_narrator and not low_depth_blunder and self.board.peek() == current_move
                and not ({"lowerbound", "upperbound"} & (deep_info[best_pv].keys() | deep_info[current_pv].keys()))):
            from piconarrator import Snapshot, castle_wing
            self.narrator_snapshot = Snapshot(
                board_before_usermove.fen(), self.board.fen(), current_move.uci(),
                eval_string, current_score, best_deep_diff, current_mate, effective_depth,
                tuple(self.pv_user_move[self.board.turn]),
                before_score if history_in_use and before_mate == 0 else None, before_depth,
                castle_wing(board_before_usermove, self.board.turn)
                if board_before_usermove.is_castling(current_move) else None,
            )

'''+marker)

def mainloop(s):
    s=swap(s,"from picotalker import PicoTalkerDisplay","from picotalker import PicoTalkerDisplay\nfrom piconarrator import Clip, PILOT, terminal_mate_context, prefs as narrator_prefs")
    s=swap(s,"        pending_picotutor_msgs: list[tuple[Message, float | None]] = []","        pending_picotutor_msgs: list[tuple[Message | Clip, float | None]] = []")
    s=swap(s,"                            allow_low_depth_blunder=self.emulation_mode()\n","                            allow_low_depth_blunder=self.emulation_mode(),\n                            capture_narrator=narrator_prefs()[0],\n")
    s=swap(s,"                if self.state.game.fullmove_number < 1:\n                    ModeInfo.reset_opening()\n\n            #\n            # Start engine think",'''                    for watcher_msg, _ in pending_picotutor_msgs:
                        watcher_msg.narrator_auto_watcher = True
                    snapshot = getattr(picotutor, "narrator_snapshot", None) if valid else None
                    standard_start = self.state.game.root().fen() == chess.STARTING_FEN
                    pilot_early = narrator_prefs()[0] and standard_start and 1 <= self.state.game.ply() <= 24
                    opening_info = picotutor.get_opening() if valid and pilot_early else None
                    finished = self.state.game.is_game_over()
                    if valid and finished:
                        snapshot = terminal_mate_context(game_before, self.state.game, move) if pilot_early else None
                    if (not self.online_mode() and getattr(self.state.interaction_mode,"name","") != "EXTERNAL"
                            and snapshot and snapshot.before == game_before.fen()
                            and snapshot.after == self.state.game.fen()
                            and not should_auto_takeback_mame_blunder(
                                self.state.interaction_mode, self.emulation_mode(),
                                eval_str, self.state.last_move == move)):
                        generation = self.state.game_generation
                        live_game = self.state.game

                        def still_current():
                            return (not self.online_mode() and getattr(self.state.interaction_mode,"name","") != "EXTERNAL"
                                    and live_game is self.state.game and generation == self.state.game_generation
                                    and not self.state.takeback_active
                                    and not self.state.automatic_takeback
                                    and user_move_task_matches_position(
                                        *user_move_owner, self.state.game, self.state.get_fen(),
                                        self.state.user_move_revision, self.state.done_computer_fen,
                                    ))

                        clip = PILOT.proposal(
                            snapshot, ((generation, id(live_game)), live_game.ply(), user_move_revision),
                            still_current, any(isinstance(m, Message.PICOTUTOR_MSG)
                                               for m, _ in pending_picotutor_msgs),
                            opening=opening_info, standard_start=pilot_early,
                            first_move=live_game.move_stack[0].uci() if live_game.move_stack else None,
                        )
                        if clip:
                            pending_picotutor_msgs.append((clip, None))

                if self.state.game.fullmove_number < 1:
                    ModeInfo.reset_opening()

            #
            # Start engine think''')
    s=swap(s,"        pending_messages: list[tuple[Message, float | None]],","        pending_messages: list[tuple[Message | Clip, float | None]],")
    s=swap(s,"                engine_res = await result_queue.get()",'''                async def commentator_idle():
                    await asyncio.sleep(15)
                    game=self.state.game
                    generation=self.state.game_generation
                    def current():
                        return (not self.online_mode() and getattr(self.state.interaction_mode,"name","") != "EXTERNAL"
                                and not self.pgn_mode() and game is self.state.game
                                and generation==self.state.game_generation and search_revision==self.state.engine_search_revision
                                and self.state.get_fen()==search_fen and engine is self.engine and engine.is_thinking()
                                and result_queue.empty() and not self.state.takeback_active)
                    if self.pico_talker and current():
                        clip=PILOT.idle_proposal(((generation,id(game)),game.ply(),search_revision),current)
                        if clip:await self.pico_talker.add_to_queue(clip.released())
                idle_task=asyncio.create_task(commentator_idle())
                try:
                    engine_res = await result_queue.get()
                finally:
                    idle_task.cancel()
                    await asyncio.gather(idle_task,return_exceptions=True)''')
    s=swap(s,"        self.game_end_event()\n        await DisplayMsg.show(game_end)",'''        self.game_end_event()
        await DisplayMsg.show(game_end)
        game=self.state.game
        def current():
            return (game_generation==self.state.game_generation and game is self.state.game
                    and not self.online_mode() and getattr(self.state.interaction_mode,"name","") != "EXTERNAL"
                    and not self.pgn_mode())
        if self.pico_talker and current():
            clip=PILOT.end_proposal(((game_generation,id(game)),game.ply(),self.state.user_move_revision),current,getattr(game_end.result,"name",None))
            if clip:await self.pico_talker.add_to_queue(clip.released())''')
    return swap(s,"            if isinstance(message, Message.PICOTUTOR_MSG) and delay and delay > 0:",'''            if (getattr(message, "narrator_auto_watcher", False)
                    and not narrator_prefs()[1]):
                logger.info("Watcher announcement suppressed: %s", message.eval_str)
                continue
            if isinstance(message, Clip):
                if self.pico_talker and message.still_current():
                    await self.pico_talker.add_to_queue(message.released())
                continue
            if isinstance(message, Message.PICOTUTOR_MSG) and delay and delay > 0:''')

def talker(s):
    s=swap(s,"class PicoTalker(object):","from piconarrator import Clip, monotonic as narrator_now, prefs as narrator_prefs\n\n\nclass PicoTalker(object):")
    s=swap(s,"                # Audio routing scenarios:",'''                clip = voice_file if isinstance(voice_file, Clip) else None
                if clip:
                    if (not narrator_prefs()[0] or self.low_time
                            or narrator_now() > clip.expires or not clip.still_current()):
                        logger.info("Narrator dropped stale or disabled topic=%s", clip.category)
                        continue
                    voice_file = clip.path
                    logger.info("Narrator playback start topic=%s", clip.category)
                # Audio routing scenarios:''')
    s=swap(s,"                played = False\n", """                if clip:
                    # Android playback is through its existing loopback WebView.
                    # Never try desktop native/SoX backends for a Narrator clip.
                    continue
                played = False
""")
    s=swap(s,"                    await asyncio.to_thread(self.pico3_sound_player, voice_file)\n","                    played = await asyncio.to_thread(self.pico3_sound_player, voice_file)\n                if clip:\n                    logger.info('Narrator playback end topic=%s backend_ok=%s', clip.category, bool(played))\n                elif os.path.basename(voice_file).startswith(('picotutor_', 'verybadmove.', 'badmove.')):\n                    logger.info('Tutor audio end clip=%s backend_ok=%s', os.path.basename(voice_file), bool(played))\n")
    return swap(s,'        """process Picotalker messages"""\n','''        """process Picotalker messages"""
        if isinstance(message, Clip):
            if not self.low_time and narrator_prefs()[0]:
                await self.common_queue.put(message)
            return
        if (isinstance(message, Message.PICOTUTOR_MSG)
                and getattr(message, "narrator_auto_watcher", False) and not narrator_prefs()[1]):
            logger.info("Watcher voice muted for %s", message.eval_str)
            return
''')


_prior_mainloop = mainloop
def mainloop(s):
    return swap(_prior_mainloop(s),'                await self.set_wait_state(self.state.new_game_msg(newgame=newgame))','                await self.set_wait_state(self.state.new_game_msg(newgame=newgame))\n                fresh_game=self.state.game\n                fresh_generation=self.state.game_generation\n                def start_current():\n                    return (fresh_game is self.state.game and fresh_generation==self.state.game_generation\n                            and fresh_game.ply()==0 and not self.online_mode() and not self.pgn_mode()\n                            and getattr(self.state.interaction_mode,"name","") != "EXTERNAL")\n                if self.pico_talker and start_current():\n                    clip=PILOT.start_proposal(((fresh_generation,id(fresh_game)),0,self.state.user_move_revision),start_current)\n                    if clip:await self.pico_talker.add_to_queue(clip.released())')



_prior_mainloop_player_idle=mainloop
def mainloop(s):
    return swap(_prior_mainloop_player_idle(s),'        # autoplay is temporarily piggybacking on this once-a-second analyse call','        if triggered_by_timer and self.pico_talker:\n            game=self.state.game\n            generation=self.state.game_generation\n            revision=self.state.user_move_revision\n            fen=self.state.get_fen()\n            color="white" if game.turn else "black"\n            def player_idle_current():\n                tc=self.state.time_control\n                return (game is self.state.game and generation==self.state.game_generation and revision==self.state.user_move_revision\n                        and self.state.get_fen()==fen and self.state.game_started and self.state.is_user_turn()\n                        and self.state.interaction_mode in (Mode.NORMAL,Mode.BRAIN,Mode.TRAINING)\n                        and not self.online_mode() and not self.pgn_mode() and self.state.variant=="chess"\n                        and not self.state.done_computer_fen and not self.state.takeback_active and not self.state.automatic_takeback\n                        and not self.state.game_declared and not game.is_game_over() and self.engine and not self.engine.is_thinking()\n                        and tc is not None and tc.internal_running() and tc.active_color==game.turn\n                        and not self.pico_talker.low_time)\n            # Use only analysis data already gathered by this timer. No extra engine search or query.\n            candidates=[(info_list,analysed_fen)]\n            if web_tutor_snapshot:candidates.append((web_tutor_snapshot.info,web_tutor_snapshot.fen))\n            if web_engine_snapshot:candidates.append((web_engine_snapshot.info,web_engine_snapshot.fen))\n            actual_analysis=any(rows and af==fen and any(r.get("depth",0)>=10 and "score" in r for r in rows) for rows,af in candidates)\n            clip=PILOT.player_idle_proposal(((generation,id(game)),game.ply(),revision),player_idle_current,color,actual_analysis,online=self.online_mode())\n            if clip:await self.pico_talker.add_to_queue(clip.released())\n        # autoplay is temporarily piggybacking on this once-a-second analyse call')



_prior_talker_cancel= talker
def talker(s):
    s=_prior_talker_cancel(s)
    s=swap(s,'                    logger.info("Narrator playback start topic=%s", clip.category)\n','                    logger.info("Narrator playback start topic=%s", clip.category)\n                    from commentator_audio import web_player\n                    await web_player(self,clip,narrator_prefs)\n                    continue\n')
    return swap(s,'        logger.debug("picotalker cleaning up sound cache and queues")','        from commentator_audio import stop_monitors\n        await stop_monitors(self)\n        logger.debug("picotalker cleaning up sound cache and queues")')

