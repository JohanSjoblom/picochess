"""Private, read-only snapshot for an installed Android engine artwork provider."""
from configparser import ConfigParser, Error as ConfigError
from pathlib import Path
import json
import math
import time

def provider_for(daemon, imports):
    engine = getattr(daemon, "engine", None)
    if imports is not None and engine is not None and getattr(engine, "file", None):
        return imports.launch_id_for(Path(engine.file))
    return None

def overlay_levels(profile):
    """Read only the existing host-side Overlay flag from a .uci level file."""
    if not profile:
        return {}
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(str(profile))
        settings = {}
        for name in ("DEFAULT", *parser.sections()):
            value = parser[name].get("Overlay", "").strip().casefold()
            if value in ("true", "false"):
                settings[name] = value
        return settings
    except ConfigError:
        return {}

ARTWORK_MARKER = "PicoChess_AndroidArtwork"

def explicit_graphics(options):
    folded = {str(k).strip().casefold():v for k,v in options.items()}
    for key in ("show artwork", "graphics", "artwork"):
        if key in folded:
            return str(folded[key]).strip().casefold() == "true"
    return None

def artwork_levels(profile):
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(str(profile or ""))
        return {name:dict(parser[name]) for name in ("DEFAULT", *parser.sections())}
    except ConfigError:
        return {}

def interactive_artwork(options, fallback=None):
    folded={str(k).strip().casefold():v for k,v in options.items()}
    value = (str(folded["show artwork"]).strip().casefold()=="true" if "show artwork" in folded
             else fallback if fallback is not None else explicit_graphics(options))
    overlay = str(folded.get("overlay","false")).strip().casefold()=="true"
    return overlay and value is True

def overlay_level_value(settings, name):
    return settings.get(name, settings.get("Default", settings.get("DEFAULT")))

def install_gesture(main_loop, imports, launcher):
    toggle_viewer = getattr(launcher, "toggleOexArtwork", None)
    toggle_retro = getattr(launcher, "toggleRetroArtwork", None)
    if hasattr(main_loop,"process_main_events"):
        from android_heritage_move import install_dispatch_guard
        install_dispatch_guard(main_loop,provider_for,imports)
    if toggle_viewer is None and toggle_retro is None:
        return

    async def switch_artwork_window(self):
        # Johann's process_fen has already accepted the physical lift/return.
        # Only route its window action; do not make a second gesture detector.
        if self.emulation_mode():
            if toggle_retro is not None and self.state.dgtmenu.get_engine_rdisplay():
                toggle_retro()
        elif toggle_viewer is not None:
            provider = provider_for(self, imports)
            if provider and str(self.engine.get_pgn_options().get("Overlay", "")).casefold() == "true":
                toggle_viewer(provider)

    main_loop.switch_artwork_window = switch_artwork_window

def own_book_option(engine):
    options = engine.get_options()
    option = options.get("OwnBook")
    return option if option is not None and option.type == "check" else None

def own_book_state(engine):
    option = own_book_option(engine)
    if option is None:
        return None
    requested = getattr(engine, "_android_view_own_book", None)
    if type(requested) is bool:
        return requested
    value = engine.get_pgn_options().get(option.name, option.default)
    return option.parse(value)

def install_own_book(engine, imports, provider):
    """Apply the existing UCI option at the next search without cancelling a move."""
    option = own_book_option(engine)
    if option is None:
        return
    protocol = engine.engine
    saved = imports.view_book_prefs.get(provider)
    if type(saved) is bool:
        engine._android_view_own_book = saved
    go = protocol._go
    def with_book(*args, **kwargs):
        desired = getattr(engine, "_android_view_own_book", None)
        if type(desired) is bool:
            protocol._setoption(option.name, desired)
        return go(*args, **kwargs)
    protocol._go = with_book

def set_own_book(daemon, imports, provider, enabled):
    if (type(enabled) is not bool or not provider or
            provider_for(daemon, imports) != provider or own_book_option(daemon.engine) is None):
        return False
    prefs = {**imports.view_book_prefs, provider: enabled}
    imports._save(prefs, imports.view_book_file)
    imports.view_book_prefs = prefs
    daemon.engine._android_view_own_book = enabled
    return True

def _lamp_state(state, engine):
    """Report live playing state, not the viewer's local board orientation."""
    lamps = {}
    thinking = getattr(engine, "is_thinking", None)
    if callable(thinking):
        lamps["searching"] = bool(thinking())
    user_turn = getattr(state, "is_user_turn", None)
    if callable(user_turn):
        mode = getattr(getattr(state, "interaction_mode", None), "name", "")
        lamps["yourMove"] = bool(
            mode in {"NORMAL", "BRAIN", "REMOTE", "TRAINING"}
            and user_turn()
            and not lamps.get("searching")
            and not state.game.is_game_over()
            and not any(getattr(state, name, False) for name in (
                "done_computer_fen", "position_mode", "set_position_ack_target_fen",
                "takeback_active", "error_fen",
            ))
        )
    return lamps


