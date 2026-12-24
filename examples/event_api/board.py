"""Serve the board locally and relay game events from PicoChess to each browser tab."""

import asyncio
import sys
from pathlib import Path

from tornado.iostream import StreamClosedError
from tornado.web import Application, RequestHandler
from tornado.websocket import websocket_connect


class Board(RequestHandler):
    def get(self):
        self.write(Path(__file__).with_name("board.html").read_text(encoding="utf-8"))


class GameEvents(RequestHandler):
    socket = None

    def on_connection_close(self):
        if self.socket:
            self.socket.close()

    async def get(self):
        # The browser reconnects EventSource automatically. Each WebSocket opens with a new snapshot.
        self.set_header("Content-Type", "text/event-stream")
        self.set_header("Cache-Control", "no-store")
        try:
            self.socket = await websocket_connect(self.settings["api"])
            if self.request.connection.stream.closed():
                return
            await self.socket.write_message({"action": "subscribe", "topics": ["game.*"]})
            while raw := await self.socket.read_message():
                self.write(f"data: {raw}\n\n")
                await self.flush()
        except (OSError, StreamClosedError):
            pass
        finally:
            if self.socket:
                self.socket.close()


def app(url):
    return Application([("/", Board), ("/events", GameEvents)], api=url)


async def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8080/api/v1/events"
    app(url).listen(8765, "127.0.0.1")
    print("Open http://127.0.0.1:8765/")
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
