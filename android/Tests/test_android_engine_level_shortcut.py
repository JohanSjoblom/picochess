"""Guard the reapplyable shortcut through later Johann-core rebuilds."""
import importlib.util,tarfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class EngineLevelShortcutTest(unittest.TestCase):
 def test_rebuild_keeps_shortcut_and_fail_closed_current_identity(self):
  source=(ROOT/'backend/stage_core.py').read_text();self.assertIn('packaging/android_engine_level_shortcut.py',source);self.assertEqual(source.count('text = shortcut_patcher.patch(text)'),1)
  path=ROOT/'packaging/android_engine_level_shortcut.py';spec=importlib.util.spec_from_file_location('checked_android_engine_level_shortcut',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  with tarfile.open(ROOT/'app/src/main/assets/picochess-core.payload','r:gz') as tar:clock=tar.extractfile('web/picoweb/templates/clock.html').read().decode()
  for fragment in ('engineShortcut.id = \'androidEngineLevelBtn\'','navigateTo(showAndroidCurrentLevel)','return e.file === file','settings.engine_profile_id','now.engine_file !== engine.file','String(now.engine_level || \'\') === String(level)','populateLevels(engine.file,engine.levels,false','if (applyWhenEmpty !== false) applyEngine(file, \'\')','navigateTo(function () { showSysCat(\'eboard\'); });'):
   self.assertIn(fragment,clock)
  with self.assertRaises(ValueError):module.patch(clock)
