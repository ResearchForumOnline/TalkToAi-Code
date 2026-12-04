"""The built-in scene kit: checked scene descriptions, GLB files, a viewer page and a Blender script."""
import contextlib
import io
import json
import math
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import scene_kit as kit


def stand_in_bpy():
    """Just enough of Blender's API to run the generated script and inspect what it built."""
    built = {'meshes': [], 'linked': []}

    class Mesh:
        def __init__(self, name):
            self.name, self.materials = name, []

        def from_pydata(self, vertices, edges, faces):
            self.vertices, self.faces = vertices, faces

        def update(self):
            pass

    def new_mesh(name):
        mesh = Mesh(name)
        built['meshes'].append(mesh)
        return mesh

    def new_object(name, data):
        return types.SimpleNamespace(name=name, data=data, location=(0, 0, 0))

    data = types.SimpleNamespace(
        meshes=types.SimpleNamespace(new=new_mesh),
        materials=types.SimpleNamespace(new=lambda name: types.SimpleNamespace(name=name)),
        objects=types.SimpleNamespace(new=new_object),
        lights=types.SimpleNamespace(new=lambda name, kind: types.SimpleNamespace(name=name)),
        cameras=types.SimpleNamespace(new=lambda name: types.SimpleNamespace(name=name)),
        worlds=types.SimpleNamespace(new=lambda name: types.SimpleNamespace(name=name)))
    collection = types.SimpleNamespace(objects=types.SimpleNamespace(link=built['linked'].append))
    module = types.ModuleType('bpy')
    module.data = data
    module.context = types.SimpleNamespace(scene=types.SimpleNamespace(collection=collection))
    return module, built


SIMPLE = {'title': 'Test square', 'background': '#101830', 'objects': [
    {'shape': 'plane', 'at': [0, 0, 0], 'size': [20, 20, 0], 'color': '#eeeeee'},
    {'shape': 'box', 'at': [0, 0, 1], 'size': [2, 2, 2], 'color': 'red'},
    {'shape': 'sphere', 'at': [4, 0, 1], 'radius': 1, 'color': '#3366ff', 'glow': 3, 'ring': {'count': 5, 'radius': 6}},
    {'shape': 'torus', 'at': [0, 0, 4], 'radius': 2, 'tube': .3, 'color': '#00e5ff', 'rotate': [90, 0, 0]}]}


