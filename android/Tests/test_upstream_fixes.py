from pathlib import Path
import sys,unittest,ast,types,json,tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from upstream_fixes import apply_fixes,registry

def fixes_for(name):
 return [fix for fix in registry()["fixes"] if fix["file"]==name]

def fixture(name):
 return b"\n".join(op["before"].encode() for fix in fixes_for(name) for op in fix["operations"])

class UpstreamFixes(unittest.TestCase):
 def test_old_source_gets_every_approved_fix(self):
  for name in {f["file"] for f in registry()["fixes"]}:
   fixed,report=apply_fixes(name,fixture(name)); self.assertEqual(len(report),len(fixes_for(name)))
   for fix in fixes_for(name):
    for op in fix["operations"]:self.assertIn(op["after"].encode(),fixed)
   self.assertTrue(all(r["status"]=="applied" for r in report))
 def test_already_integrated_fixes_are_not_duplicated(self):
  for name in {f["file"] for f in registry()["fixes"]}:
   fixed,_=apply_fixes(name,fixture(name));again,report=apply_fixes(name,fixed)
   self.assertEqual(fixed,again);self.assertTrue(all(r["status"]=="already_in_selected_source" for r in report))
 def test_only_remaining_upstream_fix_is_applied(self):
  name="mainloop.py";source=fixture(name);fix=fixes_for(name)[0]
  for op in fix["operations"]:source=source.replace(op["before"].encode(),op["after"].encode())
  _,report=apply_fixes(name,source)
  self.assertEqual(report[0]["status"],"already_in_selected_source");self.assertTrue(all(x["status"]=="applied" for x in report[1:]))
 def test_verified_equivalent_remains_identical(self):
  name="mainloop.py";source,_=apply_fixes(name,fixture(name));fix=next(x for x in fixes_for(name) if x["id"]=="picochess-707");op=fix["operations"][0]
  source=source.replace(op["after"].encode(),op["equivalent_after"][0].encode());again,report=apply_fixes(name,source)
  self.assertEqual(source,again);self.assertTrue(all(x["status"]=="already_in_selected_source" for x in report))
  with self.assertRaisesRegex(ValueError,"needs review"):apply_fixes(name,source+op["after"].encode())
 def test_unrecognized_source_stops_instead_of_losing_fix(self):
  for name in {f["file"] for f in registry()["fixes"]}:
   with self.assertRaisesRegex(ValueError,"needs review"):apply_fixes(name,b"changed upstream implementation")
 def test_mixed_independent_before_after_stops(self):
  for name in {f["file"] for f in registry()["fixes"]}:
   fixed,_=apply_fixes(name,fixture(name))
   for fix in fixes_for(name):
    for op in fix["operations"]:
     for recognized in [op["after"]]+op.get("equivalent_after",[]):
      source=fixed.replace(op["after"].encode(),recognized.encode())
      self.assertEqual(source,apply_fixes(name,source)[0])
      with self.assertRaisesRegex(ValueError,"mixed original/replacement anchors"):apply_fixes(name,source+b"\n"+op["before"].encode())
 def test_ambiguous_source_stops(self):
  for name in {f["file"] for f in registry()["fixes"]}:
   old=fixture(name)
   with self.assertRaisesRegex(ValueError,"needs review"):apply_fixes(name,old+b"\n"+old)
 def test_missing_approved_fix_rejects_registry(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/"registry.json"
   for fix in registry()["fixes"]:
    data=registry();data["fixes"]=[x for x in data["fixes"] if x["id"]!=fix["id"]];path.write_text(json.dumps(data))
    with self.assertRaisesRegex(ValueError,"Missing required upstream fixes"):registry(path)
 def test_unrelated_file_untouched(self):
  self.assertEqual(apply_fixes("server.py",b"other"),(b"other",[]))
 def test_node_semantics(self):
  name="uci/engine.py";old=fixture(name);fixed,_=apply_fixes(name,old)
  # The registered fragment is nested two levels in the actual function.
  for data,expected in [(old,None),(fixed,500000)]:
   src="def test(time_dict,limit):\n    if True:\n        if True:\n"+data.decode();ns={};exec(src,ns)
   limit=types.SimpleNamespace(nodes=None);ns["test"]({"nodes":"500"},limit);self.assertEqual(limit.nodes,expected)
  limit=types.SimpleNamespace(nodes=None);ns["test"]({"node":"217"},limit);self.assertEqual(limit.nodes,217)
if __name__=="__main__":unittest.main()
