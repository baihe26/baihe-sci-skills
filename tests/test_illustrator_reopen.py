import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

WORKBENCH = Path(__file__).resolve().parents[1] / '工作台'
sys.path.insert(0, str(WORKBENCH / '源码'))
import illustrator_native as native


class IllustratorReopenTests(unittest.TestCase):
    def test_literal_xhex_names_survive_the_svg_import_boundary(self):
        from vector_adapter import illustrator_import_ids,scene_svg
        from paths import REPO,read
        from xml.etree import ElementTree as ET
        g=read(REPO/'示例/简单科学关系/IllustratorSceneGraph.json')
        g['text_objects'][-1]['id']='AI_dry_x27'
        g['objects'][0]['id']='AI_x108_patch'
        g['parent_child'][0]['child_id']='AI_x108_patch'
        clash='BaiheSvg'+'AI_dry_x27_semantic'.encode().hex()
        g['text_objects'][-2]['id']=clash
        aliases=illustrator_import_ids(g)
        self.assertNotEqual(aliases['AI_dry_x27_semantic'],clash)
        self.assertNotIn('AI_dry_x27',aliases)
        plain=ET.fromstring(scene_svg(g))
        imported=ET.fromstring(scene_svg(g,aliases))
        old=[e.get('id') for e in plain.iter() if 'id' in e.attrib]
        new=[e.get('id') for e in imported.iter() if 'id' in e.attrib]
        self.assertEqual(new,[aliases.get(id,id) for id in old])
        self.assertEqual(len(new),len(set(new)))

    def setUp(self):
        area = WORKBENCH / '临时文件'
        area.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix='矢量重开_', dir=area)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scene = self.root / '场景.json'
        self.scene.write_text('{}', encoding='utf-8')
        self.success = dict(checks={'width_pt': True}, snapshot={})
        self.empty = dict(empty_reopen_collection='groupItems')

    def test_only_empty_collection_gets_one_fresh_read(self):
        with patch.object(native, 'execute', side_effect=[self.empty, self.success]) as execute:
            with patch.object(native.time, 'sleep') as delay:
                result = native.reopen(self.scene, self.root)
        self.assertEqual(execute.call_count, 2)
        delay.assert_called_once()
        receipt = self.root / '独立客户端重开' / '原生重开检查.json'
        self.assertEqual(json.loads(receipt.read_text('utf-8')), result)
        self.assertEqual(result['read_attempts'], 2)

    def test_failure_after_empty_read_or_export_is_not_replayed(self):
        for name, responses, error in [
            ('一直为空', [self.empty, self.empty], 'EXPECTED_COLLECTION_EMPTY'),
            ('非空但缺组', [native.GateError('IDENTITY_MISSING_OR_AMBIGUOUS')], 'IDENTITY_MISSING_OR_AMBIGUOUS'),
            ('首次导出中断', [native.GateError('export failed')], 'export failed'),
            ('重开后导出中断', [self.empty, native.GateError('export failed')], 'export failed'),
        ]:
            with self.subTest(name=name):
                out = self.root / name
                out.mkdir()
                with patch.object(native, 'execute', side_effect=responses) as execute, patch.object(native.time, 'sleep'):
                    with self.assertRaisesRegex(native.GateError, error):
                        native.reopen(self.scene, out)
                self.assertEqual(execute.call_count, len(responses))
                self.assertFalse(any((out/'独立客户端重开').iterdir()))
