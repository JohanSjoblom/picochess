"""Optional, Android-local game-search depth presets for UCI engines."""
from dataclasses import replace
from contextvars import ContextVar

PROFILE_KEY = "PicoChess_SearchDepth"


def bounded_game_limit(limit, depth):
    """Preserve the clock, increments, movetime and all earlier limits."""
    if not depth:
        return limit
    old = limit.depth
    return replace(limit, depth=min(old, depth) if old and old > 0 else depth)


def install_depth_limit(engine_type, playing_type):
    """Wrap the original game entry point, not the unrelated analysis entry point."""
    if getattr(engine_type, "_android_depth_installed", False):
        return
    original_startup = engine_type.startup
    original_go = engine_type.go
    original_play = playing_type.play_move
    active_depth = ContextVar("android_game_depth", default=0)

    async def startup(engine, options, rating=None):
        # A deliberately truthy empty custom recipe prevents the original
        # startup from rereading its bundled .uci fallback section.
        opts = options if options and not len(options) else dict(options or {})
        filename = str(engine.get_file())
        current_file, current_depth = getattr(engine, "_android_game_depth", ("", 0))
        depth = current_depth if current_file == filename else 0
        if PROFILE_KEY in opts:
            value = str(opts.pop(PROFILE_KEY))
            if value not in ("0", "3", "7"):
                raise ValueError("Invalid Android game depth preset")
            depth = int(value)
        # Re-configuration can happen on a new game without a new engine object.
        # Full strength explicitly sends zero in the profile, so it always clears
        # an earlier cap, while unrelated reconfiguration retains that cap.
        result = await original_startup(engine, opts, rating)
        if result:
            engine._android_game_depth = (filename, depth)
        return result

    async def go(engine, *args, **kwargs):
        filename, depth = getattr(engine, "_android_game_depth", ("", 0))
        token = active_depth.set(depth if filename == str(engine.get_file()) else 0)
        try:
            return await original_go(engine, *args, **kwargs)
        finally:
            active_depth.reset(token)

    async def play_move(playing, game, limit, ponder, result_queue, root_moves=None):
        depth = active_depth.get()
        return await original_play(playing, game, bounded_game_limit(limit, depth),
                                   ponder and not depth, result_queue, root_moves)

    engine_type.startup = startup
    engine_type.go = go
    playing_type.play_move = play_move
    engine_type._android_depth_installed = True
