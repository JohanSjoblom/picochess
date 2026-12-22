"""Physical raw GO mailbox is visual only, gated against the live game."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import chess

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "app/src/main/python"))
from android_chessnut_board import GoLiftPreview, install_evo_move_confirmation


class GoLights(unittest.IsolatedAsyncioTestCase):
    async def test_visual_classification_needs_live_ready_baseline(self):
        normal = object()
        modules = {"dgt.util": SimpleNamespace(Mode=SimpleNamespace(
            NORMAL=normal,BRAIN=object(),TRAINING=object(),REMOTE=object()))}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, modules):
            home = Path(tmp)
            game = chess.Board()
            state = SimpleNamespace(game=game, get_board_fen=game.board_fen, is_user_turn=lambda: True,
                interaction_mode=normal,done_computer_fen=None,flag_startup=True,error_fen=None,
                fen_error_occured=False,position_mode=False,set_position_ack_pending=False,
                set_position_ack_target_fen=None,position_checkpoint_restore_pending=False,
                dgtmenu=SimpleNamespace(inside_main_menu=lambda: False))
            notice = GoLiftPreview(home,lambda: state)
            row = dict(enabled=True,mode="connected",fen=game.board_fen(),link=1)
            file = home / "preview.json"
            def observe(revision, remove=None, link=1):
                board = game.copy()
                if remove is not None: board.remove_piece_at(chess.parse_square(remove))
                (home/"raw.json").write_text(json.dumps(dict(link=link,revision=revision,fen=board.board_fen())))
                notice.observe(row)
            observe(1)
            observe(2,"e2")
            self.assertEqual(json.loads(file.read_text()),dict(link=1,boardRevision=2,squares=["e2"]))
            file.unlink()
            observe(3)  # replace the same square, no approved target
            self.assertFalse(file.exists())
            observe(4,"e7")  # black piece on White's turn
            self.assertFalse(file.exists())
            observe(5)
            state.done_computer_fen="opponent instructions pending"
            observe(6,"e2")
            self.assertFalse(file.exists())
            state.done_computer_fen=None
            observe(7)
            observe(1,"e2",link=2)  # old connection's baseline is invalid
            row["link"]=2
            observe(2,"e2",link=2)
            self.assertFalse(file.exists())
            observe(3,link=2)
            observe(4,"e2",link=2)
            self.assertEqual(json.loads(file.read_text()),dict(link=2,boardRevision=4,squares=["e2"]))

    async def test_target_only_after_accepted_live_user_move(self):
        class Accepted: pass
        received=[]
        async def original(message):received.append(message)
        display=SimpleNamespace(show=original)
        modules={"dgt.api":SimpleNamespace(Message=SimpleNamespace(USER_MOVE_DONE=Accepted)),
                 "utilities":SimpleNamespace(DisplayMsg=display)}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules,modules):
            home=Path(tmp)/"chessnut-bridge"; home.mkdir()
            install_evo_move_confirmation(Path(tmp)/"data","chessnut-bridge",destination_only=True)
            move=chess.Move.from_uci("e2e4")
            game=chess.Board()
            row=dict(enabled=True,mode="connected",link=4,revision=70,positionRevision=2,fen=game.board_fen())
            (home/"board.json").write_text(json.dumps(row))
            proposal=SimpleNamespace(move=move,game=game)
            await display.show(proposal)
            self.assertFalse((home/"confirm.json").exists())
            event=Accepted(); event.move=move; event.game=game.copy(); event.game.push(move)
            await display.show(event)  # raw/settled board still at old position
            self.assertFalse((home/"confirm.json").exists())
            (home/"board.json").write_text(json.dumps({**row,"positionRevision":3,"fen":event.game.board_fen()}))
            await display.show(event)
            self.assertEqual(json.loads((home/"confirm.json").read_text()),
                             dict(link=4,boardRevision=3,squares=["e4"]))
            self.assertEqual(received,[proposal,event,event])
