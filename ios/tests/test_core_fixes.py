"""Registry must fail closed on partial and ambiguous upstream integration."""
from pathlib import Path
import sys
import unittest
from textwrap import dedent
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import core_fixes as c

class RegistryTest(unittest.TestCase):
    def patch(self,old,new,text):
        with patch.dict(c.FIXES,{"test.py":((old,new),)}):
            return c.patch_core("test.py",text)
    def test_apply_and_idempotent(self):
        self.assertEqual(self.patch("old","new","old"),"new")
        self.assertEqual(self.patch("old","new","new"),"new")
    def test_mixed_and_duplicate_rejected(self):
        for text in ("new\nold","old\nnew","new\nnew","old\nold","unrelated"):
            with self.subTest(text=text),self.assertRaises(ValueError):
                self.patch("old","new",text)
    def test_contained_anchor_not_mistaken_for_duplicate(self):
        old="old";new="old with correction"
        self.assertEqual(self.patch(old,new,new),new)
        for text in (new+"\nold","old\n"+new,new+"\n"+new):
            with self.subTest(text=text),self.assertRaises(ValueError):
                self.patch(old,new,text)

    def test_nodes_protocol_706(self):
        code=dedent(c.NODE_LIMIT[0][1])
        for tc,expected in (({"nodes":25},25000),({"node":25},25),({"nodes":0,"node":17},17),({},None)):
            with self.subTest(tc=tc):
                limit=SimpleNamespace(nodes=None)
                exec(code,{},{"time_dict":tc,"limit":limit})
                self.assertEqual(limit.nodes,expected)
    def test_stale_analysis_707_after_search_has_finished(self):
        code=dedent(c.STALE_ANALYSIS[0][1])
        for plays,user_turn,expected in ((True,False,False),(True,True,True),(False,False,True)):
            with self.subTest(plays=plays,user_turn=user_turn):
                state=SimpleNamespace(is_user_turn=lambda:user_turn)
                self_stub=SimpleNamespace(state=state,eng_plays=lambda:plays,is_coach_analyser=lambda:False)
                env={"self":self_stub}
                exec(code,{},env)
                self.assertEqual(env["result"],expected)

if __name__=="__main__":unittest.main()
