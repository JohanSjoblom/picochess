import asyncio
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
from android_start_audio import install

class StartupAudioTest(unittest.IsolatedAsyncioTestCase):
    async def test_original_clips_delivered_in_order_once(self):
        class Events:
            clients=set()
            def __init__(self):
                self.shared={"web_audio_backend_remote": True}
                self.messages=[]
            def open(self):
                self.clients.add(self)
            def write_message(self, message):
                self.messages.append(message)
                done=asyncio.get_running_loop().create_future()
                done.set_result(None)
                return done
        class Talker:
            BEEPER="beeper"
            web_audio_backend_remote=True
            async def process_picotalker_messages(self,message):
                self.sent.append(message)
            async def talk(self, clips, dev=None):
                self.sent.append((clips,dev))
            speed_factor=1.0
            def __init__(self):
                self.sent=[]
                self.web_audio_emitter=self.sent.append
            def _should_emit_web_audio(self):
                return self.web_audio_backend_remote and bool(Events.clients)
            @staticmethod
            def _encode_voice_file_for_web(voice,rate):
                return {"test":Path(voice).name,"rate":rate}
            async def _emit_web_audio(self,voice):
                self.web_audio_emitter(self._encode_voice_file_for_web(voice,1.0))
        install(Talker,Events)
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"engine_setup.ogg"
            file.write_bytes(b"fixture")
            name=Path(tmp)/"picoChess.ogg"
            name.write_bytes(b"fixture")
            ok=Path(tmp)/"ok.ogg"
            ok.write_bytes(b"fixture")
            obj=Talker()
            self.assertTrue(obj._should_emit_web_audio())
            await obj._emit_web_audio(str(Path(tmp)/"other.ogg"))
            await obj._emit_web_audio(str(ok))  # unrelated OK before Engine Setup
            await obj._emit_web_audio(str(name))
            await obj._emit_web_audio(str(file))
            await obj._emit_web_audio(str(ok))
            await obj._emit_web_audio(str(ok))  # no duplicate in the startup buffer
            self.assertEqual(obj.sent,[])
            first=Events()
            first.open()
            # Confirm queued clips are written during open, before any live clips.
            self.assertEqual(first.messages,[
                {"event":"WebAudio","audio":{"test":"picoChess.ogg","rate":1.0}},
                {"event":"WebAudio","audio":{"test":"engine_setup.ogg","rate":1.0}},
                {"event":"WebAudio","audio":{"test":"ok.ogg","rate":1.0}},
            ])
            second=Events()
            second.open()
            await asyncio.sleep(0)
            self.assertEqual(second.messages,[])
            await obj._emit_web_audio(str(file))
            self.assertEqual(len(obj.sent),1)
            from types import SimpleNamespace
            await obj.process_picotalker_messages(SimpleNamespace(android_provisional_engine=True))
            self.assertEqual(len(obj.sent),1)
            await obj.process_picotalker_messages(SimpleNamespace(android_restore_at_start=True))
            self.assertEqual(obj.sent[-2:],[ (["confirm.ogg"],"beeper"), (["ok.ogg"],None) ])
            ordinary=SimpleNamespace()
            await obj.process_picotalker_messages(ordinary)
            self.assertIs(obj.sent[-1],ordinary)