def playing_side(state):
    if getattr(getattr(state, "interaction_mode", None), "name", "") not in {"NORMAL", "BRAIN", "TRAINING"}:
        return None
    name = getattr(getattr(state, "play_mode", None), "name", "")
    return name == "USER_BLACK" if name in {"USER_WHITE", "USER_BLACK"} else None


def game_action(daemon, imports, provider, action):
    if type(action) is not str or action not in {"new", "take-back", "black", "white", "move"}:
        return False
    if not provider or provider_for(daemon, imports) != provider:
        return False
    return game_event(daemon.state, daemon.engine, action)


def game_event(state, engine, action):
    from dgt.api import Event
    black = playing_side(state)
    if black is None:
        return False
    if action == "new":
        return Event.NEW_GAME(pos960=518)
    if action == "take-back":
        return Event.TAKE_BACK(take_back="TAKEBACK") if state.game.move_stack else False
    if action in {"black", "white"}:
        return Event.SWITCH_SIDES() if black != (action == "black") else None
    if action == "move":
        if state.game.is_game_over() or any(getattr(state, n, False) for n in (
            "done_computer_fen", "position_mode", "set_position_ack_target_fen", "takeback_active", "error_fen",
        )):
            return False
        return Event.PAUSE_RESUME() if engine.is_thinking() or not state.is_user_turn() else Event.SWITCH_SIDES()
    return False


def artwork_telemetry(engine):
    """Never make the canonical board/view state depend on optional telemetry."""
    transport = getattr(engine, "transport", None)
    capture = getattr(transport, "_artwork", None)
    if capture is not None:
        try:
            return {"uciArtwork": capture.snapshot()}
        except Exception:
            transport._artwork = None
    return {}


def snapshot(daemon, imports, heritage_gate=None):
    engine_id = provider_for(daemon, imports)
    if not engine_id:
        return {"available": False}
    state = daemon.state
    from android_heritage_move import display_game
    game = display_game(state)
    moves = [m.uci() for m in game.move_stack]
    tc = getattr(state, "time_control", None)
    clocks = {}
    # Use the same whole seconds as WebVr. Fixed time has no running
    # internal timer, and rounding a second timer can drift in timed games.
    pair = (getattr(daemon, "shared", None) or {}).get("android_web_clock")
    # Depth and node levels have no clock; the core only keeps a marker of
    # 671 seconds (11:11) for them. Real 671-second levels stay visible.
    untimed = any(int(getattr(tc, name, 0) or 0) > 0 for name in ("depth", "node"))
    if untimed:
        pass
    elif pair is not None and all(0 <= value < 36000 for value in pair):
        white, black = reversed(pair) if state.dgtmenu.get_flip_board() else pair
        clocks = {"whiteSeconds": white, "blackSeconds": black}
    elif tc is not None:
        now = time.time()
        for color, key in ((True, "whiteSeconds"), (False, "blackSeconds")):
            seconds = tc.internal_time.get(color)
            if seconds is None or not math.isfinite(seconds):
                continue
            if color == tc.active_color and tc.start_time is not None:
                seconds -= max(0, now - tc.start_time)
            clocks[key] = max(0, math.ceil(seconds))
    own_book = own_book_state(daemon.engine)
    book_state = {} if own_book is None else {"ownBook": own_book}
    black = playing_side(state)
    controls = {} if black is None else {"userBlack": black}
    heritage={}
    if heritage_gate is not None:
        try:
            board=heritage_gate.snapshot(daemon,engine_id,clocks)
            if board is not None:
                capture=getattr(getattr(daemon.engine,'transport',None),'_historic',None)
                if capture and capture.kind=='turk':
                    board['turkPresentation']=capture.snapshot()
                    if untimed:
                        # The mechanical clock has no blank state and would
                        # otherwise keep the time of an earlier level.
                        board.update(whiteSeconds=0,blackSeconds=0)
                elif capture and board.get('graphics') and board.get('overlay'):
                    from android_historic_art import historical_artwork_detail
                    board['historical']={'detail':historical_artwork_detail(state,moves),'capture':capture.snapshot()}
                    if capture.kind in {"machack_dec_enhanced","machack_its","chess46"}:
                        board["activeClock"]= ("w" if tc.active_color else "b") if tc is not None and tc.active_color is not None and tc.start_time is not None else None
                heritage["heritageBoard"]=board
        except Exception:
            pass  # the optional card never interferes with normal view or game
    return {"available": True, "provider": engine_id, "showArtwork": bool(getattr(daemon.engine,"_android_show_artwork",False)), "fen": game.fen(),
            "gameOver": game.is_game_over(), **artwork_telemetry(daemon.engine), **heritage,
            "initialFen": game.root().fen(), "moves": moves,
            "lastMove": moves[-1] if moves else "",
            "generation": getattr(state, "game_generation", 0), **clocks, **book_state, **controls, **_lamp_state(state, daemon.engine)}

