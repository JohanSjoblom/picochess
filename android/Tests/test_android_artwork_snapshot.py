import sys,types
from types import SimpleNamespace as N
import chess
sys.path.insert(0,"app/src/main/python")
import android_heritage_move as h
def test():
 dgt=types.ModuleType('dgt');sys.modules['dgt']=dgt
 util=types.ModuleType('dgt.util');sys.modules['dgt.util']=util
 util.EBoard=N(NOEBOARD="no",OTHER="yes")
 pgn=types.ModuleType('pgn');sys.modules['pgn']=pgn
 board_type=['no']
 pgn.ModeInfo=N(get_game_ending=lambda:'*',get_eboard_type=lambda:board_type[0])
 api=types.ModuleType('dgt.api');sys.modules['dgt.api']=api
 api.Event=N(REMOTE_MOVE=lambda **kwargs: N(**kwargs))
 options={'Graphics':'true','Overlay':'true'}
 game=chess.Board()
 engine=N(_android_heritage_view=True,_android_show_artwork=True,get_pgn_options=lambda:options,is_thinking=lambda:False)
 state=N(game=game,interaction_mode=N(name='NORMAL'),play_mode=N(name='USER_WHITE'),variant='chess',time_control=N(internal_time={True:42,False:59},active_color=None,start_time=None),game_declared=False,dgtmenu=N(inside_main_menu=lambda:False),is_user_turn=lambda:game.turn==chess.WHITE,get_move_check_board=lambda:game,game_generation=3,user_move_revision=1)
 d=N(engine=engine,state=state,board_type="no",online_mode=lambda:False,pgn_mode=lambda:False,emulation_mode=lambda:False)
 g=h.HeritageMoveGate()
 s=g.snapshot(d,'fixture-provider',{'whiteSeconds':42,'blackSeconds':59}); assert s['yourMove'] is True and s['legalMoves'] and s['initialFen']==game.fen() and s['moves']==[] and s['clockText']=='White 00:42 / Black 00:59'
 r={k:s[k] for k in ('session','generation','fen')};r['move']='e2e4';e=g.prepare(d,'fixture-provider',r);assert e and e.move.uci()=='e2e4';assert g.prepare(d,'fixture-provider',r) is None
 game.push_uci('e2e4');state.user_move_revision+=1;s=g.snapshot(d,'fixture-provider');assert s['moves']==['e2e4'] and s['yourMove'] is False
 # Physical opponent announcement already exists although its placement is not yet acknowledged.
 from android_engine_view import snapshot
 engine.file='fixture-provider';engine.get_options=lambda:{}
 imports=N(launch_id_for=lambda _: 'fixture-provider')
 state.done_move=chess.Move.from_uci('b8c6');expected=game.copy();expected.push(state.done_move);state.done_computer_fen=expected.board_fen()
 d.board_type='yes';board_type[0]='yes'
 announced=snapshot(d,imports,g);public=announced['heritageBoard']
 # The optional view uses only ordinary TimeControl values, in chess-color order.
 from unittest.mock import patch
 tc=state.time_control
 for pair in [(5,3),(5,0),(300,303),(5400,7200),(671,671)]:
  tc.internal_time={True:pair[0],False:pair[1]}
  view=snapshot(d,imports,g)
  for panel in [view,view["heritageBoard"]]:
   assert (panel['whiteSeconds'],panel['blackSeconds'])==pair
  assert tc.internal_time=={True:pair[0],False:pair[1]}
 # Ordinary running timer projects elapsed time but never mutates the game clock.
 tc.internal_time={True:300,False:303};tc.active_color=False;tc.start_time=100
 with patch('android_engine_view.time.time',return_value=102.2):
  view=snapshot(d,imports,g)
  assert (view['whiteSeconds'],view['blackSeconds'])==(300,301)
 assert tc.internal_time=={True:300,False:303}
 tc.active_color=True;tc.start_time=100
 with patch('android_engine_view.time.time',return_value=500):
  view=snapshot(d,imports,g)
  assert (view['whiteSeconds'],view['blackSeconds'])==(0,303)
 tc.active_color=None;tc.start_time=None
 # Depth and node limits carry the 671-second sentinel; no duration is displayed.
 tc.internal_time={True:671,False:671}
 for limit in ('depth','node'):
  setattr(tc,limit,4);view=snapshot(d,imports,g)
  for panel in [view,view["heritageBoard"]]:
   assert panel.get('whiteSeconds') is None and panel.get('blackSeconds') is None
  assert view["heritageBoard"]["clockText"]==""
  setattr(tc,limit,0)
 # The same 671 seconds is valid in a real timed level.
 for pair in [(671,671),(180,178)]:
  tc.internal_time={True:pair[0],False:pair[1]};view=snapshot(d,imports,g)
  assert (view['whiteSeconds'],view['blackSeconds'])==pair==(view["heritageBoard"]['whiteSeconds'],view["heritageBoard"]['blackSeconds'])
 assert announced['fen']==public['fen']==expected.fen() and announced['moves']==public['moves']==['e2e4','b8c6']
 assert public['pendingMove']=='pending' and not public['yourMove'] and public['legalMoves']==[] and len(game.move_stack)==1
 assert g.prepare(d,'fixture-provider',r) is None
 state.done_computer_fen='inconsistent';assert snapshot(d,imports,g)['moves']==['e2e4']
 state.done_computer_fen=expected.board_fen();state.done_move=chess.Move.from_uci('h1h8');assert snapshot(d,imports,g)['moves']==['e2e4']
 state.done_move=chess.Move.from_uci('b8c6');game.push(state.done_move);state.done_computer_fen=None
 acknowledged=snapshot(d,imports,g);assert acknowledged['fen']==announced['fen'] and acknowledged['moves']==announced['moves']
 assert acknowledged['heritageBoard']['pendingMove'] is None
 game.pop();d.board_type='no';board_type[0]='no'
 game.push_uci('b8c6');state.user_move_revision+=1;s=g.snapshot(d,'fixture-provider');assert s['moves']==['e2e4','b8c6'] and s['lastMove']=='b8c6' and s['yourMove'] is True and s['fen']==game.fen()
 # The board is drawn only when the level switched artwork on.
 engine._android_show_artwork=False;options.update(Overlay='true');s=g.snapshot(d,'fixture-provider');assert s['graphics'] is False and s['overlay'] is True and s['yourMove'] is True
 engine._android_show_artwork=True;options.update(Overlay='false');s=g.snapshot(d,'fixture-provider');assert s['graphics'] is True and s['overlay'] is False
 d.board_type='yes';s=g.snapshot(d,'fixture-provider');assert s['inputMode']=='eboard' and s['yourMove'] is False and s['legalMoves']==[];assert g.prepare(d,'fixture-provider',r) is None
 d.board_type='no';board_type[0]='yes';assert g.snapshot(d,'fixture-provider')['yourMove'] is False
 board_type[0]='no';game.pop();state.user_move_revision+=1;assert g.snapshot(d,'fixture-provider')['moves']==['e2e4']
 game.reset();state.game_generation+=1;assert g.snapshot(d,'fixture-provider')['moves']==[]
 game.set_fen('7k/6Q1/6K1/8/8/8/8/8 b - - 0 1');s=g.snapshot(d,'fixture-provider');assert s['gameOver'] and not s['yourMove']
 assert g.snapshot(d,None) is None
 print('PASS: real python-chess legal e4 Nc6 full history, clock, independent Graphics/Overlay, lease once, physical EBoard and NOEBOARD disagreement fail closed, takeback/new game, ending.')
if __name__=='__main__':test()
