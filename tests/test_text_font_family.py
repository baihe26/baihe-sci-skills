import copy
import json
from pathlib import Path
import sys
import unittest


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / '工作台/源码'))
from core import GateError
from design_styles import apply_plan_styles, text_font_overrides
from scientific_gate import validate_scene
from vector_adapter import scene_svg


class TextFontFamilyTests(unittest.TestCase):
    def test_one_label_override_survives_compilation_and_scene_validation(self):
        directory = REPO / '示例/简单科学关系'
        spec, plan, graph = [
            json.loads((directory / name).read_text('utf-8-sig'))
            for name in ('FigureSpec.json', 'ConstructionPlan.json', 'IllustratorSceneGraph.json')
        ]
        chosen, other = graph['text_objects'][:2]
        original_other = copy.deepcopy(other)
        element = next(e for e in plan['elements'] if 'AI_' + e['id'] == chosen['id'])
        element['font_family'] = 'Segoe UI'
        apply_plan_styles(plan, graph)
        self.assertEqual(chosen['font_family'], 'Segoe UI')
        self.assertEqual(other, original_other)
        validate_scene(spec, plan, graph)
        self.assertIn('font-family="Segoe UI"', scene_svg(graph))
        chosen['font_family'] = 'Arial'
        with self.assertRaisesRegex(GateError, 'SCENE_TEXT_FONT_CONFLICT'):
            validate_scene(spec, plan, graph)

    def test_reject_invalid_typeface_declarations(self):
        for kind, family in [('PATH', 'Calibri'), ('TEXT', ''), ('TEXT', None), ('TEXT', 'A\nB')]:
            with self.subTest(kind=kind, family=family), self.assertRaisesRegex(GateError, 'TEXT_FONT_FAMILY_INVALID'):
                text_font_overrides({'elements': [{'id': 'sample', 'kind': kind, 'font_family': family}]})


if __name__ == '__main__':
    unittest.main()
