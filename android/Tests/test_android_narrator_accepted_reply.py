"""Synthetic Android WebView ACK/ownership regression; no private recordings required."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace as N
import chess
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'packaging/narrator'))
import piconarrator as pn
import dialogue_sequence as ds
import commentator_audio as ca

class Settings:
    data={'voice':'fixture','narrator':True,'output':'voice'}
    def read_text(self):return json.dumps(self.data)
pn.SETTINGS=Settings()

class Fixture:
    def __init__(self):
        game=chess.Board();game.push_san('e4');self.game=game;self.reply=game.parse_san('e5');self.fen=game.fen()
        self.state=N(game=game,game_generation=1,user_move_revision=3,interaction_mode='NORMAL',play_mode='USER_WHITE',variant='chess',done_computer_fen=None,done_move=None,position_mode=False,takeback_active=False,automatic_takeback=False,game_declared=False)
        self.daemon=N(state=self.state,engine=object(),online_mode=lambda:False,pgn_mode=lambda:False)
        self.guard=pn.confirmed_reply_guard(self.daemon,game,1)
    def strict(self):return self.game.fen()==self.fen and not self.state.done_computer_fen
    def announce(self):
        expected=self.game.copy();expected.push(self.reply);self.state.done_move=self.reply;self.state.done_computer_fen=expected.board_fen()
        assert not self.strict() and self.guard()
    def ack(self):
        self.game.push(self.reply);self.state.done_move=None;self.state.done_computer_fen=None
        assert not self.strict() and self.guard()
    def clip(self,pair=False):
        selected=pn.SETTINGS.data['voice'];finish=lambda:self.guard() and pn.SETTINGS.data['voice']==selected
        clip=pn.Clip('fixture-a.ogg',self.strict,0.,'fixture',parts=(('fixture-a.ogg',.1),('fixture-b.ogg',.1)) if pair else (),dialogue_id='fixture-pair' if pair else None,finish=finish)
        assert clip.still_current();return clip.released()

class Client:
    def __init__(self,game,break_kind=None):
        self.game=game;self.events=[];self.common_queue=asyncio.Queue();self.low_time=False;self.break_kind=break_kind;self.encoded=[];self.speed_factor=1.;self.web_audio_emitter=self.emit
    def _should_emit_web_audio(self):return True
    def _encode_voice_file_for_web(self,path,speed):
        self.encoded.append(path);return {'base64':'Zml4dHVyZQ==','mimeType':'audio/ogg'}
    def emit(self,data):
        self.events.append(data)
        if 'narrator_id' not in data:return
        if len([x for x in self.events if 'narrator_id' in x])==1:
            self.game.announce();self.common_queue.put_nowait('ordinary-move');self.game.ack()
            if self.break_kind=='voice':pn.SETTINGS.data['voice']='changed'
            if self.break_kind=='takeback':self.game.state.takeback_active=True
            if self.break_kind=='low_time':self.low_time=True
        if data.get('narrator_group'):
            asyncio.get_running_loop().call_later(.08,ds.acknowledge,data['narrator_id'],'ended')

async def test():
    f=Fixture();c=f.clip();t=Client(f)
    assert await ca.web_player(t,c,pn.prefs);await asyncio.sleep(.15)
    assert t.encoded==['fixture-a.ogg'] and not any('narrator_cancel' in x for x in t.events)
    assert await t.common_queue.get()=='ordinary-move';await ca.stop_monitors(t)
    f=Fixture();t=Client(f);assert await ds.android_sequence(t,f.clip(True),pn.prefs)
    assert t.encoded==['fixture-a.ogg','fixture-b.ogg'] and not any('narrator_cancel' in x for x in t.events)
    assert await t.common_queue.get()=='ordinary-move'
    for mode in ('voice','takeback','low_time'):
        pn.SETTINGS.data['voice']='fixture';f=Fixture();t=Client(f,mode)
        assert not await ds.android_sequence(t,f.clip(True),pn.prefs)
        assert t.encoded==['fixture-a.ogg'] and sum('narrator_cancel' in x for x in t.events)==1
        assert await t.common_queue.get()=='ordinary-move'
    f=Fixture();f.state.done_move=f.reply;f.state.done_computer_fen='invalid';assert not f.guard()
    f=Fixture();f.announce();f.ack();f.game.push_san('Nf3');assert not f.guard()
    print('PASS: accepted solo and dual ACK through legal reply; ordinary speech queued; voice, takeback, low time, stale announcement and next move terminate ownership.')

if __name__=='__main__':asyncio.run(test())
