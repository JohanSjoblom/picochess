"""Narrow exact-identity preset compatibility, no private engine required."""
from pathlib import Path
from types import SimpleNamespace as N
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'app/src/main/python'))
from android_custom_levels import EngineSchema
from provider_presets import compile_presets,PIONIER,PIONIER_ARTWORK
class PionierPresets(unittest.TestCase):
 def test_exact_signed_ids_only(self):
  for ident in (PIONIER,PIONIER_ARTWORK,'oex:example.unapproved:libpico_python_pioneer07.so'):
   protocol=N(id={'name':'Pionier 0.7','author':'fixture'},options={x:N(name=x,type='check',default=True,min=None,max=None,var=[]) for x in ('Historical Model','Safety Net')})
   schema=EngineSchema.from_protocol('provider-preset','fixture-revision',protocol)
   self.assertTrue(all(x['readonly'] for x in schema.options))
   manifest={'version':1,'id':ident,'group':'Computational Chess Milestones','levels':[{'name':'Model','options':{'Historical Model':True,'Safety Net':False}}]}
   for approved in (False,True):
    _,levels,errors=compile_presets(ident,schema,manifest,approved=approved)
    if approved and ident in (PIONIER,PIONIER_ARTWORK):
     self.assertEqual(levels,{'Model':{'Historical Model':'true','Safety Net':'false'}});self.assertFalse(errors)
    else:self.assertFalse(levels);self.assertTrue(errors)
   manifest['levels'][0]['options']['Historical Model']='true';_,levels,errors=compile_presets(ident,schema,manifest,approved=True);self.assertFalse(levels);self.assertTrue(errors)
if __name__=='__main__':unittest.main()
