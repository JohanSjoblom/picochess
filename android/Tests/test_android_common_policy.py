"""Synthetic regression for common host additions. No private engine or data needed."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
import json
from android_uci_artwork import UciArtwork
from android_oex import engine_display_names
import provider_presets as p
class CommonHostPolicy(unittest.TestCase):
 def test_common_host(self):

  state={"schema":"pico.pioneer.fun.state","rev":4,"gameId":2,"fen":"rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq e6 0 2","cfg":{"character":"fate","strength":1600,"side":"b","seed":42,"ownBook":True},"entity":{"name":"Fixture","mood":0},"thinking":False,"lastMove":{"from":12,"to":28},"evalCp":30,"event":None}
  line=("info string pico-pioneer-fun "+json.dumps(state)+"\n").encode()
  a=UciArtwork(pioneer_fun=True);a.feed("out",line[:120]);assert "pioneerFun" not in a.snapshot();a.feed("out",line[120:]);assert a.snapshot()["pioneerFun"]["entity"]==state["entity"]
  a.feed("in",b"ucinewgame\n");assert "pioneerFun" not in a.snapshot()
  a=UciArtwork();a.feed("out",line);assert "pioneerFun" not in a.snapshot()
  a=UciArtwork(pioneer_fun=True);a.feed("out",b"info string pico-pioneer-fun {}\n");assert "pioneerFun" not in a.snapshot()
  assert engine_display_names("oex:example.any:libpico_pioneer_fun.so","Pioneer Fun Chess (Arne)")[0]=="Pioneer Fun Chess"
  assert engine_display_names("oex:example.any:libother.so","Pioneer Fun Chess (Arne)")[0]=="Pioneer Fun Chess (Arne)"
  assert len(p._LEGACY_PERSONALITY_MANIFESTS)==14
  for h in p._LEGACY_PERSONALITY_MANIFESTS:
   assert p.group_for_catalog("special","id",{"provider_group":"Pico Personalities","provider_hash":h})=="Pico Personalities Legacy"
  assert p.group_for_catalog("special","id",{"provider_group":"Pico Personalities","provider_hash":"0"*64})=="Pico Personalities"
  o={"type":"combo","choices":["Calibrated","Style","Direct Style","Fixed Mix"]}
  assert p.exceptional("oex:example.generic:libtest.so","Profile","Style",o,True)=="Style"
  assert p.exceptional("oex:example.generic:libtest.so","Profile","Style",o,False) is None
  o["choices"].append("/tmp/a");assert p.exceptional("oex:example.generic:libtest.so","Profile","Style",o,True) is None
  print("PASS common Python route-adjacent telemetry, aliases, legacy grouping, closed signed Profile")
if __name__=="__main__":unittest.main()
