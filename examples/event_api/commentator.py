"""Text commentary using only public PicoChess events, python-chess and Tornado."""

import asyncio
import json
import sys

import chess
from tornado.websocket import websocket_connect


def describe_move(data):
    before = chess.Board(data["fen_before"])
    move = before.parse_uci(data["uci"])
    after = chess.Board(data["fen"])
    if after.is_checkmate():
        return "Checkmate!"
    if after.is_stalemate():
        return "Stalemate."
    if before.is_castling(move):
        return "The king castles kingside." if before.is_kingside_castling(move) else "The king castles queenside."
    if before.is_en_passant(move):
        return "En passant! The pawn disappears from behind the landing square."
    if move.promotion:
        return f"The pawn becomes a {chess.piece_name(move.promotion)}."
    if len(after.checkers()) > 1:
        return "Double check! Only the king can move."
    if after.piece_type_at(move.to_square) == chess.KNIGHT and after.is_check():
        targets = after.attacks(move.to_square)
        if targets & after.pieces(chess.KING, after.turn) and targets & after.pieces(chess.QUEEN, after.turn):
            return "Royal fork! The knight attacks both king and queen."
    if before.is_capture(move):
        return f"The {chess.piece_name(before.piece_type_at(move.to_square))} comes off the board."
    return data["opening"] or ""


async def observe(url):
    ws = await websocket_connect(url)
    last_move = None
    try:
        await ws.write_message({"action": "subscribe", "topics": ["game.*", "tutor.evaluation"]})
        while raw := await ws.read_message():
            msg = json.loads(raw)
            event, data = msg["event"], msg["data"]
            position = (msg["game_id"], msg["position_id"], data.get("uci"))
            if event == "game.move":
                last_move = position
                print(data["san"], describe_move(data), flush=True)
            elif event == "tutor.evaluation" and position == last_move:
                loss = data["centipawn_loss"]
                if loss is not None:
                    print(f"Tutor measured a loss of {loss} centipawns at depth {data['depth']}.", flush=True)
            elif event == "state.snapshot" or "moves" in data:
                last_move = None
    finally:
        ws.close()


if __name__ == "__main__":
    asyncio.run(observe(sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8080/api/v1/events"))
