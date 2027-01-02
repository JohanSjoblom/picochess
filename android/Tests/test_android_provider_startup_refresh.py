"""Selected updated providers must not wait for the background catalogue scan."""
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import chess.engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app/src/main/python'))
from android_options_bridge import EngineOptionsBridge
from provider_presets import PROVIDER_MARKER, read_signed_presets

IDENT = 'oex:example.fixture:libengine.so'


class ProviderStartupRefresh(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manifest = {'version': 1, 'id': IDENT, 'group': 'Fixtures',
                         'levels': [{'name': 'Fixture', 'options': {'Skill Level': 4}}]}
        self.launcher = SimpleNamespace(
            engineRevision=lambda ident: 'current',
            providerPresetConfig=lambda ident: json.dumps(self.manifest),
            viewerLevelConfig=lambda ident: '')
        self.protocol = SimpleNamespace(id={'name': 'Fixture', 'author': 'Test'},
            options={'Skill Level': chess.engine.Option('Skill Level', 'spin', 5, 0, 20, [])})
        self.imports = SimpleNamespace(caps={IDENT: {'provider_revision': 'old'}},
            overlay_for=lambda *args: None, artwork_for=lambda *args: None)
        self.bridge = object.__new__(EngineOptionsBridge)
        self.bridge.launcher = self.launcher
        self.bridge.imports = self.imports
        self.bridge.engine_id = lambda path: ('fixture', IDENT)
        self.bridge.publish_saved = lambda: None
        self.bridge._provider = lambda: SimpleNamespace(init=lambda *args, **kwargs: None)
        calls = self.calls = []

        class Engine:
            _android_executable_revision = 'current'
            transport = None
            async def startup(self, options, rating=None):
                calls.append(dict(options))
                return True
            def get_file(self):
                return 'fixture'
        self.bridge.install(Engine)
        self.engine = Engine()
        self.engine.engine = self.protocol

    async def start(self):
        return await self.engine.startup({PROVIDER_MARKER: 'Fixture'})

    async def test_updated_selected_package_uses_live_signed_schema_before_migration(self):
        self.assertTrue(await self.start())
        self.assertEqual(self.calls, [{'Skill Level': '4'}])
        # No catalogue rewrite or second UCI process is needed for startup.
        self.assertEqual(self.imports.caps[IDENT]['provider_revision'], 'old')

    async def test_current_cache_keeps_existing_validation_path(self):
        self.imports.caps[IDENT] = read_signed_presets(self.launcher, IDENT, 'current', self.protocol)
        with patch('provider_presets.read_signed_presets', side_effect=AssertionError('unexpected refresh')):
            self.assertTrue(await self.start())
        self.assertEqual(self.calls, [{'Skill Level': '4'}])

    async def test_missing_signed_metadata_never_uses_stale_preset(self):
        self.launcher.providerPresetConfig = lambda ident: None
        self.assertFalse(await self.start())
        self.assertEqual(self.calls, [])

    async def test_package_changed_during_validation_is_rejected(self):
        self.launcher.engineRevision = lambda ident: 'another-install'
        self.assertFalse(await self.start())
        self.assertEqual(self.calls, [])

    async def test_removed_level_is_not_recreated_from_cached_record(self):
        self.manifest['levels'][0]['name'] = 'Replacement'
        self.assertFalse(await self.start())
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
