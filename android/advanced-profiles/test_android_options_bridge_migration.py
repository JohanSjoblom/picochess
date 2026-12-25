"""Verified startup/probe bridge uses exact current-and-legacy revisions."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

sys.path.insert(0, str(Path(__file__).parent.parent / "app/src/main/python"))
from android_options_bridge import EngineOptionsBridge
from android_custom_levels import EngineSchema, MARKER

def protocol(max_skill=20):
    option = SimpleNamespace(name="Skill_Level", type="spin", min=1, max=max_skill, default=10, var=[])
    return SimpleNamespace(id={"name":"Patricia","author":"Fixture"}, options={"Skill_Level":option})

class BridgeMigrationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = (Path(self.temp.name) / "oex-patricia").resolve()
        self.path.touch()
        self.profile = self.path.name
        self.id = "package:patricia"
        self.current = "content-sha256"
        self.legacy = "metadata-digest-at-current-package"
        self.revision_calls = []
        self.legacy_calls = []
        self.calls = []
        self.race = False

        def revision(id):
            self.revision_calls.append(id)
            return self.current

        def legacy(id):
            self.legacy_calls.append(id)
            if self.race:
                self.current = "new-digest-after-probe"
            return self.legacy

        launcher = SimpleNamespace(engineRevision=revision, legacyEngineRevision=legacy)
        imports = SimpleNamespace(launch_id_for=lambda path:self.id if path==self.path else None,
                                  overlay_for=lambda _:None, menu=None)
        self.entry = {"profile_id":self.profile,"file":str(self.path),"level_dict":{"Default":{}}}
        self.bridge = EngineOptionsBridge(self.temp.name, launcher,
                                          Path(self.temp.name)/"bundled", imports)
        self.bridge.lookup = lambda id:self.entry if id==self.profile else None
        class Provider:
            @classmethod
            def init(cls): return None
        self.bridge._provider = lambda:Provider
        test=self
        class Engine:
            def __init__(self):
                self._android_executable_revision = test.current
                self.engine = protocol()
            def get_file(self): return str(test.path)
            async def startup(self, opts, rating=None):
                test.calls.append(dict(opts))
                return True
        self.engine_type=Engine
        self.bridge.install(Engine)

    def save_old(self, revision=None, max_skill=20, name="Level 2"):
        old_schema = EngineSchema.from_protocol(self.profile,revision or self.legacy,protocol(max_skill))
        self.bridge.store.save(old_schema,name,{"Skill_Level":2})

    async def test_publish_before_handshake_and_actual_startup_migrates(self):
        self.save_old()
        self.save_old("old-before-package-update",name="Randy old stale")
        self.bridge.publish_saved()
        self.assertIn("Level 2",self.entry["level_dict"])
        self.assertNotIn("Randy old stale",self.entry["level_dict"])
        before = self.bridge.store.path.read_bytes()
        engine = self.engine_type()
        self.assertTrue(await engine.startup(self.entry["level_dict"]["Level 2"]))
        self.assertEqual(self.calls,[{"Skill_Level":"2"}])
        self.assertNotEqual(before,self.bridge.store.path.read_bytes())
        current = EngineSchema.from_protocol(self.profile,self.current,protocol())
        self.assertFalse(next(x for x in self.bridge.store.list_levels(current) if x["name"]=="Level 2")["stale"])
        stale = next(x for x in self.bridge.store.list_levels(current) if x["name"]=="Randy old stale")
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["options"],{"Skill_Level":2})

    async def test_no_migration_after_revision_changes_during_legacy_lookup(self):
        self.save_old()
        before=self.bridge.store.path.read_bytes()
        engine=self.engine_type()
        self.race=True
        self.assertFalse(await engine.startup({MARKER:"Level 2"}))
        self.assertEqual(self.calls,[])
        self.assertEqual(self.bridge.store.path.read_bytes(),before)
        self.assertEqual(self.revision_calls,[self.id,self.id])
        self.assertEqual(self.legacy_calls,[self.id])

    async def test_no_migration_if_current_uci_schema_differs(self):
        self.save_old(max_skill=10)
        before=self.bridge.store.path.read_bytes()
        self.assertFalse(await self.engine_type().startup({MARKER:"Level 2"}))
        self.assertEqual(self.calls,[])
        self.assertEqual(self.bridge.store.path.read_bytes(),before)

    async def test_fresh_editor_probe_migrates_matching_old_signature(self):
        self.save_old()
        oldbytes = self.bridge.store.path.read_bytes()
        fresh = EngineSchema.from_protocol(self.profile,self.current,protocol())
        with patch("android_options_bridge.probe_engine",new_callable=AsyncMock) as probe:
            probe.return_value = fresh
            self.assertEqual(await self.bridge.fetch_schema(self.entry),fresh)
        self.assertNotEqual(self.bridge.store.path.read_bytes(),oldbytes)
        self.assertFalse(self.bridge.store.list_levels(fresh)[0]["stale"])

if __name__ == "__main__":
    unittest.main()
