import asyncio
import configparser
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from android_custom_levels import (
    CustomLevels, EngineSchema, LevelError, MARKER, probe_engine, register_routes,
)

def opt(name, kind, value=None, lo=None, hi=None, choices=()):
    return SimpleNamespace(name=name,type=kind,default=value,min=lo,max=hi,var=choices)

def protocol(options=None):
    if options is None:
        options = [opt("Threads","spin",8,1,16), opt("Hash","spin",32,1,4096),
                   opt("Use Book","check",False), opt("Playing Style","combo","Active",choices=["Active","Quiet"]),
                   opt("Greeting","string","Hello there"), opt("EvalFile","string","foo.nnue"),
                   opt("Ponder","check",False),opt("MultiPV","spin",1,1,8),
                   opt("UCI_Variant","combo","chess",choices=["chess","atomic"]),
                   opt("Clear Hash","button"),opt("Syzygy50MoveRule","check",True)]
    return SimpleNamespace(options={x.name: x for x in options},id={"name":"Test engine","author":"Test"})

class LevelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = CustomLevels(self.tmp.name)
        self.schema = EngineSchema.from_protocol("stock", "revision-a", protocol())

    def test_exact_metadata_and_types(self):
        rows = {x["name"]: x for x in self.schema.options}
        self.assertEqual(rows["Threads"]["default"], 8)
        self.assertEqual(rows["Hash"]["max"],4096)
        self.assertEqual(rows["Playing Style"]["choices"],["Active","Quiet"])
        self.assertEqual(rows["EvalFile"]["default"],None)
        for key in ["Ponder","MultiPV","UCI_Variant","Clear Hash","EvalFile","Syzygy50MoveRule"]:
            self.assertTrue(rows[key]["readonly"])
            with self.assertRaisesRegex(LevelError, "cannot be set"):
                self.schema.validate({key:True})
        bad = [{"Use Book":1},{"Use Book":"true"},{"Hash":True},{"Hash":"32"},{"Hash":0},{"Hash":4097},
               {"Hash":32.0},{"hash":32},{"Playing Style":"quiet"},{"Playing Style":"Other"},
               {"Greeting":"hello\nquit"},{"Greeting":"/tmp/foo"},{"Greeting":"weights.nnue"},
               {"Greeting":"command value 4"},{"Greeting":" leading"}]
        for values in bad:
            with self.subTest(values=values),self.assertRaises(LevelError):
                self.schema.validate(values)
        self.assertEqual(self.schema.wire({}),{"Threads":"1"})
        self.assertEqual(self.schema.wire({"Threads":4,"Hash":64,"Use Book":True,"Greeting":"Moin Molli"}),
                         {"Threads":"4","Hash":"64","Use Book":"true","Greeting":"Moin Molli"})

    def test_atomic_scoped_and_stale(self):
        self.store.save(self.schema,"Molli leise",{"Hash":64,"Use Book":False})
        path = self.store.path
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        old = path.read_bytes()
        with patch("android_custom_levels.os.replace",side_effect=OSError("test I/O failure")):
            with self.assertRaisesRegex(LevelError,"could not be saved"):
                self.store.save(self.schema,"Neues Level",{"Hash":128})
        self.assertEqual(path.read_bytes(),old)
        self.assertEqual(list(path.parent.iterdir()),[path])
        self.assertEqual(self.store.resolve_for_startup("stock",{MARKER:"Molli leise"},self.schema),
                         {"Hash":"64","Use Book":"false","Threads":"1"})
        for schema in [EngineSchema.from_protocol("stock","revision-b",protocol()),
                       EngineSchema.from_protocol("stock","revision-a",protocol([opt("Hash","spin",32,1,63)])),
                       EngineSchema.from_protocol("other","revision-a",protocol())]:
            with self.subTest(schema=schema), self.assertRaises(LevelError):
                self.store.resolve_for_startup("stock",{MARKER:"Molli leise"},schema)
        replaced = EngineSchema.from_protocol("stock","revision-b",protocol())
        self.assertTrue(self.store.list_levels(replaced)[0]["stale"])
        self.assertEqual(self.store.uci_text(replaced),"")
        self.store.save(replaced,"Molli leise",{"Hash":32},replace=True)
        self.assertFalse(self.store.list_levels(replaced)[0]["stale"])

    def test_legacy_migration_requires_exact_revision_signature_and_values(self):
        old = EngineSchema.from_protocol("stock", "old-exact", protocol())
        new = EngineSchema.from_protocol("stock", "content-sha256", protocol())
        older = EngineSchema.from_protocol("stock", "old-before-package-update", protocol())
        different = EngineSchema.from_protocol("stock", "old-exact", protocol([opt("Hash","spin",32,1,63)]))
        self.store.save(old, "Current old metadata", {"Hash":64,"Use Book":True})
        self.store.save(older, "Already stale", {"Hash":128})
        self.store.save(different, "Old different schema", {"Hash":32})
        entry = {"profile_id":"stock","level_dict":{"Default":{}}}
        self.store.publish_saved(entry,new.revision,legacy_revision=old.revision)
        self.assertIn("Current old metadata",entry["level_dict"])
        self.assertNotIn("Already stale",entry["level_dict"])
        # Before the fresh handshake/migration, no legacy marker can be applied.
        with self.assertRaises(LevelError):
            self.store.resolve_for_startup("stock",{MARKER:"Current old metadata"},new)
        before = self.store.path.read_bytes()
        with patch("android_custom_levels.os.replace",side_effect=OSError("test I/O failure")):
            with self.assertRaises(LevelError):
                self.store.migrate_legacy(new,old.revision)
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(self.store.migrate_legacy(new,older.revision + "-wrong"),0)
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(self.store.migrate_legacy(new,old.revision),1)
        self.assertEqual(self.store.migrate_legacy(new,old.revision),0)
        listed = {x["name"]:x for x in self.store.list_levels(new)}
        self.assertFalse(listed["Current old metadata"]["stale"])
        self.assertTrue(listed["Already stale"]["stale"])
        self.assertTrue(listed["Old different schema"]["stale"])
        self.assertEqual(listed["Already stale"]["options"],{"Hash":128})
        self.assertEqual(self.store.resolve_for_startup("stock",{MARKER:"Current old metadata"},new),
                         {"Hash":"64","Use Book":"true","Threads":"1"})
        self.store.publish(entry,new)
        self.assertIn("Current old metadata",entry["level_dict"])
        self.assertNotIn("Old different schema",entry["level_dict"])

    def test_stale_recovery_preserves_old_options_without_applying_invalid_values(self):
        old = EngineSchema.from_protocol("stock","old",protocol())
        self.store.save(old,"Level 2",{"Hash":128,"Use Book":True,"Playing Style":"Quiet"})
        changed = EngineSchema.from_protocol("stock","new",protocol(
            [opt("Hash","spin",32,1,64),opt("Use Book","check",False)]))
        before = self.store.path.read_bytes()
        row = self.store.list_levels(changed)[0]
        self.assertTrue(row["stale"])
        self.assertEqual(row["options"],{"Use Book":True})
        self.assertEqual({x["name"]:x["value"] for x in row["unavailable_options"]},
                         {"Hash":128,"Playing Style":"Quiet"})
        self.assertEqual(self.store.path.read_bytes(),before)
        with self.assertRaises(LevelError):
            self.store.resolve_for_startup("stock",{MARKER:"Level 2"},changed)
        with self.assertRaises(LevelError):
            self.store.save(changed,"Level 2",{"Hash":32},replace=False)
        self.assertEqual(self.store.path.read_bytes(),before)
        self.store.save(changed,"Level 2",{"Hash":64,"Use Book":True},replace=True)
        self.assertFalse(self.store.list_levels(changed)[0]["stale"])

    def test_restart_publish_and_device_limits(self):
        limited = EngineSchema.from_protocol("stock", "revision-a", protocol(), max_hash_mib=512, max_threads=2)
        rows = {x["name"]: x for x in limited.options}
        self.assertEqual((rows["Hash"]["max"], rows["Hash"]["edit_max"]), (4096,512))
        self.assertEqual((rows["Threads"]["max"], rows["Threads"]["edit_max"]), (16,2))
        self.assertEqual(limited.wire({"Hash":512,"Threads":2}),{"Hash":"512","Threads":"2"})
        for value in ({"Threads":3},{"Hash":513}):
            with self.assertRaises(LevelError) as err:
                limited.validate(value)
            self.assertEqual(err.exception.code,"option_range")
        self.store.save(limited,"My preset",{"Hash":64})
        restarted = CustomLevels(self.tmp.name)
        entry = {"profile_id":"stock","level_dict":{"Default":{}}}
        restarted.publish_saved(entry,"revision-b")
        self.assertNotIn("My preset",entry["level_dict"])
        restarted.publish_saved(entry,"revision-a")
        self.assertEqual(entry["level_dict"]["My preset"],{MARKER:"My preset"})
        self.assertEqual(restarted.resolve_for_startup("stock",entry["level_dict"]["My preset"],limited),
                         {"Hash":"64","Threads":"1"})
        restarted.publish_saved(entry,None)
        self.assertEqual(entry["level_dict"],{"Default":{}})

    def test_export_and_collisions(self):
        with self.assertRaisesRegex(LevelError,"built-in"):
            self.store.save(self.schema," ELO@1600 ",{"Hash":64},["Elo@1600"],replace=True)
        with self.assertRaises(LevelError):
            self.store.save(self.schema,"a]\n[DEFAULT",{"Hash":64})
        self.store.save(self.schema,"Mollis Level",{"Hash":64,"Playing Style":"Quiet","Greeting":"Two words"})
        with self.assertRaisesRegex(LevelError,"already exists"):
            self.store.save(self.schema,"mollis level",{"Hash":128})
        self.store.save(self.schema,"mollis level",{"Hash":128,"Use Book":True},replace=True)
        cfg = configparser.ConfigParser()
        cfg.optionxform = str
        cfg.read_string(self.store.uci_text(self.schema))
        self.assertEqual(cfg.sections(), ["Mollis Level"])
        self.assertEqual(dict(cfg["Mollis Level"]),{"Hash":"128","Use Book":"true","Threads":"1"})

    def test_publish_keeps_builtin_and_current_index(self):
        entry = {"profile_id":"stock","level_dict":{"Default":{"UCI_LimitStrength":"false"},"Skill 10":{"x":"y"}}}
        game = SimpleNamespace(unchanged=True, current_options={"sent":7})
        menu = SimpleNamespace(menu_modern_engine_index=0,menu_modern_engine_level=1, res_engine_index=0,res_engine_level=0)
        provider = SimpleNamespace(modern_engines=[entry],installed_engines=[entry])
        self.store.save(self.schema,"ABC",{"Hash":64},self.store.builtin_names(entry))
        self.store.publish(entry,self.schema,menu=menu,provider=provider)
        self.assertEqual(entry["level_dict"]["ABC"],{MARKER:"ABC"})
        self.assertEqual(entry["level_dict"]["Default"],{"UCI_LimitStrength":"false"})
        self.assertEqual(menu.menu_modern_engine_level,2)
        self.assertEqual(menu.res_engine_level,1)
        self.assertEqual(game.current_options,{"sent":7})
        self.assertTrue(game.unchanged)

