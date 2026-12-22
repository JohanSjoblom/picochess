"""Authenticated, same-origin adapter for Johan's genuine Scid search."""
import asyncio
from collections import OrderedDict
import json
import logging
from pathlib import Path
import re

log = logging.getLogger(__name__)


def install_routes(app, launch_games, games_dir):
    from tornado.web import RequestHandler

    cache = OrderedDict()
    lock = asyncio.Lock()

    class Games(RequestHandler):
        async def get(self):
            fen = self.get_query_argument("fen", "").strip()
            if self.get_query_argument("action", "") != "get_games" or not re.fullmatch(r"[A-Za-z0-9 /+\-]{10,128}", fen):
                self.set_status(400)
                self.write({"data": []})
                return
            async with lock:
                if fen in cache:
                    cache.move_to_end(fen)
                    self.write({"data": cache[fen]})
                    return
                try:
                    raw = await asyncio.to_thread(launch_games, str(Path(games_dir)), fen)
                    data = json.loads(raw)["data"]
                    keys = ("white", "black", "result", "event", "pgn")
                    if not isinstance(data, list) or len(data)>50 or any(
                        not isinstance(row, dict) or any(not isinstance(row.get(k), str) for k in keys)
                        for row in data
                    ):
                        raise ValueError("Invalid Scid response")
                    cache[fen] = data
                    if len(cache)>32:
                        cache.popitem(last=False)
                    self.write({"data": data})
                except Exception:
                    log.warning("Scid query unavailable", exc_info=True)
                    self.set_status(503)
                    self.write({"data": [], "error": "Scid unavailable"})

    app.add_handlers(r".*$", [(r"/android/games/query", Games)])