def routes(app, daemon_getter, imports):
    from tornado.web import RequestHandler
    from android_heritage_move import HeritageMoveGate
    heritage_gate=HeritageMoveGate()
    def turk_probe(capture):
        from android_turk_order import physical_context
        daemon=daemon_getter()
        if getattr(getattr(daemon.engine,'transport',None),'_historic',None) is not capture:return None
        return physical_context(daemon,provider_for(daemon,imports))
    class ViewerState(RequestHandler):
        def set_default_headers(self):
            self.set_header("Cache-Control", "no-store")
        def get(self):
            daemon=daemon_getter();provider=provider_for(daemon,imports)
            capture=getattr(getattr(daemon.engine,'transport',None),'_historic',None)
            if capture:
                if capture.kind=='turk':
                    from android_turk_order import physical_context
                    # Fresh authority at bestmove, not stale browser state.
                    capture.probe=lambda: turk_probe(capture)
                capture.visible(self.get_query_argument('visible','')==provider)
            self.write(snapshot(daemon, imports, heritage_gate))
        async def post(self):
            if len(self.request.body) > 1024:
                self.set_status(400)
                return
            try:
                payload = json.loads(self.request.body)
                if isinstance(payload,dict) and any(k in payload for k in ('turkOrder','turkVisibility','turkRelease')):
                    from android_turk_order import TURK_ID, physical_context
                    daemon=daemon_getter();provider=provider_for(daemon,imports)
                    capture=getattr(getattr(daemon.engine,'transport',None),'_historic',None)
                    keys=set(payload)-{'provider'}
                    if len(keys)!=1 or payload.get('provider')!=TURK_ID or provider!=TURK_ID or not capture or capture.kind!='turk':
                        self.set_status(409);return
                    key=next(iter(keys));value=payload[key]
                    capture.probe=lambda: turk_probe(capture)
                    accepted=(key=='turkOrder' and type(value) is bool and capture.set_order(value) or
                              key=='turkVisibility' and type(value) is bool and capture.set_visible(value) or
                              key=='turkRelease' and type(value) is int and capture.acknowledge(value))
                    if not accepted:self.set_status(409);return
                    self.write({'accepted':True});return
                if isinstance(payload,dict) and set(payload)=={"provider","historicRelease"}:
                    daemon=daemon_getter();provider=provider_for(daemon,imports)
                    capture=getattr(getattr(daemon.engine,'transport',None),'_historic',None)
                    if capture and capture.kind in {'machack_dec_enhanced','machack_its','chess46'} and payload['provider']==provider:
                        from android_console_control import dispatch
                        if not await dispatch(daemon,imports,provider,capture,payload['historicRelease']):
                            self.set_status(409);return
                        self.write({'accepted':True});return
                    if not capture or capture.kind!='turochamp' or payload['provider']!=provider or type(payload['historicRelease']) is not int or not capture.release(payload['historicRelease']):
                        self.set_status(409);return
                    self.write({'accepted':True});return
                if isinstance(payload,dict) and set(payload)=={"provider","heritageMove"}:
                    daemon=daemon_getter()
                    provider=provider_for(daemon,imports)
                    event=None if payload["provider"]!=provider else heritage_gate.prepare(daemon,provider,payload["heritageMove"])
                    if event is None:
                        self.set_status(409);return
                    from utilities import Observable
                    await Observable.fire(event)
                    self.write({"accepted":True});return
                if isinstance(payload, dict) and set(payload) == {"provider", "gameAction"}:
                    event = game_action(daemon_getter(), imports, payload["provider"], payload["gameAction"])
                    if event is False:
                        self.set_status(409)
                        return
                    if event is not None:
                        from utilities import Observable
                        await Observable.fire(event)
                    self.write({"accepted": True})
                    return
                if not isinstance(payload, dict) or set(payload) != {"provider", "ownBook"}:
                    raise ValueError("Invalid OwnBook request")
                if not set_own_book(daemon_getter(), imports, payload["provider"], payload["ownBook"]):
                    self.set_status(409)
                    return
            except (ValueError, UnicodeError):
                self.set_status(400)
                return
            except OSError:
                self.set_status(503)
                return
            self.write({"ownBook": payload["ownBook"]})
    app.add_handlers(r"127\.0\.0\.1", [(r"/android/engine-view/state", ViewerState)])