try:
    from tornado.testing import AsyncHTTPTestCase
    from tornado.web import Application
except ImportError:
    AsyncHTTPTestCase = None

if AsyncHTTPTestCase:
    class RoutesTest(AsyncHTTPTestCase):
        def get_app(self):
            self.temp = tempfile.TemporaryDirectory()
            self.addCleanup(self.temp.cleanup)
            self.store = CustomLevels(self.temp.name)
            self.entry = {"profile_id":"stock","level_dict":{"Default":{}}}
            self.schema = EngineSchema.from_protocol("stock","rev",protocol())
            async def fetch(entry):
                assert entry is self.entry
                return self.schema
            app = Application()
            register_routes(app,self.store,lambda key:self.entry if key=="stock" else None,fetch,language_for=lambda:"de")
            return app
        def post(self,value):
            return self.fetch("/android/engine-options",method="POST",
                              headers={"Content-Type":"application/json"},body=json.dumps(value))
        def test_routes(self):
            resp=self.fetch("/android/engine-options?profile_id=stock")
            self.assertEqual(resp.code,200)
            data=json.loads(resp.body)
            self.assertTrue(data["ok"])
            self.assertEqual(data["signature"],self.schema.signature)
            rejected=self.post({"profile_id":"stock","name":"wrong","options":{"Hash":64},"signature":"old"})
            self.assertEqual(rejected.code,409)
            self.assertEqual(json.loads(rejected.body)["code"],"stale_level")
            self.assertEqual(self.store.profile_ids(),())
            self.assertTrue(next(x["readonly"] for x in data["options"] if x["name"]=="Ponder"))
            bad=self.post({"profile_id":"stock","name":"Molli","options":{"Ponder":True}})
            self.assertEqual(bad.code,400)
            self.assertEqual(json.loads(bad.body)["code"],"readonly_option")
            self.assertIn("Option",json.loads(bad.body)["error"])
            okay=self.post({"profile_id":"stock","name":"Molli","options":{"Hash":64}})
            self.assertEqual(okay.code,200)
            self.assertEqual(json.loads(okay.body)["level"]["options"],{"Hash":64})
            self.assertEqual(self.entry["level_dict"]["Molli"],{MARKER:"Molli"})

