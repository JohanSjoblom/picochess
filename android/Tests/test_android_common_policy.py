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

  # Private provider telemetry is opaque to the Android host.
  a=UciArtwork();a.feed("out",b'info string provider-private {"state":1}\n')
  assert a.snapshot().get("lines",[])==[]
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