class SceneKitTests(unittest.TestCase):
    def test_requested_outlines_and_panel_axes_survive_mesh_export(self):
        for up, wall, pond in [('Z', [.12,6,3.2], [8,5.5,.06]), ('Y', [.12,3.2,6], [8,.06,5.5])]:
            scene = kit.normalize_scene({'up_axis': up, 'objects': [
                {'shape': 'plane', 'name': 'westWallMosaic', 'size': wall},
                {'shape': 'plane', 'name': 'crescent_pond', 'size': pond},
                {'shape': 'cylinder', 'name': 'octagonal copper drum'},
                {'shape': 'plane', 'name': 'flat floor', 'size': [3,4]}]})
            panel, water, drum, floor = scene['objects']
            vertices, _ = kit.mesh_for('plane', panel['params'])
            extents = [max(axis)-min(axis) for axis in zip(*vertices)]
            self.assertEqual(extents, [0,6,3.2])
            vertices, faces = kit.mesh_for('plane', water['params'])
            self.assertEqual({v[2] for v in vertices}, {0})
            area = 0
            for face in faces:
                points = [vertices[i] for i in face]
                signed = sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points, points[1:]+points[:1]))/2
                self.assertGreater(signed, 0)
                area += signed
            self.assertLess(area, 8*5.5*.75)
            self.assertGreater(area, 8*5.5*.25)
            self.assertEqual(sum(len(face)-2 for face in faces), kit._triangle_estimate('plane', 1, water['params']))
            for detail in (.4, 1):
                vertices, _ = kit.mesh_for('cylinder', drum['params'], detail)
                self.assertEqual((len(vertices), len({v[:2] for v in vertices})), (16,8))
            self.assertEqual(len(kit.mesh_for('plane', floor['params'])[0]), 4)

    def test_scattered_crowns_share_tree_positions_and_keep_explicit_separate_layouts(self):
        data = {'objects': [
            {'name':'Jungle oak trunk', 'shape':'cylinder', 'at':[-18,-14,3], 'scatter':{'count':10,'area':[40,40]}},
            {'name':'Jungle oak crown', 'shape':'sphere', 'at':[-18,-14,7], 'scatter':{'count':10,'area':[40,40]}}]}
        copies = kit.instances(kit.normalize_scene(data))
        for trunk, crown in zip(copies[:10], copies[10:]):
            self.assertEqual(trunk['at'][:2], crown['at'][:2])
            self.assertAlmostEqual(crown['at'][2]-trunk['at'][2], 4*trunk['scale'][2])
        data['objects'][0]['scatter']['seed'] = 2
        data['objects'][1]['scatter']['seed'] = 9
        copies = kit.instances(kit.normalize_scene(data))
        self.assertNotEqual(copies[0]['at'][:2], copies[10]['at'][:2])

    def test_descriptions_are_checked_and_completed(self):
        scene = kit.normalize_scene(SIMPLE)
        self.assertEqual(scene['title'], 'Test square')
        self.assertTrue(scene['camera'] and scene['lights'])
        self.assertEqual(kit.statistics(scene)['objects'], 8)
        for broken, words in (({'objects': []}, 'non-empty list called objects'),
                              ({'objects': [{'shape': 'teapot'}]}, 'teapot'),
                              ([1, 2], 'JSON object')):
            with self.subTest(words=words), self.assertRaisesRegex(ValueError, words):
                kit.normalize_scene(broken)
        crowded = {'objects': [{'shape': 'box', 'at': [i, 0, 0]} for i in range(kit.MAX_SOURCE_OBJECTS + 1)]}
        with self.assertRaises(ValueError):
            kit.normalize_scene(crowded)

    def test_glb_is_valid_and_reads_back(self):
        scene = kit.normalize_scene(SIMPLE)
        data = kit.to_glb(scene)
        magic, version, length = struct.unpack_from('<4sII', data)
        self.assertEqual((magic, version, length), (b'glTF', 2, len(data)))
        report = kit.check_glb(data)
        self.assertEqual(report['objects'], 8)
        self.assertGreater(report['triangles'], 100)
        document = json.loads(data[20:20 + struct.unpack_from('<I', data, 12)[0]])
        self.assertEqual(document['asset']['version'], '2.0')

    def test_every_face_points_outwards(self):
        # A bent leaf and the arch opening can face toward the mesh centre.
        # Their closed-surface test below checks directed edges and signed volume.
        radial_shapes = [shape for shape in kit.SHAPES if shape not in ('arch', 'leaf')]
        scene = kit.normalize_scene({'objects': [{'shape': shape, 'at': [0, 0, 0]} for shape in radial_shapes]})
        for item in kit.build_meshes(scene):
            vertices, faces = item['vertices'], item['faces']
            centre = [sum(v[axis] for v in vertices) / len(vertices) for axis in range(3)]
            ring = sum(math.hypot(v[0] - centre[0], v[1] - centre[1]) for v in vertices) / len(vertices)
            inward = 0
            for face in faces:
                a, b, c = (vertices[index] for index in face[:3])
                normal = kit._normal(a, b, c)
                middle = [sum(vertices[index][axis] for index in face) / len(face) for axis in range(3)]
                inside = centre
                if item['name'].startswith('Torus'):
                    # A torus surface faces away from the circle through the middle of its tube.
                    across = math.hypot(middle[0] - centre[0], middle[1] - centre[1]) or 1.0
                    inside = [centre[0] + (middle[0] - centre[0]) * ring / across,
                              centre[1] + (middle[1] - centre[1]) * ring / across, centre[2]]
                if sum(normal[axis] * (middle[axis] - inside[axis]) for axis in range(3)) < -1e-9:
                    inward += 1
            with self.subTest(shape=item['name']):
                self.assertEqual(inward, 0)

    def test_the_blender_script_builds_the_same_meshes(self):
        scene = kit.normalize_scene(SIMPLE)
        script = kit.to_blender_script(scene)
        compile(script, 'scene.py', 'exec')
        bpy, built = stand_in_bpy()
        saved = sys.modules.get('bpy')
        sys.modules['bpy'] = bpy
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                exec(compile(script, 'scene.py', 'exec'), {'__name__': '__main__'})
        finally:
            if saved is None:
                sys.modules.pop('bpy', None)
            else:
                sys.modules['bpy'] = saved
        self.assertEqual(len(built['meshes']), 8)
        for mesh in built['meshes']:
            self.assertTrue(all(0 <= index < len(mesh.vertices) for face in mesh.faces for index in face))
            self.assertEqual(len(mesh.materials), 1)
        self.assertGreaterEqual(len(built['linked']), 8)

    def test_viewer_page_is_self_contained(self):
        page = kit.to_viewer_html(kit.normalize_scene(SIMPLE), note='Fixture note')
        self.assertTrue(page.startswith('<!DOCTYPE html>'))
        self.assertIn('Fixture note', page)
        for remote in ('http://', 'https://', '<script src', '<link'):
            self.assertNotIn(remote, page)

    def test_preview_image_is_drawn(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow is not installed')
        image = kit.render_preview(kit.normalize_scene(SIMPLE), size=(320, 200))
        self.assertEqual(image.size, (320, 200))
        self.assertGreater(len(image.convert('RGB').getcolors(1 << 20) or ()), 20)

    def test_intersecting_surfaces_have_order_independent_pixel_visibility(self):
        from PIL import Image
        near_left = ((0, 0, 1.), (18, 0, .1), (0, 18, 1.))
        middle = ((0, 0, .5), (18, 0, .5), (0, 18, .5))
        layers = [(near_left, 'red'), (middle, 'green')]
        for order in (layers, reversed(layers)):
            image = Image.new('RGB', (20, 20))
            depth = [0.] * 400
            for triangle, name in order:
                color = (255, 0, 0) if name == 'red' else (0, 255, 0)
                kit._draw_triangle(triangle, color, image.load(), depth, 20, 20)
            self.assertEqual(image.getpixel((2, 2)), (255, 0, 0))
            self.assertEqual(image.getpixel((13, 2)), (0, 255, 0))

    def test_large_ground_does_not_push_the_default_camera_away_from_the_subject(self):
        scene = kit.normalize_scene({'objects': [
            {'shape': 'plane', 'size': [1000, 1000, 0], 'at': [0, 0, 0]},
            {'shape': 'box', 'size': [4, 3, 3], 'at': [4, 0, 1.5]}]})
        self.assertEqual(scene['camera']['look_at'], [4., 0., 1.5])
        self.assertLess(max(abs(x) for x in scene['camera']['at']), 15)

    def test_model_axis_conversion_requires_independent_geometric_evidence(self):
        slab = {'name': 'Temple platform', 'shape': 'box', 'at': [0, .5, 0], 'size': [14, 1, 12]}
        parts = [slab]
        for n, x in enumerate((-3, 5)):
            parts.append({'name': f'Tree trunk {n}', 'shape': 'cylinder', 'at': [x, 2, -4], 'height': 4})
            parts.append({'name': f'Tree canopy {n}', 'shape': 'sphere', 'at': [x, 6, -4], 'radius': 2})
        scene = kit.normalize_scene({'objects': parts})
        self.assertIn('Detected Y-up', scene['axis_note'])
        self.assertEqual(scene['objects'][0]['params']['size'], [14, 12, 1])
        self.assertEqual(scene['objects'][2]['at'], [-3, 4, 6])
        self.assertNotIn('axis_note', kit.normalize_scene({'objects': [slab]}))
        self.assertNotIn('axis_note', kit.normalize_scene({'up_axis': 'Z', 'objects': [
            {'name': 'Temple platform', 'shape': 'box', 'size': [14, 12, 1], 'at': [0, 0, .5]},
            {'name': 'Spire', 'shape': 'cone', 'at': [0, 0, 6]}]}))

    def test_declared_y_up_preserves_compound_rotations_lights_and_camera(self):
        angle = [30, 40, 50]
        def convert(v):
            return (v[0], -v[2], v[1])
        point = (1., 2., 3.)
        scene = kit.normalize_scene({'up_axis': 'Y', 'objects': [
            {'shape': 'box', 'size': [2, 3, 4], 'at': [0, 0, 0], 'rotate': angle}],
            'camera': {'at': [1, 6, 3], 'look_at': [0, 2, 0]},
            'lights': [{'type': 'point', 'at': [3, 4, 5]}]})
        before = kit.place([point], [1, 1, 1], angle, [0, 0, 0])[0]
        after = kit.place([convert(point)], [1, 1, 1], scene['objects'][0]['rotate'], [0, 0, 0])[0]
        for a, b in zip(convert(before), after):
            self.assertAlmostEqual(a, b, places=6)
        self.assertEqual(scene['camera']['at'], [1, -3, 6])
        self.assertEqual(scene['lights'][0]['at'], [3, -5, 4])

    def test_arch_and_leaf_are_closed_outward_meshes_at_each_detail_level(self):
        from collections import Counter
        for shape in ('arch', 'leaf'):
            for detail in (.38, .7, 1.):
                vertices, faces = kit.mesh_for(shape, {'size': [4, 2, 5]}, detail)
                triangles = list(kit._triangles(faces))
                self.assertEqual(len(triangles), kit._triangle_estimate(shape, detail))
                edges = Counter((a, b) for face in faces for a, b in zip(face, face[1:]+face[:1]))
                self.assertEqual(set(edges.values()), {1})
                self.assertTrue(all(edges[b, a] == 1 for a, b in edges))
                volume = sum(vertices[a][i] * (vertices[b][(i+1)%3]*vertices[c][(i+2)%3]
                             - vertices[b][(i+2)%3]*vertices[c][(i+1)%3])
                             for a, b, c in triangles for i in range(3))/6
                self.assertGreater(volume, 0)

    def test_gold_orbital_sculpture_builds_editable_metal_rings(self):
        key, scene = kit.template_scene('create a 3D scene of an abstract gold orbital sculpture in Blender')
        self.assertEqual(key, 'sculpture')
        self.assertEqual(scene['title'], 'Orbital study')
        rings = [item for item in scene['objects'] if item['shape'] == 'torus']
        self.assertEqual(len(rings), 6)
        for ring in rings:
            material = scene['materials'][ring['material']]
            self.assertEqual(material['color'], [0.894, 0.702, 0.306])
            self.assertGreater(material['metallic'], .8)
        self.assertEqual(len({tuple(item['rotate']) for item in rings}), 3)

    def test_built_in_designs_fit_the_request_and_their_limits(self):
        cases = {'winter scene in nottingham with snow': 'winter', 'a glowing magic portal': 'portal',
                 'neon cyberpunk city at night': 'city', 'tropical island with palm trees': 'island',
                 'abstract sculpture': 'sculpture'}
        for request, expected in cases.items():
            with self.subTest(request=request):
                key, scene = kit.template_scene(request)
                self.assertEqual(key, expected)
                self.assertLessEqual(kit.statistics(scene)['triangles'], kit.MAX_TRIANGLES)
                self.assertEqual(kit.check_glb(kit.to_glb(scene))['objects'], kit.statistics(scene)['objects'])
        self.assertIn(kit.template_scene('make anything you like, your choice')[0], ('portal', 'sculpture', 'city', 'island', 'winter'))
        self.assertNotEqual(kit.template_scene('your choice')[0], 'winter')

    def test_no_model_requests_preserve_a_supplied_subject_or_an_open_choice(self):
        for request in ('make a 3d design quick one, of your choice', 'make a 3d design offline',
                        'make a 3d design of your choosing without an LLM or API',
                        'make a blender design by your choice using the built-in generator'):
            with self.subTest(request=request):
                self.assertIsNotNone(kit.template_scene(request)[1])
        for request in ('Make a 3D model of an ice dragon in a winter forest',
                        'Make a Blender design of an observatory on the moon',
                        'Make a 3D scene of a teapot on the lunar surface with an impact flash'):
            with self.subTest(request=request):
                self.assertEqual(kit.template_scene(request), (None, None))
        key, plain = kit.template_scene('make a 3d lunar landscape offline')
        self.assertEqual(key, 'lunar')
        self.assertTrue(any('crater' in item['name'].lower() for item in plain['objects']))
        self.assertFalse(any('flash' in item['name'].lower() for item in plain['objects']))


class SavedSceneBrowserTests(unittest.TestCase):
    def test_preview_keeps_the_referenced_artifact_and_never_selects_an_unrelated_file(self):
        from scene_browser import preview_request
        first = {'artifact': 'First Scene.blend'}
        second = {'artifact': 'Second Scene.blend'}
        records = [first, second]
        self.assertEqual(preview_request('open "First Scene.blend" in my browser', records), (first, True))
        self.assertEqual(preview_request('how do i open file sir with browser?', records), (second, False))
        self.assertIsNone(preview_request('open news.html in the browser', records))
        self.assertIsNone(preview_request('open the file in my browser', records + [{'artifact': 'report.pdf'}]))

    def test_real_saved_blend_to_offline_geometry_and_verified_cache(self):
        from agent_core import ProjectTools
        from engine_discovery import find_blender
        from scene_browser import prepare_viewer, verified_viewer
        from workspace_outputs import register_output
        blender = find_blender()
        if not blender:
            self.skipTest('Blender is not installed on this runner')
        with tempfile.TemporaryDirectory(prefix='TalkToAi scene with spaces ') as directory:
            tools = ProjectTools(directory, True, project_only=True)
            source = tools.build_blender_scene(blender, 'import bpy\nbpy.ops.mesh.primitive_cube_add(location=(17,3,-1))')
            record = json.loads(register_output(tools, str(source)))
            preview = prepare_viewer(tools, record, [record])
            page = verified_viewer(tools, preview).read_text(encoding='utf-8')
            meshes = json.loads(page.split('const SCENE=', 1)[1].split(';\nconst canvas', 1)[0])
            self.assertEqual(meshes['centre'], [17, -1, -3])
            self.assertEqual(sum(batch['n'] for batch in meshes['batches']), 36)
            self.assertNotIn('https://', page)
            self.assertEqual(json.loads(register_output(tools, str(source)))['sha256'], record['sha256'])
            with patch.object(tools, '_engine_command', side_effect=AssertionError('A second Blender launch')):
                self.assertEqual(prepare_viewer(tools, record, [record, preview]), preview)
            Path(preview['artifact']).write_text('changed')
            with self.assertRaisesRegex(ValueError, 'changed'):
                verified_viewer(tools, preview)
            tools.act = False
            with self.assertRaisesRegex(ValueError, 'Switch to Act'):
                prepare_viewer(tools, record, [record, preview])
            with self.assertRaisesRegex(ValueError, 'inside the selected project'):
                prepare_viewer(tools, {'artifact': '../another.blend'}, [])


if __name__ == '__main__':
    unittest.main()
