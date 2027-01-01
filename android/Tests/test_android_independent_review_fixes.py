"""Neutral fixtures for regressions reproduced by independent Dec31 review."""
import asyncio, base64, json, os, sys, tempfile, time, unittest, zipfile
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app/src/main/python"))
import chess
from android_historic_art import HistoricCapture
from android_launch import bounded_discovery,ReadOnlyDiscovery,_retire_old_cores,_cache_manifest,_unpack
from android_pgn import PgnBridge, GAMES
from android_oex import Imports
import provider_presets as presets

class ReviewFixes(unittest.TestCase):
    def test_partial_artwork_trace_preserves_bestmove(self):
        loop=asyncio.new_event_loop()
        self.addCleanup(loop.close)
        sent=[]
        c=HistoricCapture("turochamp",loop,sent.append)
        c.input(b"position startpos\ngo depth 1\n")
        trace=dict(schema="pico.turo.trace",fen=chess.Board().fen(),board_restored=True)
        for malformed in (trace,{**trace,"result":[]},{**trace,"result":{"bestmove":"junk"}}):
            line=("info string pico-turo-trace "+json.dumps(malformed)+"\n").encode()
            c.output(line[:17]);c.output(line[17:])
            c.output(b"best");c.output(b"move e2e4\n")
        self.assertEqual(sent.count(b"bestmove e2e4\n"),3)
        self.assertIsNone(c.pending_trace)

    def test_bounded_discovery(self):
        start=time.monotonic()
        with self.assertRaises(TimeoutError):
            bounded_discovery(lambda:time.sleep(.4),.02)
        self.assertLess(time.monotonic()-start,.3)
        self.assertEqual(bounded_discovery(lambda:42,.2),42)

    def test_single_discovery_worker_survives_timeout(self):
        import threading
        release=threading.Event()
        count=[]
        def slow():
            count.append(1)
            release.wait(1)
            return 7
        job=ReadOnlyDiscovery(slow)
        for _ in range(3):
            with self.assertRaises(TimeoutError):job.read(.005)
        self.assertEqual(len(count),1)
        release.set()
        self.assertEqual(job.read(.3),7)

    def test_expired_discovery_cannot_publish_stale_data(self):
        import threading
        release=threading.Event()
        count=[]
        def slow():
            count.append(1)
            if len(count)==1:
                release.wait(.5)
                return "old snapshot"
            return "fresh snapshot"
        job=ReadOnlyDiscovery(slow)
        with self.assertRaises(TimeoutError):job.read(.005)
        release.set()
        self.assertEqual(job.read(.3),"fresh snapshot")
        self.assertEqual(len(count),2)

    def test_keyed_discovery_never_delivers_other_provider_result(self):
        import threading
        release=threading.Event()
        def slow():
            release.wait(.5)
            return "stale provider A"
        lane=ReadOnlyDiscovery()
        with self.assertRaises(TimeoutError):lane.read(.005,key="A",call=slow)
        with self.assertRaises(TimeoutError):lane.read(.005,key="B",call=lambda:"provider B")
        release.set()
        self.assertEqual(lane.read(.3,key="B",call=lambda:"provider B"),"provider B")

    def test_optional_artwork_metadata_does_not_block_loop(self):
        import threading
        from android_uci import bound_viewer_async
        release=threading.Event()
        class Launcher:
            def engineRevision(self,_):
                release.wait(.5)
                return "rev"
        async def run():
            lane=ReadOnlyDiscovery()
            start=time.monotonic()
            task=asyncio.create_task(bound_viewer_async(lane,Launcher(),"oex:example.fixture:libengine.so","rev",.03))
            await asyncio.sleep(.005)
            self.assertFalse(task.done())
            self.assertEqual(await task,(False,frozenset(),None))
            self.assertLess(time.monotonic()-start,.3)
        try:asyncio.run(run())
        finally:release.set()

    def test_retire_generated_cache_keeps_modified_and_user_files(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);active=base/"core-0123456789abcdef";old=base/"core-fedcba9876543210"
            for core in (active,old):
                (core/"web").mkdir(parents=True)
                (core/"web"/"same.js").write_bytes(b"same")
                (core/"web"/"modified.js").write_bytes(b"original")
            (old/"web"/"modified.js").write_bytes(b"user change")
            (old/"picochess.ini").write_bytes(b"user settings")
            (old/"web"/"notes.pgn").write_bytes(b"user games")
            outside=base/"outside";outside.mkdir();(outside/"keep.js").write_bytes(b"same")
            (old/"web"/"link").symlink_to(outside,target_is_directory=True)
            from hashlib import sha256
            (old/".android-core-assets.json").write_text(json.dumps({"web/modified.js":sha256(b"user change").hexdigest()}))
            _retire_old_cores(base,active,_cache_manifest(active))
            self.assertFalse(old.exists())
            retired=base/"retired-cores"/old.name
            self.assertFalse((retired/"web"/"same.js").exists())
            self.assertEqual((retired/"web"/"modified.js").read_bytes(),b"user change")
            self.assertEqual((retired/"picochess.ini").read_bytes(),b"user settings")
            self.assertEqual((retired/"web"/"notes.pgn").read_bytes(),b"user games")
            self.assertEqual((outside/"keep.js").read_bytes(),b"same")
            self.assertTrue((retired/"web"/"link").is_symlink())
            self.assertEqual((active/"web"/"same.js").read_bytes(),b"same")

    def test_corrupted_generated_core_restored_without_touching_user_data(self):
        import io,tarfile
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);archive=base/"fixture.tar.gz"
            with tarfile.open(archive,"w:gz") as payload:
                for name,value in (("web/a.js",b"normal"),("picochess.py",b"boot"),("talker/voices/base.ogg",b"sound")):
                    info=tarfile.TarInfo(name);info.size=len(value);payload.addfile(info,io.BytesIO(value))
            core=_unpack(base,archive)
            (core/"web/a.js").write_bytes(b"damage")
            (core/"picochess.py").unlink()
            (core/"web/user.pgn").write_bytes(b"user game")
            (base/"games"/"saved.pgn").write_bytes(b"saved game")
            voice=base/"custom.ogg";voice.write_bytes(b"private voice")
            (core/"talker/voices/custom.ogg").symlink_to(voice)
            self.assertEqual(_unpack(base,archive),core)
            self.assertEqual((core/"web/a.js").read_bytes(),b"normal")
            self.assertEqual((core/"picochess.py").read_bytes(),b"boot")
            self.assertEqual((core/"web/user.pgn").read_bytes(),b"user game")
            self.assertEqual((base/"games/saved.pgn").read_bytes(),b"saved game")
            self.assertEqual((core/"talker/voices/custom.ogg").read_bytes(),b"private voice")
            self.assertEqual(next((base/"core-repair-backup").glob("*/web/a.js")).read_bytes(),b"damage")
            # A pre-manifest install may already be damaged. Reconstruct the
            # expected manifest from the archive, never from corrupted files.
            (core/".android-core-assets.json").unlink()
            (core/"web/a.js").write_bytes(b"broken")
            self.assertEqual(_unpack(base,archive),core)
            self.assertEqual((core/"web/a.js").read_bytes(),b"normal")
            # A syntactically valid but reduced local manifest cannot hide a
            # missing asset, nor can a manipulated hash legitimize damaged data.
            stamp=core/".android-core-assets.json"
            reduced=json.loads(stamp.read_text());reduced.pop("picochess.py")
            stamp.write_text(json.dumps(reduced));(core/"picochess.py").unlink()
            _unpack(base,archive);self.assertEqual((core/"picochess.py").read_bytes(),b"boot")
            from hashlib import sha256
            altered=json.loads(stamp.read_text());altered["web/a.js"]=sha256(b"damage").hexdigest()
            stamp.write_text(json.dumps(altered));(core/"web/a.js").write_bytes(b"damage")
            _unpack(base,archive);self.assertEqual((core/"web/a.js").read_bytes(),b"normal")

    def test_legacy_real_game_directory_and_working_config_are_preserved(self):
        import io,tarfile
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);archive=base/"fixture.tar.gz"
            with tarfile.open(archive,"w:gz") as payload:
                info=tarfile.TarInfo("picochess.py");info.size=4;payload.addfile(info,io.BytesIO(b"boot"))
            core=_unpack(base,archive)
            mount=core/"games";mount.unlink();mount.mkdir()
            (mount/"unique.pgn").write_bytes(b"old unique")
            (mount/"collision.pgn").write_bytes(b"old collision")
            (base/"games/collision.pgn").write_bytes(b"persistent collision")
            (core/"picochess.ini").unlink()
            (core/"picochess.ini").write_bytes(b"language = de")
            old_config=(base/"picochess.ini").read_bytes()
            _unpack(base,archive)
            self.assertTrue(mount.is_symlink())
            self.assertEqual((base/"games/unique.pgn").read_bytes(),b"old unique")
            self.assertEqual((base/"games/collision.pgn").read_bytes(),b"persistent collision")
            self.assertEqual(next((base/"core-repair-backup").glob("*/games/collision.pgn")).read_bytes(),b"old collision")
            self.assertEqual((base/"picochess.ini").read_bytes(),b"language = de")
            self.assertEqual(next((base/"core-repair-backup").glob("*/picochess.ini")).read_bytes(),old_config)

    def test_private_dos_runtime_cache_missing_and_corrupt_assets_repaired(self):
        from android_dos import prepare_assets
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);bundle=base/"dos-browser.zip"
            with zipfile.ZipFile(bundle,"w") as archive:
                archive.writestr("worker.js","script")
                archive.writestr("runtime.wasm","fixture")
            target=prepare_assets(base)
            self.assertEqual(prepare_assets(base),target)
            (target/"worker.js").unlink()
            (target/"runtime.wasm").write_bytes(b"damaged")
            (target/"extra.txt").write_bytes(b"private note fixture")
            user_title=base/"user-title.zip";user_title.write_bytes(b"private title fixture")
            self.assertEqual(prepare_assets(base),target)
            self.assertEqual((target/"worker.js").read_bytes(),b"script")
            self.assertEqual((target/"runtime.wasm").read_bytes(),b"fixture")
            self.assertEqual(user_title.read_bytes(),b"private title fixture")
            prior,=list((base/"dos-runtime-repair-backup").glob("*/"+target.name))
            self.assertEqual((prior/"runtime.wasm").read_bytes(),b"damaged")
            self.assertEqual((prior/"extra.txt").read_bytes(),b"private note fixture")

    def test_signed_manifest_mixed_rejected_presets(self):
        from chess.engine import Option
        from types import SimpleNamespace
        ident="oex:example.neutral:libengine.so"
        protocol=SimpleNamespace(id={"name":"Neutral fixture"},options={"Skill":Option("Skill","spin",10,0,20,[])})
        manifest={"version":1,"id":ident,"category":"modern","group":"Other Modern Engines","levels":[
            {"name":"Valid","options":{"Skill":10}},{"name":"Rejected","options":{"Skill":99}}],
            "replace_generated":True}
        class Launcher:
            def providerPresetConfig(self,_):return json.dumps(manifest)
            def engineRevision(self,_):return "rev"
        caps=presets.read_signed_presets(Launcher(),ident,"rev",protocol)
        self.assertEqual(caps["provider_levels"],["Valid"])
        self.assertIn("Rejected",caps["provider_errors"])
        self.assertFalse(caps["provider_replace_generated"])
        manifest["levels"].pop()
        caps=presets.read_signed_presets(Launcher(),ident,"rev",protocol)
        self.assertTrue(presets.replace_generated_levels(ident,caps))

    def test_pgn_rollback_and_persistent_collision(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)/"base";base.mkdir();eng=base/"engines";eng.mkdir()
            name="SyntheticBundled.pgn"
            old=b'[Event "Fixture original"]\n[Result "*"]\n\n1. e4 e5 *\n'
            fixture=patch.dict(GAMES,{name:base64.b64encode(old).decode()})
            fixture.start();self.addCleanup(fixture.stop)
            bridge=PgnBridge(base,base,eng,eng/"stockfish")
            new=b'[Event "Fixture replacement"]\n[Result "*"]\n\n1. d4 d5 *\n'
            path=Path(temp)/"test.zip"
            with zipfile.ZipFile(path,"w") as archive:
                archive.writestr(name,new)
                archive.writestr("Another.pgn",new)
            with patch.object(bridge,"_save_levels",side_effect=OSError("Injected disk failure")):
                with self.assertRaises(OSError):bridge.import_zip(path)
            self.assertEqual((bridge.library/name).read_bytes(),old)
            self.assertFalse((bridge.library/"Another.pgn").exists())
            bridge.import_zip(path)
            self.assertEqual((bridge.library/name).read_bytes(),new)
            bridge=PgnBridge(base,base,eng,eng/"stockfish")
            self.assertEqual((bridge.library/name).read_bytes(),new)
            # Simulate restart after journal and first file publication.
            bridge.inbox.mkdir()
            target=bridge.library/name
            bridge._begin_import([target])
            staged=bridge.inbox/"replacement";staged.write_bytes(old)
            os.replace(staged,target)
            bridge=PgnBridge(base,base,eng,eng/"stockfish")
            self.assertEqual((bridge.library/name).read_bytes(),new)

    def test_pgn_corrupt_journal_never_mutates_unrelated_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)/"base";base.mkdir();eng=base/"engines";eng.mkdir()
            bridge=PgnBridge(base,base,eng,eng/"stockfish")
            bridge.inbox.mkdir()
            journal=bridge.inbox/"journal.json"
            unrelated=Path(temp)/"unrelated.txt";unrelated.write_bytes(b"keep")
            managed=bridge.library/"fixture.pgn";managed.write_bytes(b"keep managed")
            # Even a legitimate row before/after an invalid target must not
            # change: validation is all-or-nothing before rollback mutations.
            journal.write_text(json.dumps([[str(unrelated),None],[str(managed),None]]))
            with self.assertRaises(OSError):bridge._recover_import()
            self.assertEqual(unrelated.read_bytes(),b"keep")
            self.assertEqual(managed.read_bytes(),b"keep managed")
            self.assertTrue(journal.exists())
            journal.write_text(json.dumps([[str(managed),str(unrelated)]]))
            with self.assertRaises(OSError):bridge._recover_import()
            self.assertEqual(unrelated.read_bytes(),b"keep")
            self.assertEqual(managed.read_bytes(),b"keep managed")
            journal.write_text(json.dumps([[str(managed),None],[str(managed),None]]))
            with self.assertRaises(OSError):bridge._recover_import()
            self.assertEqual(managed.read_bytes(),b"keep managed")

    def test_capability_cache_over_old_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);eng=base/"engines";eng.mkdir()
            entries={"oex:test.example%d:libengine.so"%i:{"uci_name":"Engine","provider_levels":["level"*20]*10} for i in range(120)}
            cache=json.dumps(entries)
            self.assertGreater(len(cache),100000)
            (base/"oex-levels.json").write_text(cache)
            (base/"oex-imported.json").write_text(json.dumps({i:"modern" for i in entries}))
            bridge=Imports(base,eng,Mock())
            self.assertEqual(bridge.caps,entries)

    def test_cap_cache_boundary_and_stale_record_pruning(self):
        import android_oex
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);eng=base/"engines";eng.mkdir()
            ident="oex:example.current:libengine.so"
            stale="oex:example.removed:libengine.so"
            (base/"oex-levels.json").write_text(json.dumps({ident:{"uci_name":"Current"},stale:{"uci_name":"Stale"}}))
            (base/"oex-imported.json").write_text(json.dumps({ident:"modern"}))
            bridge=Imports(base,eng,Mock())
            self.assertNotIn(stale,bridge.caps)
            candidate={ident:{"uci_name":"Updated"}}
            payload=json.dumps(candidate,ensure_ascii=True).encode("utf-8")
            with patch.object(bridge,"_refresh_profile"),patch.object(android_oex,"MAX_CAP_BYTES",len(payload)):
                with self.assertRaises(ValueError):bridge.record_caps(ident,candidate[ident])
            self.assertEqual(bridge.caps[ident]["uci_name"],"Current")
            with patch.object(bridge,"_refresh_profile"),patch.object(android_oex,"MAX_CAP_BYTES",len(payload)+1):
                bridge.record_caps(ident,candidate[ident])
            self.assertEqual((base/"oex-levels.json").read_bytes(),payload+bytes([10]))
            self.assertEqual(Imports(base,eng,Mock()).caps,candidate)

    def test_generic_signed_variant_and_auto_formula(self):
        ident="oex:example.neutral:libengine.so"
        choice=next(iter(presets.FAIRY_VARIANTS))
        opt={"name":"UCI_Variant","type":"combo","choices":[choice]}
        self.assertEqual(presets.exceptional(ident,"UCI_Variant",choice,opt,True),choice)
        self.assertIsNone(presets.exceptional(ident,"UCI_Variant",choice,opt,False))
        self.assertIsNone(presets.exceptional(ident,"UCI_Variant","/tmp/x",opt,True))
        spin={"type":"spin","min":1100,"max":1900}
        exact="min(1900, max(1100, int(auto / 50 + 1) * 50))"
        self.assertEqual(presets.exceptional(ident,"UCI_Elo",exact,spin,True),exact)
        self.assertIsNone(presets.exceptional(ident,"UCI_Elo","eval('x')",spin,True))

if __name__=="__main__":unittest.main(verbosity=2)