stockfish=shutil.which("stockfish")
@unittest.skipUnless(stockfish, "No host Stockfish executable")
class LiveTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_engine_probe_does_not_touch_active_game(self):
        import chess
        import chess.engine
        import types
        sys.path.insert(0,str(Path(__file__).parent.parent / "app/src/main/python"))
        uci=types.ModuleType("uci")
        eng=types.ModuleType("uci.engine")
        eng.CooperativeUciProtocol=chess.engine.UciProtocol
        self.addCleanup(sys.path.pop,0)
        class Child:
            def __init__(self):
                self.p=subprocess.Popen([stockfish],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                self.input=[]
            def engineRevision(self): return "host-sf"
            def read(self, fd): return (self.p.stdout if fd==1 else self.p.stderr).read1(4096)
            def writeUtf8(self, value):
                self.input.append(value)
                self.p.stdin.write(value.encode())
                self.p.stdin.flush()
            def waitForExit(self): return self.p.wait()
            def stop(self, force): self.p.kill() if force else self.p.terminate()
            def close(self):
                for f in (self.p.stdin,self.p.stdout,self.p.stderr): f.close()
        children=[]
        def start(path):
            self.assertEqual(path, stockfish)
            c=Child()
            children.append(c)
            return c
        t, real = await chess.engine.popen_uci(stockfish)
        try:
            b=chess.Board()
            b.push_san("e4")
            first=await real.play(b,chess.engine.Limit(depth=2))
            self.assertIn(first.move,b.legal_moves)
            active_num=t.get_pid()
            with patch.dict(sys.modules,{"uci":uci,"uci.engine":eng}):
                data=await probe_engine(SimpleNamespace(openEngine=start),"stock",lambda:"host-sf",
                                        stockfish_path=stockfish)
            self.assertTrue(data.identity["name"].startswith("Stockfish"))
            self.assertEqual(data.wire({}),{"Threads":"1"})
            self.assertIn("Hash", [x["name"] for x in data.options])
            self.assertIn(children[0].p.returncode,(0,-9))
            self.assertFalse(any("setoption" in line or "go" == line.strip() for line in children[0].input))
            self.assertEqual(t.get_pid(),active_num)
            self.assertEqual(len(b.move_stack),1)
            second=await real.play(b,chess.engine.Limit(depth=2))
            self.assertIn(second.move,b.legal_moves)
        finally:
            await real.quit()
            for c in children:
                c.close()

if __name__ == "__main__":
    unittest.main()
