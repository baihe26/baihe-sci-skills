"""De-identified regressions from repeated real figure-editing failures."""
from pathlib import Path
import copy
import json
import shutil
import sys
import tempfile
import unittest
import zipfile

REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'工作台/源码'))
from core import GateError
from paths import ROOT,read,sha,save
from preflight import inspect_pack
from refinement import revise
from scientific_gate import validate_design,validate_pack
from design_styles import apply_plan_styles,schema_projection,capability_route


class DesignRegressions(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='示意图回归_',dir=ROOT/'临时文件')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.base=self.root/'父本'
        shutil.copytree(REPO/'示例/简单科学关系',self.base)
        self.scene=self.base/'IllustratorSceneGraph.json'

    def write(self,path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')

    def request(self,scene,changes,number=0,extra=None,findings=None):
        folder=self.root/('请求'+str(number));folder.mkdir()
        ids=[c['object_id'] for c in changes]
        review=dict(artifact_scene_sha256=sha(scene),reviewer='Independent synthetic reviewer',
                    findings=findings or [dict(id='LABEL',object_ids=ids)])
        save(folder/'审阅.json',review)
        request=dict(expected_parent_sha256=sha(scene),expected_pack_sha256=inspect_pack(scene)['input_fingerprint'],
                     review=dict(path='审阅.json',sha256=sha(folder/'审阅.json')),finding_ids=[review['findings'][0]['id']],
                     allowed_object_ids=ids,changes=changes,**(extra or {}))
        save(folder/'修改.json',request);return folder/'修改.json'

    def test_move_label_changes_coordinates_not_chemistry_or_other_labels(self):
        before=read(self.scene);original_hash=sha(self.scene)
        req=self.request(self.scene,[dict(object_id='AI_text_A',fields=dict(translate_px=[0,8]))])
        report=revise(self.scene,req,self.root/'改后');after=read(self.root/'改后/IllustratorSceneGraph.json')
        a=next(o for o in after['text_objects'] if o['id']=='AI_text_A')
        b=next(o for o in before['text_objects'] if o['id']=='AI_text_A')
        self.assertEqual(a['geometry']['data']['y'],b['geometry']['data']['y']+8)
        self.assertEqual(a['geometry']['data']['text'],b['geometry']['data']['text'])
        self.assertEqual(after['arrow_objects'],before['arrow_objects'])
        self.assertEqual(sha(self.scene),original_hash);self.assertTrue(report['geometry_changed'])
        self.assertEqual(sha(self.root/'改后/scientific_binding.json'),sha(self.base/'scientific_binding.json'))

    def test_reroute_arrow_keeps_source_target_and_binding(self):
        old=read(self.scene);arrow=old['arrow_objects'][0]
        req=self.request(self.scene,[dict(object_id=arrow['id'],fields=dict(points_px=[[320,220],[550,230],[580,220]]))])
        revise(self.scene,req,self.root/'改后')
        path=self.root/'改后/IllustratorSceneGraph.json';validate_pack(path)
        new=read(path)['arrow_objects'][0]
        for key in ('source_id','target_id','relation_id','epistemic_status','scientific_refs'):
            self.assertEqual(new[key],arrow[key])
        self.assertEqual(read(self.root/'改后/ConstructionPlan.json')['relations'][0]['points'],new['geometry']['data']['points'])

    def test_same_relation_id_cannot_point_at_other_material(self):
        req=self.request(self.scene,[dict(object_id='AI_R1',fields=dict(points_px=[[320,220],[450,220],[200,220]]))])
        with self.assertRaisesRegex(GateError,'ENDPOINT_OWNER_CONFLICT'):revise(self.scene,req,self.root/'错误指向')
        self.assertFalse((self.root/'错误指向').exists())

    def test_new_findings_and_more_than_five_rounds_do_not_lose_authorization(self):
        scene=self.scene
        for i in range(7):
            changes=[dict(object_id='AI_text_A',fields=dict(translate_px=[0,1]))]
            req=self.request(scene,changes,i,findings=[dict(id='VISIBLE_'+str(i),object_ids=['AI_text_A'])])
            dest=self.root/('版本'+str(i));result=revise(scene,req,dest);scene=dest/'IllustratorSceneGraph.json'
        self.assertEqual(result['completed_rounds'],7);self.assertIsNone(result['max_rounds'])
        self.assertEqual(result['next_review'],'PENDING')

    def test_explicit_budget_and_actual_noop_remain_guarded(self):
        req=self.request(self.scene,[dict(object_id='AI_text_A',fields=dict(translate_px=[0,0]))])
        with self.assertRaisesRegex(GateError,'NO_ACTUAL_CHANGE'):revise(self.scene,req,self.root/'nope')
        req=self.request(self.scene,[dict(object_id='AI_text_A',fields=dict(translate_px=[0,1]))],1,dict(max_rounds=1))
        revise(self.scene,req,self.root/'first');scene=self.root/'first/IllustratorSceneGraph.json'
        req=self.request(scene,[dict(object_id='AI_text_A',fields=dict(translate_px=[0,1]))],2)
        with self.assertRaisesRegex(GateError,'BUDGET_EXHAUSTED'):revise(scene,req,self.root/'second')

    def test_working_model_can_use_solid_arrow_only_with_real_disclosure(self):
        spec=read(self.base/'FigureSpec.json');plan=read(self.base/'ConstructionPlan.json');binding=read(self.base/'scientific_binding.json')
        rel=spec['relationships'][1];rel['visual_encoding']='solid_arrow'
        binding['relations'][1]['visual_encoding']='solid_arrow'
        next(r for r in spec['routes'] if r['relationship_id']==rel['id'])['encoding']='solid_arrow'
        next(r for r in plan['relations'] if r['relation_id']==rel['id'])['encoding']='solid_arrow'
        with self.assertRaisesRegex(GateError,'HYPOTHESIS_UPGRADED'):validate_design(spec,plan,binding,self.base,self.base)
        label=next(e for e in plan['elements'] if e['id']=='hyp')
        binding['certainty_disclosures']=[dict(relation_ids=[rel['id']],evidence_level='HYPOTHESIZED',
                                             location='legend',object_id='AI_hyp',text=label['data']['text'])]
        self.assertEqual(validate_design(spec,plan,binding,self.base,self.base)['status'],'PASS')
        graph=read(self.scene);apply_plan_styles(plan,graph)
        self.assertIsNone(graph['arrow_objects'][1]['geometry']['data']['dash'])
        binding['certainty_disclosures'][0]['evidence_level']='DIRECTLY_SUPPORTED'
        with self.assertRaisesRegex(GateError,'DISCLOSURE_CERTAINTY_CONFLICT'):validate_design(spec,plan,binding,self.base,self.base)

    def test_caption_disclosure_is_hash_bound_and_in_dependencies(self):
        from pack_files import dependency_paths
        binding=read(self.base/'scientific_binding.json')
        caption=self.base/'图注.txt';caption.write_text('A proposed working model explains the supplied connections.',encoding='utf-8')
        binding['certainty_disclosures']=[dict(relation_ids=['R2'],evidence_level='HYPOTHESIZED',location='caption_file',
            source=dict(path=caption.name,sha256=sha(caption)),text=caption.read_text())]
        self.write(self.base/'scientific_binding.json',binding)
        self.assertIn(caption,dependency_paths(self.scene));validate_pack(self.scene)
        caption.write_text('Edited unrelated statement',encoding='utf-8')
        with self.assertRaisesRegex(GateError,'CAPTION_CHANGED'):validate_pack(self.scene)

    def test_colour_role_reencoding_requires_all_legend_targets(self):
        graph=read(self.scene);obj=graph['objects'][0];old=graph['style_tokens'][obj['style_token']]['fill']
        # A second box is a synthetic swatch with the same material role.
        other=graph['objects'][1];graph['style_tokens'][other['style_token']]['fill']=old
        plan=read(self.base/'ConstructionPlan.json');next(e for e in plan['elements'] if e['id']=='box_B')['fill']=old
        self.write(self.scene,graph);self.write(self.base/'ConstructionPlan.json',plan)
        roles=dict(schema_version='color-roles-0.1',bindings=[dict(object_id=obj['id'],field='fill',kind='scientific',
            role='material_A',value=old,reason='Synthetic material identity',legend_object_ids=[other['id']])])
        self.write(self.base/'color_roles.json',roles)
        rules=dict(color_reencoding=[dict(role='material_A',scope='current_scene',authorization='Author requested one consistent palette remap.',**{'from':old,'to':'#255FC7'})])
        req=self.request(self.scene,[dict(object_id=obj['id'],fields=dict(fill='#255FC7'))],extra=rules)
        with self.assertRaisesRegex(GateError,'INCOMPLETE_LEGEND'):revise(self.scene,req,self.root/'bad')
        req=self.request(self.scene,[dict(object_id=i,fields=dict(fill='#255FC7')) for i in (obj['id'],other['id'])],1,rules)
        report=revise(self.scene,req,self.root/'good');validate_pack(self.root/'good/IllustratorSceneGraph.json')
        self.assertEqual(report['color_scope'],'AUTHORIZED_SCENE_ROLE_REENCODING')
        self.assertEqual(read(self.base/'color_roles.json'),roles)

    def test_gradients_and_transparency_survive_svg_and_saved_pptx(self):
        from vector_adapter import scene_svg
        from portable_ppt import produce
        import xml.etree.ElementTree as ET
        plan=read(self.base/'ConstructionPlan.json');graph=read(self.scene)
        for identity,kind in [('box_A','linear'),('box_B','radial')]:
            element=next(e for e in plan['elements'] if e['id']==identity)
            element['opacity']=.65;element['fill_gradient']=dict(kind=kind,stops=[dict(offset=0,color='#EFFAFF'),dict(offset=1,color='#237795')])
        apply_plan_styles(plan,graph);self.write(self.scene,graph);self.write(self.base/'ConstructionPlan.json',plan)
        validate_pack(self.scene)
        svg=scene_svg(graph);self.assertIn('linearGradient',svg);self.assertIn('radialGradient',svg);self.assertIn('opacity="0.65"',svg)
        report=produce(self.scene,self.root/'ppt')
        with zipfile.ZipFile(report['file']['path']) as z:
            xml=ET.fromstring(z.read('ppt/slides/slide1.xml'));ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
            self.assertEqual(len(xml.findall('.//a:gradFill',ns)),2)
            self.assertTrue(any(v.attrib['val']=='65000' for v in xml.findall('.//a:alpha',ns)))
        self.assertEqual(report['office_native_reopen'],'NOT_PERFORMED_BY_THIS_BACKEND')

    def test_backend_route_never_silently_flattens_unsupported_effects(self):
        graph=read(self.scene);graph['objects'][0]['geometry']['kind']='PATH'
        route=capability_route(graph,'portable')
        self.assertEqual(route['status'],'EXPLICIT_HANDOFF_REQUIRED');self.assertIn('illustrator',route['alternatives'])
        self.assertFalse(route['automatic_flattening'])
        graph['style_tokens'][graph['objects'][0]['style_token']]['fill_gradient']=dict(kind='linear',stops=[dict(offset=0,color='#FFFFFF'),dict(offset=1,color='#005566')])
        self.assertNotIn('fill_gradient',schema_projection(graph)['style_tokens'][graph['objects'][0]['style_token']])
        graph['style_tokens'][graph['objects'][0]['style_token']]['unknown_style']=True
        self.assertIn('unknown_style',schema_projection(graph)['style_tokens'][graph['objects'][0]['style_token']])

    def test_curved_fibre_remains_bezier_control_points_in_ppt(self):
        from vector_paths import path_commands,draw_path
        from portable_ppt import draw_scene
        from pptx import Presentation
        graph=read(self.scene);obj=graph['objects'][0]
        obj['geometry']=dict(kind='PATH',data=dict(d='M 100 220 C 150 170 240 270 300 220',dash=None))
        self.assertIn('portable',capability_route(graph,'portable')['alternatives'])
        prs=Presentation();checked=inspect_pack(self.scene)
        slide,shapes,plans=draw_scene(prs,graph,checked,self.scene)
        self.assertIn('cubicBezTo',shapes[obj['id']].element.xml)
        with self.assertRaisesRegex(GateError,'COMMAND_REQUIRES_ILLUSTRATOR'):path_commands('M 0 0 A 10 10 0 0 1 20 20')

    def test_powerpoint_freeform_keeps_quadratic_and_cubic_controls(self):
        from vector_paths import native_freeform_args, path_commands
        args = native_freeform_args(path_commands('M 0 6 Q 3 0 9 6 C 12 3 15 0 18 6 Z'), 2)
        self.assertEqual((args['start_x'], args['start_y']), (0, 12))
        self.assertTrue(args['close_path'])
        self.assertEqual(args['nodes'], [
            dict(segment_type='curve', editing_type='corner', x1=4, y1=4, x2=10, y2=4, x3=18, y3=12),
            dict(segment_type='curve', editing_type='corner', x1=24, y1=6, x2=30, y2=0, x3=36, y3=12),
        ])
        closed = native_freeform_args(path_commands('M 2 4 C 2 6 4 6 2 4 Z'), 1)
        self.assertFalse(closed['close_path'])  # Ends at the start already.
        self.assertEqual(len(closed['nodes']), 1)

    def test_native_route_keeps_supported_contours_and_hands_off_other_topologies(self):
        graph = read(self.scene)
        geometry = graph['objects'][0]['geometry'] = dict(kind='PATH', data={})
        for path, supported in [
            ('M 1 2 L 3 4 C 5 6 7 8 9 10', True),
            ('M 1 2 Q 3 4 5 6 Z', True),
            ('M 1 2 L 5 2 L 1 2', False),  # Open with coincident ends.
            ('M 1 2 L 5 2 Z M 3 2 L 2 1 Z', False),
            ('M 1 2 Z', False),
        ]:
            with self.subTest(path=path):
                geometry['data']['d'] = path
                route = capability_route(graph, 'ppt_native')
                self.assertEqual(not route['unsupported'], supported)
                self.assertTrue({'portable', 'illustrator'}.issubset(route['alternatives']))

    def test_svg_none_accepts_no_paint_but_detects_added_solid_paint(self):
        from scientific_gate import validate_scene
        graph = read(self.scene)
        plan = read(self.base/'ConstructionPlan.json')
        spec = read(self.base/'FigureSpec.json')
        element = plan['elements'][0]
        obj = next(o for o in graph['objects'] if o['id'] == 'AI_' + element['id'])
        style = graph['style_tokens'][obj['style_token']]
        for field in ('fill','stroke'):
            original=style[field]
            element[field]='none'
            for absent in (None,'none'):
                style[field]=absent
                self.assertEqual(validate_scene(spec,plan,graph)['status'],'PASS')
            style[field]='#FFFFFF'
            with self.assertRaisesRegex(GateError,'SCENE_ELEMENT_STYLE_CONFLICT/'+field):
                validate_scene(spec,plan,graph)
            element[field]=style[field]=original

    def test_move_component_and_its_named_relation_endpoints(self):
        before=read(self.scene)
        delta=[-18,7]
        changes=[dict(object_id='AI_fig_A',fields=dict(translate_px=delta))]
        changes.extend(dict(object_id=r['id'],fields=dict(follow_group_translation=True)) for r in before['arrow_objects'])
        report=revise(self.scene,self.request(self.scene,changes),self.root/'整组移动')
        graph=read(self.root/'整组移动/IllustratorSceneGraph.json')
        self.assertEqual(set(report['changed_object_ids']),{'AI_box_A','AI_text_A','AI_R1','AI_R2'})
        self.assertEqual(graph['objects'][1],before['objects'][1])
        for old,new in zip(before['arrow_objects'],graph['arrow_objects']):
            points=copy.deepcopy(old['geometry']['data']['points'])
            index=0 if old['source_id']=='AI_fig_A' else -1
            points[index]=[a+b for a,b in zip(points[index],delta)]
            self.assertEqual(new['geometry']['data']['points'],points)
        self.assertEqual(graph['text_objects'][0]['geometry']['data']['x'],before['text_objects'][0]['geometry']['data']['x']-18)

    def test_common_motion_and_overlapping_component_requests(self):
        from refinement import _expand_group_moves
        graph=read(self.scene)
        changes=[dict(object_id=id,fields=dict(translate_px=[1,4])) for id in ('AI_fig_A','AI_fig_B')]
        follow=dict(object_id='AI_R2',fields=dict(follow_group_translation=True))
        checked={'retained_assets':{'assets':[]}}
        resolved=_expand_group_moves([follow,*changes],graph,checked)
        points=graph['arrow_objects'][1]['geometry']['data']['points']
        self.assertEqual(resolved[-1]['fields']['points_px'],[[x+1,y+4] for x,y in points])
        leaf=dict(object_id='AI_box_A',fields=dict(translate_px=[1,4]))
        with self.assertRaisesRegex(GateError,'OVERLAPPING_GROUP_MOVES'):
            _expand_group_moves([leaf,*changes],graph,checked)
        styled=dict(object_id='AI_box_A',fields=dict(stroke_width=3))
        merged=_expand_group_moves([styled,*changes],graph,checked)
        box=next(c for c in merged if c['object_id']=='AI_box_A')
        self.assertEqual(box['fields'],dict(translate_px=[1,4],stroke_width=3))
        with self.assertRaisesRegex(GateError,'NO_MOVED_ENDPOINT'):
            _expand_group_moves([follow],graph,checked)
        with self.assertRaisesRegex(GateError,'ASSETS_REQUIRES_NATIVE_ROUTE'):
            _expand_group_moves(changes,graph,{'retained_assets':{'assets':[{'group_id':'AI_fig_B'}]}})

    def test_translate_closed_and_open_bezier_contours_without_changing_handles(self):
        from refinement import _geometry_patch
        from vector_paths import path_commands
        data='M 2 4 C 10 7 14 2 16 7 Q 20 8 20 12 Z M 4 5 L 9 9'
        obj=dict(geometry=dict(kind='PATH',data=dict(d=data)),bbox=[2,2,20,12])
        element={}
        _geometry_patch(obj,element,'translate_px',[3,-2])
        expected=[(cmd,[n+(3 if i%2==0 else -2) for i,n in enumerate(nums)]) for cmd,nums in path_commands(data)]
        self.assertEqual(path_commands(element['data']['d']),expected)
        self.assertEqual(obj['bbox'],[5,0,23,10])

    def test_endpoint_gap_inside_parent_panel_and_unrelated_neighbour(self):
        from refinement import _check_relation_endpoints
        graph=read(self.scene)
        graph['groups'].append(dict(id='panel',bbox=[0,0,900,500]))
        graph['parent_child'].extend(dict(parent_id='panel',child_id=id) for id in ('AI_fig_A','AI_fig_B'))
        graph['arrow_objects'][0]['geometry']['data']['points'][0]=[301,220]
        self.assertTrue(_check_relation_endpoints(graph,graph,{}, {'AI_R1'}))
        graph['groups'].append(dict(id='other',bbox=[300,210,310,230]))
        with self.assertRaisesRegex(GateError,'ENDPOINT_OWNER_CONFLICT'):
            _check_relation_endpoints(graph,graph,{}, {'AI_R1'})

    def test_illustrator_connection_uses_only_the_selected_host(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        import illustrator_native as native
        helper = SimpleNamespace(app=Mock(return_value='running'))
        bridge = SimpleNamespace(illustrator=Mock(return_value='default'))
        with patch.object(native, 'CONFIG', {}), patch.object(native, 'load_file', side_effect=[helper, bridge]):
            self.assertEqual(native.existing(), ('default', helper))
            helper.app.assert_not_called()
        with patch.object(native, 'CONFIG', {'illustrator_connection': 'running_helper'}):
            with patch.object(native, 'load_file', return_value=helper) as load:
                self.assertEqual(native.existing(), ('running', helper))
                self.assertEqual(load.call_count, 1)
            with patch.object(native, 'load_file', return_value=SimpleNamespace()):
                with self.assertRaisesRegex(GateError, 'RUNNING_HELPER_REQUIRES_APP'):
                    native.existing()

    def test_missing_gradient_renderer_does_not_emit_a_black_fallback(self):
        from design_preview import raster_svg
        from unittest.mock import patch
        svg='<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g"/></defs></svg>'
        with patch('design_preview.browser_executable',return_value=None):
            result=raster_svg(svg,self.root/'不应生成.png',100,100)
        self.assertEqual(result['status'],'COMPATIBLE_RENDERER_REQUIRED');self.assertFalse((self.root/'不应生成.png').exists())
        with self.assertRaisesRegex(GateError,'EXTERNAL_REFERENCE'):
            raster_svg('<svg><image href="https://invalid.example/private.png"/></svg>',self.root/'不可外传.png',100,100)


if __name__=='__main__':unittest.main()
