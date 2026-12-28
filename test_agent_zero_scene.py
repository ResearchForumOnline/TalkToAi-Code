"""The local Agent Zero portrait must be an editable scene in all export paths."""
import contextlib
import io
import sys
import unittest
from unittest.mock import patch

import scene_kit as kit
from scene_outputs import local_design, requests_local_generator
from test_scene_kit import stand_in_bpy


class PortraitTests(unittest.TestCase):
    def test_explicit_self_portraits_use_the_local_design(self):
        for brief in ('Draw a picture of yourself in Blender', 'Make a Blender design of Agent Zero',
                      'Sculpt yourself in 3D', 'Make a 3D self-portrait', 'Design your avatar in Blender'):
            with self.subTest(brief=brief):
                self.assertTrue(requests_local_generator(brief))
                key, design = kit.template_scene(brief)
                self.assertEqual(key, 'agent_zero')
                self.assertEqual(local_design(brief), design)
                self.assertEqual(design['origin'], 'template')
                kit.check_subject_labels(brief, [o['name'] for o in design['objects']])
                with self.assertRaises(ValueError):
                    kit.check_subject_labels(brief, ['cube'])

    def test_named_character_does_not_steal_other_subjects(self):
        self.assertEqual(kit.template_scene('Agent Zero, make a 3D model of a village')[0], 'winter')
        self.assertEqual(kit.template_scene('Build a 3D model of a red car yourself'), (None, None))
        self.assertFalse(requests_local_generator('Use my local model to design a portrait of Agent Zero'))
        self.assertIsNone(local_design('Make a portrait of yourself in Blender on my desktop'))
        self.assertFalse(kit.agent_zero_request("Make a 3D scene of Agent Zero's desk"))

    def test_editable_portrait_and_glb_have_matching_geometry(self):
        design = local_design('Draw a picture of yourself in Blender')
        meshes = kit.build_meshes(design)
        names = [mesh['name'] for mesh in meshes]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sum(name.startswith('V14 - marker') for name in names), 14)
        self.assertIn('Agent Zero - folded hood', names)
        self.assertIn('Hood - pure shadow', names)
        self.assertIn('Suit - L peaked lapel', names)
        self.assertIn('Suit - R peaked lapel', names)
        stats = kit.statistics(design)
        self.assertEqual(kit.check_glb(kit.to_glb(design)), stats)
        self.assertLess(stats['triangles'], kit.MAX_TRIANGLES)
        module, built = stand_in_bpy()
        with patch.dict(sys.modules, {'bpy': module}), contextlib.redirect_stdout(io.StringIO()):
            exec(kit.to_blender_script(design), {})
        self.assertEqual([mesh.name for mesh in built['meshes']], names)
        self.assertGreater(len(set(obj.location for obj in built['linked'] if obj.name in names)), 20)
        for mesh, obj in zip(meshes, built['linked']):
            for point, local in zip(mesh['vertices'], obj.data.vertices):
                for value, offset, origin in zip(point, local, obj.location):
                    self.assertAlmostEqual(value, offset + origin, places=4)

    def test_loft_is_reserved_for_bounded_built_in_sections(self):
        ring = [[0,0,0], [1,0,0], [0,1,0]]
        with self.assertRaises(ValueError):
            kit.normalize_scene({'objects':[{'shape':'loft', 'rings':[ring,ring]}]})
        for rings in ([ring], [ring, ring[:-1]], [ring, [*ring[:2], [0, 0, float('inf')]]]):
            with self.assertRaises(ValueError):
                kit.normalize_scene({'objects':[{'shape':'loft', 'rings':rings}]}, origin='template')
