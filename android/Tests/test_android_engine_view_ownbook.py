"""Existing OwnBook switch is applied safely at the next UCI go."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
import chess
from chess.engine import Option

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app/src/main/python"))
from android_engine_view import install_own_book, own_book_state, set_own_book, snapshot

class ViewerOwnBookTest(unittest.TestCase):
    def setUp(self):
        self.provider="oex:test.cray:libcray.so"
        self.calls=[]
        self.protocol=SimpleNamespace(
            _go=lambda *a,**kw:self.calls.append(("go",)),
            _setoption=lambda name,state:self.calls.append(("setoption",name,state)))
        self.options={"OwnBook":Option("OwnBook","check",True,None,None,[])}
        self.engine=SimpleNamespace(file="cray",engine=self.protocol,
                                    get_options=lambda:self.options,get_pgn_options=lambda:{})
        self.daemon=SimpleNamespace(engine=self.engine,state=SimpleNamespace(game=chess.Board()))
        self.imports=SimpleNamespace(launch_id_for=lambda path:self.provider if path.name=="cray" else None,
            view_book_prefs={},view_book_file=Path("test-not-written.json"),_save=lambda data,path:None)
    def test_change_never_interrupts_active_search_and_next_go_uses_new_value(self):
        install_own_book(self.engine,self.imports,self.provider)
        self.assertIs(snapshot(self.daemon,self.imports)["ownBook"],True)
        self.assertTrue(set_own_book(self.daemon,self.imports,self.provider,False))
        self.assertEqual(self.calls,[])
        self.protocol._go()
        self.assertEqual(self.calls,[("setoption","OwnBook",False),("go",)])
        self.assertIs(snapshot(self.daemon,self.imports)["ownBook"],False)
        self.assertIs(self.imports.view_book_prefs[self.provider],False)
    def test_other_provider_invalid_value_and_unsupported_option_are_refused(self):
        self.assertFalse(set_own_book(self.daemon,self.imports,"oex:other:libother.so",False))
        self.assertFalse(set_own_book(self.daemon,self.imports,self.provider,"true"))
        self.options.clear()
        self.assertFalse(set_own_book(self.daemon,self.imports,self.provider,True))
        self.assertNotIn("ownBook",snapshot(self.daemon,self.imports))
    def test_existing_option_default_and_saved_preference_are_respected(self):
        self.engine.get_pgn_options=lambda:{"OwnBook":"false"}
        self.assertIs(own_book_state(self.engine),False)
        self.imports.view_book_prefs[self.provider]=True
        install_own_book(self.engine,self.imports,self.provider)
        self.protocol._go()
        self.assertEqual(self.calls,[("setoption","OwnBook",True),("go",)])

    def test_move_lamps_follow_host_without_a_new_position(self):
        state=self.daemon.state
        state.interaction_mode=SimpleNamespace(name="NORMAL")
        human_color=chess.BLACK
        state.is_user_turn=lambda: state.game.turn==human_color
        self.engine.is_thinking=lambda: False
        first=snapshot(self.daemon,self.imports)
        self.assertIs(first["yourMove"],False)
        state.game.push_uci("e2e4")
        live=snapshot(self.daemon,self.imports)
        self.assertIs(live["yourMove"],True)
        self.assertIs(live["searching"],False)
        self.engine.is_thinking=lambda: True
        searching=snapshot(self.daemon,self.imports)
        self.assertEqual(live["fen"],searching["fen"])
        self.assertIs(searching["yourMove"],False)
        self.assertIs(searching["searching"],True)

    def test_move_lamp_stays_off_during_corrections_and_nonplaying_modes(self):
        state=self.daemon.state
        state.is_user_turn=lambda: True
        state.interaction_mode=SimpleNamespace(name="NORMAL")
        for flag in ("done_computer_fen","position_mode","set_position_ack_target_fen",
                     "takeback_active","error_fen"):
            with self.subTest(flag=flag):
                setattr(state,flag,True)
                self.assertIs(snapshot(self.daemon,self.imports)["yourMove"],False)
                setattr(state,flag,False)
        state.interaction_mode.name="ANALYSIS"
        self.assertIs(snapshot(self.daemon,self.imports)["yourMove"],False)
        state.interaction_mode.name="NORMAL"
        state.game=chess.Board("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
        self.assertIs(snapshot(self.daemon,self.imports)["yourMove"],False)
