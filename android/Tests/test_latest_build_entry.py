from pathlib import Path
import os,subprocess,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
class LatestBuildEntry(unittest.TestCase):
 def test_normal_builder_delegates_once_and_guard_enters_real_builder(self):
  with tempfile.TemporaryDirectory() as work:
   root=Path(work);builder=root/'Original-APK bauen.command';builder.write_bytes((ROOT/builder.name).read_bytes());builder.chmod(0o755)
   updater=root/'Johan-Update prüfen und bauen.command'
   updater.write_text('''#!/bin/bash
set -eu
[ "$1" = --build-latest ]
printf 'delegate\\n' >> "$TEST_LOG"
PICOCHESS_UPSTREAM_UPDATE_IN_PROGRESS=1 './Original-APK bauen.command'
''');updater.chmod(0o755)
   env={**os.environ,'ANDROID_HOME':str(root/'no-sdk'),'TEST_LOG':str(root/'calls')}
   # No SDK exists: the real build branch must be reached exactly once and
   # stop at its ordinary prerequisite check, without recursion or any fetch.
   result=subprocess.run([str(builder)],cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
   self.assertEqual(result.returncode,2,result.stderr.decode())
   self.assertEqual((root/'calls').read_text(),'delegate\n')
   self.assertIn('Gradle 8.13',result.stdout.decode())
class Promotion(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name)
  self.project=self.root/'Quellcode'/'android'/'android'
  self.candidate=self.root/'Build-Quellen'/'android'/'latest'/'android'
  for base in (self.project,self.candidate):
   for name in ('backend/stage_core.py','app/build.gradle'):
    path=base/name;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('old' if base==self.project else 'new')
  self.payload=self.candidate/'app/src/main/assets/picochess-core.payload'
  self.payload.parent.mkdir(parents=True)
  self.payload.write_bytes(b'packed')
  self.apk=self.candidate/'Testbuilds/test.apk'
  self.apk.parent.mkdir()
  self.apk.write_bytes(b'signed fixture')
  self.raw=self.candidate/'app/build/outputs/apk/debug/app-debug.apk'
  self.raw.parent.mkdir(parents=True)
  self.raw.write_bytes(self.apk.read_bytes())
  script=(ROOT/'Johan-Update prüfen und bauen.command').read_text()
  self.block=script.split('"$python" - "$project" "$neutral_output" <<\'PY\'\n',1)[1].split('\nPY\n',1)[0]
 def promote(self,neutral,guard=False):
  import sys
  env=dict(os.environ)
  if guard: env["PICOCHESS_SOURCE_GUARD"]="fixture"
  else: env.pop("PICOCHESS_SOURCE_GUARD",None)
  return subprocess.run([sys.executable,'-c',self.block,str(self.project),str(self.candidate.parent) if neutral else ''],cwd=self.candidate,env=env,capture_output=True,text=True,timeout=10)
 def test_first_non_neutral_promotion_creates_missing_output(self):
  (self.project/'app/src/main/assets').mkdir(parents=True)
  self.assertFalse((self.project/'Testbuilds').exists())
  result=self.promote(False)
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual((self.project/'Testbuilds/test.apk').read_bytes(),self.apk.read_bytes())
  self.assertEqual((self.project/'app/build/outputs/apk/debug/app-debug.apk').read_bytes(),self.apk.read_bytes())
  self.assertEqual((self.project/'app/src/main/assets/picochess-core.payload').read_bytes(),self.payload.read_bytes())
  self.assertEqual((self.project/'backend/stage_core.py').read_text(),'new')
 def test_neutral_promotion_leaves_only_source_in_public_tree(self):
  before={x.relative_to(self.project) for x in self.project.rglob('*') if x.is_file()}
  result=self.promote(True)
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(before,{x.relative_to(self.project) for x in self.project.rglob('*') if x.is_file()})
  self.assertEqual((self.project/'backend/stage_core.py').read_text(),'new')
  self.assertTrue(self.apk.is_file())
  self.assertTrue(self.payload.is_file())
 def test_existing_apk_is_not_overwritten(self):
  dest=self.project/'Testbuilds/test.apk';dest.parent.mkdir()
  dest.write_bytes(b'previous')
  result=self.promote(False)
  self.assertNotEqual(result.returncode,0)
  self.assertEqual(dest.read_bytes(),b'previous')
  self.assertEqual((self.project/'backend/stage_core.py').read_text(),'old')
 def test_guarded_promotion_requires_and_preserves_build_proof(self):
  (self.project/'app/src/main/assets').mkdir(parents=True)
  result=self.promote(False,guard=True)
  self.assertNotEqual(result.returncode,0)
  self.assertEqual((self.project/'backend/stage_core.py').read_text(),'old')
  self.assertFalse((self.project/'Testbuilds/test.apk').exists())
  proof=self.raw.with_suffix('.source-proof.json');proof.write_text('fixture proof')
  result=self.promote(False,guard=True)
  self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual((self.project/'app/build/outputs/apk/debug/app-debug.source-proof.json').read_text(),'fixture proof')
if __name__=='__main__':unittest.main()
