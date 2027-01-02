"""Deterministic tests of paper-engine handoff timing; no browser/device required."""
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
import runpy,sys,types

class PresentationTest(TestCase):
    def setUp(self):
        self.now=0
        self.sent=[]
        self.messages=[]
        test=self
        class Bus:
            @classmethod
            def new(cls,name):return cls()
            def postMessage(self,m):test.messages.append(m)
        mocks={
            "historic_host":types.SimpleNamespace(send=lambda *a:self.sent.append(a)),
            "js":types.SimpleNamespace(BroadcastChannel=Bus,Object=types.SimpleNamespace(fromEntries=None),
                performance=types.SimpleNamespace(now=lambda:self.now),setInterval=lambda *a:1,clearInterval=lambda *a:None),
            "pyodide.ffi":types.SimpleNamespace(create_proxy=lambda x:x,to_js=lambda x,**kw:x),
        }
        with patch.dict(sys.modules,mocks):
            self.P=runpy.run_path(str(Path(__file__).resolve().parents[1]/"app/packages/python/host_paper.py"))["Presentation"]
        self.p=self.P("turo")
        self.p.offer("bestmove e2e4","trace")
    def ack(self,kind="hold",manual=False,ident=None):
        data=types.SimpleNamespace(id=ident or self.p.held["id"],type=kind,manual=manual)
        self.p.answer(types.SimpleNamespace(data=data))
    def tick(self,t,manual=False):
        self.now=t;self.ack(manual=manual);self.p.watch()
    def test_auto_deadline_not_reset_by_heartbeats(self):
        for t in range(700,30000,700):self.tick(t)
        self.assertFalse(self.sent)
        self.tick(30000)
        self.assertEqual(self.sent,[("turo","bestmove e2e4")])
        self.p.release();self.assertEqual(len(self.sent),1)
    def test_manual_wait_preserved_and_final_bounded(self):
        for t in range(700,121000,700):self.tick(t,manual=True)
        self.assertFalse(self.sent)
        end=self.now;self.tick(end+700,manual=False)
        for t in range(end+1400,end+30700,700):self.tick(t)
        self.assertFalse(self.sent)
        self.tick(end+30700)
        self.assertEqual(len(self.sent),1)
    def test_absent_or_dead_renderer_releases(self):
        self.now=1501;self.p.watch();self.assertEqual(len(self.sent),1)
        self.p.offer("bestmove d2d4","trace");self.tick(2000,True)
        self.now=5001;self.p.watch();self.assertEqual(self.sent[-1],("turo","bestmove d2d4"))
    def test_session_and_cancel(self):
        old=self.p.held["id"];self.p.drop()
        self.p.offer("bestmove g1f3","trace");self.ack("done",ident=old)
        self.assertFalse(self.sent);self.ack("done");self.assertEqual(self.sent,[("turo","bestmove g1f3")])
        q=self.P("turo");q.offer("bestmove e2e4","trace");self.assertNotEqual(q.held["id"],old)

if __name__=="__main__":main()
