"""Accepted board gestures route through generic OEX/MAME visibility only."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app/src/main/python'))
import android_engine_view

class GestureRouting(unittest.IsolatedAsyncioTestCase):
    async def test_only_active_opted_in_oex_or_visible_retro_receives_gesture(self):
        calls=[]
        class Loop:
            def emulation_mode(self):return self.retro
        imports=N(launch_id_for=lambda file:'oex:example:libengine.so' if str(file)=='registered' else None)
        launcher=N(toggleOexArtwork=lambda provider:calls.append(provider),toggleRetroArtwork=lambda:calls.append('retro'))
        android_engine_view.install_gesture(Loop,imports,launcher)
        owner=Loop();owner.retro=False
        options={'Overlay':'true'}
        owner.engine=N(file='registered',get_pgn_options=lambda:options)
        owner.state=N(dgtmenu=N(get_engine_rdisplay=lambda:True))
        await owner.switch_artwork_window()
        self.assertEqual(calls,['oex:example:libengine.so'])
        options['Overlay']='false';await owner.switch_artwork_window()
        owner.engine.file='unregistered';options['Overlay']='true';await owner.switch_artwork_window()
        self.assertEqual(len(calls),1)
        owner.retro=True;await owner.switch_artwork_window()
        self.assertEqual(calls[-1],'retro')
        owner.state.dgtmenu.get_engine_rdisplay=lambda:False
        await owner.switch_artwork_window();self.assertEqual(len(calls),2)

if __name__=='__main__':unittest.main()
