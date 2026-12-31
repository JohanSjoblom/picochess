import json,tempfile,unittest,zipfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from pathlib import Path
from tornado import web
from tornado.testing import AsyncHTTPTestCase
from android_pgn import PgnBridge,PgnImportError
class Route(AsyncHTTPTestCase):
 def get_app(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);base=Path(self.tmp.name)/'core';base.mkdir();eng=base/'engines';eng.mkdir();self.bridge=PgnBridge(base,base,eng,eng/'stockfish');self.refreshed=0
  def refresh(_):self.refreshed+=1
  self.bridge.refresh=refresh;app=web.Application();self.bridge.routes(app,object());return app
 def test_empty_post_contract(self):
  path='/android/pgn/import';self.assertEqual(self.fetch(path,method='POST',body='bad').code,400);self.assertEqual(self.fetch(path,method='POST',body='').code,404)
  self.bridge.inbox.mkdir();upload=self.bridge.inbox/'upload.zip'
  with zipfile.ZipFile(upload,'w') as archive:archive.writestr('Test.pgn','[Event "Neutral fixture"]\n[Result "*"]\n\n1. e4 e5 *\n')
  reply=self.fetch(path,method='POST',body='');self.assertEqual(reply.code,200,reply.body);self.assertEqual(json.loads(reply.body),dict(games=1,audio=0,indexes=0,levels=6));self.assertEqual(self.refreshed,1);self.assertFalse(upload.exists());self.assertIn('Test',self.bridge.levels());self.assertEqual(self.bridge.levels()['Test']['Analysis'],'false');self.assertEqual(reply.headers['Cache-Control'],'no-store');print('PASS actual Tornado empty native POST 400 body /404 no staged file/200 valid staged ZIP, catalog refresh and cleanup')
 def test_malformed_archives(self):
  for bad in ([('../escape.pgn','x')],[('A.pgn','x'),('a.pgn','x')],[('engine.exe','x')],[('pgn_audio/x.pgn','x')]):
   with self.subTest(bad=bad):
    with tempfile.TemporaryDirectory() as tmp:
     p=Path(tmp)/'bad.zip'
     with zipfile.ZipFile(p,'w') as archive:
      for name,data in bad:archive.writestr(name,data)
     with self.assertRaises(PgnImportError):self.bridge.import_zip(p)
if __name__=='__main__':unittest.main(verbosity=2)
