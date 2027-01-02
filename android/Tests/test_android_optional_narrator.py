import hashlib,io,json,sys,tarfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'packaging'))
from narrator_optional import OptionalNarratorAudit,OptionalNarratorError
class OptionalNarrator(unittest.TestCase):
 def bank(self):return {'narrator-assets/nicole-clips/manifest.json':json.dumps({'test':[{'file':'clip.ogg'}]}).encode(),'narrator-assets/nicole-clips/clip.ogg':b'OggSfixture'}
 def audit(self,files,expected):
  raw=io.BytesIO()
  with tarfile.open(fileobj=raw,mode='w') as t:
   for name,data in files.items():
    i=tarfile.TarInfo(name);i.size=len(data);t.addfile(i,io.BytesIO(data))
  raw.seek(0);a=OptionalNarratorAudit(expected)
  with tarfile.open(fileobj=raw) as t:
   for m in t:a.add(m,t)
  return a.finish()
 def hashes(self,files):return {k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
 def test_no_voice_banks(self):self.assertEqual(self.audit({},{}),0)
 def test_single_bank(self):f=self.bank();self.assertEqual(self.audit(f,self.hashes(f)),1)
 def test_hash_missing_or_changed(self):
  f=self.bank();h=self.hashes(f);f['narrator-assets/nicole-clips/clip.ogg']=b'OggSother'
  with self.assertRaises(OptionalNarratorError):self.audit(f,h)
  with self.assertRaises(OptionalNarratorError):self.audit(f,{})
 def test_missing_clip(self):
  f=self.bank();del f['narrator-assets/nicole-clips/clip.ogg']
  with self.assertRaises(OptionalNarratorError):self.audit(f,self.hashes(f))
 def test_extra_clip_even_if_hash_declared(self):
  f=self.bank();f['narrator-assets/nicole-clips/extra.ogg']=b'OggSother'
  with self.assertRaises(OptionalNarratorError):self.audit(f,self.hashes(f))
 def test_non_ogg_even_if_hash_declared(self):
  f=self.bank();f['narrator-assets/nicole-clips/clip.ogg']=b'not ogg'
  with self.assertRaises(OptionalNarratorError):self.audit(f,self.hashes(f))
 def test_bad_index(self):
  f=self.bank();f['narrator-assets/nicole-clips/manifest.json']=b'{"topic":[{"file":"../clip.ogg"}]}'
  with self.assertRaises(OptionalNarratorError):self.audit(f,self.hashes(f))
if __name__=='__main__':unittest.main()
