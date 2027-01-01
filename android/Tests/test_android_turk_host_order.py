"""Exercise the real Android startup/transport logic against actual bundled upstream filter."""
import asyncio, ast, configparser, enum, pathlib, sys, tempfile, types, unittest, tarfile, functools, os
from unittest.mock import patch
from types import SimpleNamespace as N
import chess, chess.engine
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app/src/main/python'))
PAYLOAD=pathlib.Path(os.environ.get('PICOCHESS_TEST_CORE_PAYLOAD',ROOT/'app/src/main/assets/picochess-core.payload'))
@functools.lru_cache(maxsize=3)
def core_text(name):
 with tarfile.open(PAYLOAD,'r:gz') as archive:return archive.extractfile(name).read()
from android_turk_order import TurkCapture,physical_context,invalidate_obsolete_owner
from android_viewer_capabilities import resolve,engine_has,historic_protocol
# Test identities are arbitrary and not present in the host implementation.
STANDALONE_ID='oex:org.example.chess.turk:libany.so'
BUNDLED_ID='oex:org.example.chess.collection:libanother.so'
CAPS=frozenset(('presentation-order-v1','native-graphics-follows-overlay-v1'))
PIONEER_CAPS=frozenset(('heritage-renderer-v1','structured-position-telemetry-v1','native-graphics-follows-overlay-v1'))
from android_options_bridge import EngineOptionsBridge
import android_uci
PROFILE='[Default]\nShow Artwork = true\nOverlay = true\n\n'+''.join(f'[{elo} {mode}]\nShow Artwork = {enabled}\nOverlay = {enabled}\n\n' for elo in (1200,1500,1800,2100,2400) for mode,enabled in (('Artwork','true'),('UCI','false')))
class EBoard(enum.Enum):NOEBOARD=0;EVO=1
class GateTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.file=(pathlib.Path(self.tmp.name)/'turk').resolve();self.file.touch();self.wire=[];self.forward=[];self.fail=False;self.provider=STANDALONE_ID;self.signed=True
  self.capture=TurkCapture(asyncio.get_running_loop(),self.forward.append)
  if not PAYLOAD.is_file():self.skipTest('Prepare the upstream core payload first')
  tree=ast.parse(core_text('uci/engine.py'));func=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='filter_options');mod=ast.Module(body=[func],type_ignores=[]);space={'chess':chess,'Mapping':dict,'Any':object};exec(compile(mod,'signed-core-filter','exec'),space)
  test=self
  class UciEngine:
   filter_options=space['filter_options']
   async def _force_kill_transport(self):pass
   def get_file(self):return str(test.file)
   async def startup(self,opts,rating=None):
    # Mock native configure, with the Android-installed real filter. Even if
    # the engine advertises Overlay, it cannot receive this host-only option.
    wire=self.filter_options(opts,self.engine.options)
    for k,v in wire.items():
     line=f'setoption name {k} value {v}';test.wire.append(line);test.capture.input((line+'\n').encode())
    return not test.fail
  engine_module=types.ModuleType('uci.engine');engine_module.UciEngine=UciEngine;engine_module.CooperativeUciProtocol=object;engine_module.PlayingContinuousAnalysis=object
  depth=types.ModuleType('android_depth_limit');depth.install_depth_limit=lambda *a:None
  util=types.ModuleType('dgt.util');util.EBoard=EBoard
  pgn=types.ModuleType('pgn');pgn.ModeInfo=N(get_eboard_type=lambda:self.daemon.board_type,get_game_ending=lambda:'*')
  modules={'uci':types.ModuleType('uci'),'uci.engine':engine_module,'android_depth_limit':depth,'dgt':types.ModuleType('dgt'),'dgt.util':util,'pgn':pgn}
  self.patch=patch.dict(sys.modules,modules);self.patch.start();self.addCleanup(self.patch.stop)
  imports=N(launch_id_for=lambda path:self.provider if path==self.file else None,overlay_for=lambda *a:'true',artwork_for=lambda *a:True,caps={},menu=None)
  launcher=N(viewerLevelConfig=lambda _:PROFILE if self.signed else None,viewerIsHeritage=lambda _:True)
  android_uci.install(launcher,[str(pathlib.Path(self.tmp.name)/'bundled')],imports)
  bridge=EngineOptionsBridge(self.tmp.name,launcher,pathlib.Path(self.tmp.name)/'bundled',imports)
  class Provider:
   @classmethod
   def init(cls):pass
  bridge._provider=lambda:Provider;bridge.install(UciEngine)
  self.engine=UciEngine();self.engine.file=str(self.file);self.engine.engine=N(options={'Show Artwork':N(type='check'),'Overlay':N(type='check')});self.engine.transport=N(_historic=self.capture);self.engine._android_heritage_view=True;self.engine._android_viewer_capabilities=CAPS
  self.state=N(game=chess.Board(),interaction_mode=N(name='NORMAL'),play_mode=N(name='USER_BLACK'),variant='chess',game_declared=False,game_generation=1,engine_search_revision=17,done_computer_fen=None,dgtmenu=N(inside_main_menu=lambda:False),is_not_user_turn=lambda:True,_android_lifecycle=N(gated=False))
  self.daemon=N(state=self.state,board_type=EBoard.EVO,engine=self.engine,online_mode=lambda:False,pgn_mode=lambda:False,emulation_mode=lambda:False)
  self.capture.probe=lambda:physical_context(self.daemon,self.provider)
  def functions(path,names):
   tree=ast.parse(core_text(path));nodes=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in names];scope={};exec(compile(ast.Module(body=nodes,type_ignores=[]),'exact-signed-core','exec'),scope);return scope
  policy=functions('move_policy.py',{'analysis_event_matches_position','engine_move_event_matches_state'})
  owner=functions('mainloop.py',{'_invalidate_engine_search_results'})
  self.accepts=policy['engine_move_event_matches_state'];self.daemon._invalidate_engine_search_results=lambda:owner['_invalidate_engine_search_results'](self.daemon)
  self.capture.invalidate_owner=lambda generation,revision:invalidate_obsolete_owner(self.daemon,self.capture,generation,revision)
  self.addCleanup(self.capture.discard)
  self.config=configparser.ConfigParser();self.config.optionxform=str;self.config.read_string(PROFILE)
 async def launch(self,level):return await self.engine.startup(dict(self.config[level]))
 def visible_order(self):
  self.capture.visible(True);self.assertTrue(self.capture.set_visible(True));self.assertTrue(self.capture.set_order(True))
 def go(self):
  self.capture.input(b'position startpos\ngo wtime 300000 btime 300000\n');self.capture.handle(b'bestmove e2e4\n')
 async def test_artwork_levels_enable_host_without_overlay_wire(self):
  for level in ('Default','1200 Artwork','1500 Artwork','1800 Artwork','2100 Artwork','2400 Artwork'):
   with self.subTest(level=level):
    self.assertTrue(await self.launch(level));self.assertTrue(self.engine._android_show_artwork);self.assertTrue(self.capture.snapshot()['capable']);self.assertTrue(self.capture.host_artwork)
  self.assertTrue(any(x=='setoption name Show Artwork value true' for x in self.wire));self.assertFalse(any('name Overlay' in x for x in self.wire))
 async def test_signed_uci_graphics_off_and_native_traffic_cannot_enable_host(self):
  self.assertTrue(await self.launch('1200 UCI'));self.assertFalse(self.capture.snapshot()['capable']);self.capture.input(b'setoption name Overlay value true\nsetoption name Show Artwork value true\n');self.assertFalse(self.capture.snapshot()['capable']);self.assertFalse(self.capture.set_visible(True));self.assertFalse(self.capture.set_order(True))
  self.assertTrue(await self.engine.startup({'Show Artwork':'true','Overlay':'false'}));self.assertFalse(self.capture.snapshot()['capable'])
  self.assertTrue(await self.engine.startup({'Show Artwork':'false','Overlay':'true'}));self.assertFalse(self.capture.snapshot()['capable'])
 async def test_physical_no_board_pause_and_nonplaying_context(self):
  await self.launch('1800 Artwork');self.assertTrue(self.capture.capable());self.daemon.board_type=EBoard.NOEBOARD;self.assertFalse(self.capture.capable());self.daemon.board_type=EBoard.EVO;self.state._android_lifecycle.gated=True;self.assertFalse(self.capture.capable());self.state._android_lifecycle.gated=False;self.state.interaction_mode.name='ANALYSIS';self.assertFalse(self.capture.capable());self.state.interaction_mode.name='NORMAL';self.assertTrue(self.capture.capable());self.engine._android_heritage_view=False;self.assertFalse(self.capture.capable())
 async def test_order_gate_holds_legal_move_then_ack_or_pause_releases_once(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();self.assertEqual(self.forward,[]);proposal=self.capture.snapshot()['proposal'];self.assertEqual(proposal['move'],'e2e4');self.assertTrue(self.capture.acknowledge(proposal['id']));self.assertEqual(self.forward,[b'bestmove e2e4\n']);self.assertFalse(self.capture.acknowledge(proposal['id']));self.visible_order();self.go();self.state._android_lifecycle.gated=True;self.capture.watchdog();self.assertEqual(self.forward,[b'bestmove e2e4\n']*2)
 async def test_reconfigure_and_failed_start_release_and_hide_without_duplicate(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();self.assertTrue(self.capture.pending);await self.launch('1800 UCI');self.assertFalse(self.capture.capable());self.assertFalse(self.capture.render_visible);self.assertEqual(self.forward,[b'bestmove e2e4\n']);self.assertIsNone(self.capture.pending);await self.launch('2100 Artwork');self.visible_order();self.go();self.fail=True;self.assertFalse(await self.launch('2400 Artwork'));self.assertFalse(self.capture.capable());self.assertEqual(self.forward,[b'bestmove e2e4\n']*2)
 async def test_view_exit_stop_and_quit_preserve_existing_event_order(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();self.capture.visible(False);self.assertEqual(self.forward,[b'bestmove e2e4\n']);self.visible_order();self.go();self.capture.input(b'stop\n');self.assertEqual(self.forward,[b'bestmove e2e4\n']*2);self.visible_order();self.go();self.capture.input(b'quit\n');self.assertIsNone(self.capture.pending);self.assertEqual(self.forward,[b'bestmove e2e4\n']*2)
 async def test_trusted_capability_not_provider_name_and_untrusted_refused(self):
  for provider in (STANDALONE_ID,BUNDLED_ID):
   self.provider=provider;await self.launch('1800 Artwork');self.assertTrue(self.capture.capable(),provider)
  self.engine._android_viewer_capabilities=frozenset();self.assertFalse(self.capture.capable());self.assertIsNone(physical_context(self.daemon,self.provider))
  self.engine._android_viewer_capabilities=CAPS;self.engine._android_heritage_view=False;self.assertFalse(self.capture.capable())
  launcher=N(viewerCapabilities=lambda _:','.join(sorted(CAPS)))
  self.assertEqual(resolve(launcher,'oex:org.example:libarbitrary.so'),CAPS)
  self.assertFalse(resolve(launcher,'untrusted:org.example:libarbitrary.so'))
  launcher.viewerCapabilities=lambda _:'';self.assertFalse(resolve(launcher,STANDALONE_ID))
 async def test_generic_signed_viewer_canonical_show_artwork_and_overlay_remain_independent(self):
  self.provider='oex:org.example.engine:libdifferent_engine.so';self.engine.transport._historic=None;self.engine._android_viewer_capabilities=frozenset()
  self.assertTrue(await self.engine.startup({'Graphics':'true','Overlay':'false'}));self.assertIn('setoption name Show Artwork value true',self.wire);self.assertFalse(self.engine._android_show_artwork)
  self.wire.clear();self.assertTrue(await self.engine.startup({'Artwork':'false','Overlay':'true'}));self.assertIn('setoption name Show Artwork value false',self.wire);self.assertFalse(self.engine._android_show_artwork)
  self.wire.clear();self.assertTrue(await self.engine.startup({'PicoChess_AndroidArtwork':'true','Graphics':'false','Overlay':'true'}));self.assertIn('setoption name Show Artwork value false',self.wire);self.assertFalse(self.engine._android_show_artwork)
  self.wire.clear();self.assertTrue(await self.engine.startup({'PicoChess_AndroidArtwork':'false','Graphics':'true','Overlay':'true'}));self.assertIn('setoption name Show Artwork value true',self.wire);self.assertTrue(self.engine._android_show_artwork)
  self.wire.clear();self.signed=False;self.assertTrue(await self.engine.startup({'Graphics':'true','Overlay':'true'}));self.assertFalse(any('Show Artwork' in x for x in self.wire))
  self.signed=True;self.wire.clear();self.engine.engine.options['Show Artwork'].type='string';self.assertTrue(await self.engine.startup({'Graphics':'true','Overlay':'true'}));self.assertFalse(any('Show Artwork' in x for x in self.wire))
 async def test_actual_transport_requires_verified_heritage_and_pioneer_capture_flag(self):
  import threading
  class Child:
   def __init__(self):self.stopped=threading.Event()
   def read(self,fd):self.stopped.wait(1);return b''
   def waitForExit(self):self.stopped.wait(1);return 0
   def stop(self,force):self.stopped.set()
   def writeUtf8(self,data):pass
  class Protocol:
   def connection_made(self,t):pass
   def pipe_data_received(self,fd,data):pass
   def process_exited(self):pass
   def connection_lost(self,e):pass
  transports=[]
  try:
   for provider,verified,caps,expected in [(STANDALONE_ID,True,CAPS,True),(BUNDLED_ID,True,CAPS,True),(BUNDLED_ID,False,CAPS,False),('oex:org.example:libother.so',True,frozenset(),False)]:
    child=Child();t=android_uci.AndroidTransport(child,Protocol(),provider=provider,verified_heritage=verified,capabilities=caps);transports.append((child,t));self.assertEqual(isinstance(t._historic,TurkCapture),expected)
  finally:
   for child,t in transports:child.stop(True)
   await asyncio.sleep(.05)
  capture_module=types.ModuleType('android_uci_artwork');capture_module.UciArtwork=lambda **kw:kw
  with patch.dict(sys.modules,{'android_uci_artwork':capture_module}):
   p='oex:org.example.collection:libanything.so'
   signed=N(viewerNeedsTelemetry=lambda _:True,viewerLevelConfig=lambda _:PROFILE,viewerIsHeritage=lambda _:True)
   self.assertEqual(android_uci.create_artwork_capture(signed,p,PIONEER_CAPS),{'pioneer_fun':True})
   self.assertEqual(android_uci.create_artwork_capture(signed,p,frozenset()),{'pioneer_fun':False})
   signed.viewerLevelConfig=lambda _:None;self.assertIsNone(android_uci.create_artwork_capture(signed,p))
 async def test_exact_core_rejects_same_fen_new_generation_and_drains_once(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();oldrev=self.state.engine_search_revision;oldfen=self.state.game.fen();self.assertTrue(self.accepts(oldfen,oldfen,oldrev,oldrev,None));self.state.game_generation+=1
  self.capture.watchdog();self.assertEqual(self.state.engine_search_revision,oldrev+1);self.assertEqual(self.forward,[b'bestmove e2e4\n']);self.assertIsNone(self.capture.pending);self.assertFalse(self.accepts(oldfen,oldfen,oldrev,self.state.engine_search_revision,None));self.capture.watchdog();self.assertEqual(len(self.forward),1)
 async def test_immediate_bestmove_with_same_fen_new_generation_drains_and_invalidates(self):
  await self.launch('1800 Artwork');self.visible_order();self.capture.input(b'position startpos\ngo wtime 300000 btime 300000\n');rev=self.state.engine_search_revision;fen=self.state.game.fen();self.state.game_generation+=1
  self.capture.handle(b'bestmove e2e4\n');self.assertEqual(self.state.engine_search_revision,rev+1);self.assertEqual(self.forward,[b'bestmove e2e4\n']);self.assertFalse(self.accepts(fen,fen,rev,rev+1,None));self.assertIsNone(self.capture.pending)
  self.capture.input(b'go movetime 1000\n');rev=self.state.engine_search_revision;self.capture.handle(b'bestmove e2e4\n');self.assertEqual(self.state.engine_search_revision,rev);self.assertTrue(self.accepts(fen,fen,rev,rev,None));self.assertEqual(len(self.forward),2)
  self.capture.input(b'go movetime 1000\n');self.state.game_generation+=1;self.state.engine_search_revision+=1;rev=self.state.engine_search_revision;self.capture.handle(b'bestmove e2e4\n');self.assertEqual(self.state.engine_search_revision,rev);self.assertEqual(len(self.forward),3)
  self.capture.input(b'go movetime 1000\n');self.state.game_generation+=1;self.daemon.engine=N(transport=N(_historic=None));self.capture.handle(b'bestmove e2e4\n');self.assertEqual(self.state.engine_search_revision,rev);self.assertEqual(len(self.forward),4)
 async def test_replaced_apk_snapshot_cannot_bind_metadata_to_existing_child(self):
  provider='oex:org.example:libarbitrary.so'
  def query(revisions):
   launcher=N(engineRevision=lambda _:next(revisions),viewerIsHeritage=lambda _:True,viewerCapabilities=lambda _:','.join(CAPS),viewerNeedsTelemetry=lambda _:False)
   return android_uci.bound_viewer(launcher,provider,'old')
  self.assertEqual(query(iter(['old','old'])),(True,CAPS,None));self.assertEqual(query(iter(['new','new'])),(False,frozenset(),None));self.assertEqual(query(iter(['old','new'])),(False,frozenset(),None));self.assertEqual(query(iter(['old'])),(False,frozenset(),None))
 async def test_exact_core_valid_or_already_stale_revision_and_replacement_owner(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();rev=self.state.engine_search_revision;fen=self.state.game.fen();self.capture.release();self.assertEqual(self.state.engine_search_revision,rev);self.assertTrue(self.accepts(fen,fen,rev,rev,None));self.assertEqual(len(self.forward),1)
  self.visible_order();self.go();self.state.game_generation+=1;self.state.engine_search_revision+=1;newrev=self.state.engine_search_revision;self.capture.watchdog();self.assertEqual(self.state.engine_search_revision,newrev);self.assertFalse(self.accepts(fen,fen,rev,newrev,None));self.assertEqual(len(self.forward),2)
  self.visible_order();self.go();self.state.game_generation+=1;replacement=N(transport=N(_historic=None));self.daemon.engine=replacement;self.capture.release();self.assertEqual(self.state.engine_search_revision,newrev);self.assertEqual(len(self.forward),3);self.assertIsNone(self.capture.pending)
 async def test_exact_core_fen_and_pending_reject_and_pause_still_drains(self):
  await self.launch('1800 Artwork');self.visible_order();self.go();rev=self.state.engine_search_revision;before=self.state.game.fen();self.state.game.push_uci('d2d4');after=self.state.game.fen();self.capture.watchdog();self.assertEqual(self.state.engine_search_revision,rev);self.assertFalse(self.accepts(before,after,rev,rev,None));self.assertFalse(self.accepts(before,before,rev,rev,before));self.assertEqual(len(self.forward),1)
 async def test_verified_pioneer_preserves_legacy_effective_overlay_policy(self):
  self.provider='oex:org.example.any:libany.so';self.engine.transport._historic=None;self.engine._android_viewer_capabilities=PIONEER_CAPS
  self.assertTrue(await self.engine.startup({'Graphics':'true','Overlay':'false'}));self.assertIn('setoption name Show Artwork value false',self.wire);self.assertFalse(self.engine._android_show_artwork)
  self.wire.clear();self.assertTrue(await self.engine.startup({'Graphics':'true','Overlay':'true'}));self.assertIn('setoption name Show Artwork value true',self.wire);self.assertTrue(self.engine._android_show_artwork)
  self.assertTrue(engine_has(self.engine,'native-graphics-follows-overlay-v1'));self.assertEqual(historic_protocol({'historical-trace-v1','paper-trace-v1'}),'turochamp');self.assertIsNone(historic_protocol({'historical-trace-v1','paper-trace-v1','reason-trace-v1'}))
if __name__=='__main__':unittest.main(verbosity=2)
