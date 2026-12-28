"""The activity bar's text: what the agent is doing now, in plain words."""
import unittest

from activity_bar import ActivityFeed, describe_tool, surface_observation


class ActivityFeedTests(unittest.TestCase):
    def test_tool_calls_read_as_short_actions(self):
        self.assertEqual(describe_tool('run_command', {'command': 'cmake --build build'}), 'Running: cmake --build build')
        self.assertEqual(describe_tool('write_file', '{"path": "src/main.cpp", "content": "..."}'), 'Writing src/main.cpp')
        self.assertEqual(describe_tool('install_tool', {'name': 'blender'}), 'Installing blender')
        self.assertEqual(describe_tool('run_script', {'language': 'python', 'code': '# setup\nimport bpy\n'}),
                         'Running a python script: import bpy')
        self.assertEqual(describe_tool('build_native', {}), 'Building the C/C++ project')
        self.assertEqual(describe_tool('mystery_tool', None), 'Using mystery tool')
        self.assertLessEqual(len(describe_tool('run_command', {'command': 'x' * 500})), 96)

    def test_surface_card_reports_observations_without_form_values_or_url_queries(self):
        self.assertEqual(describe_tool('browser', {'action':'fill','value':'private input'}), 'Filling a field')
        report = surface_observation('browser', 'wait_for',
            '{"browser":"Brave","url":"https://example.org/?token=private","page":"private body","observed":false}', '.')
        self.assertEqual(report['surface'], 'Brave · example.org')
        self.assertEqual(report['detail'], 'Expected state not observed')
        self.assertNotIn('private', str(report))
        failed = surface_observation('computer', 'fill', 'private error details', '.', failed=True)
        self.assertIn('failed', failed['detail'])
        self.assertNotIn('private', str(failed))
        native = surface_observation('computer', 'click',
            '{"input_delivered":true,"window_after":{"title":"Notes","controls":[{"name":"private"}]}}', '.')
        self.assertIn('1 visible control',native['detail'])
        self.assertIn('Notes',native['surface'])
        self.assertNotIn('private',str(native))

    def test_the_line_shows_the_running_action_and_its_time(self):
        now = [100.0]
        feed = ActivityFeed(clock=lambda: now[0])
        feed.begin()
        feed.tool('run_command', {'command': 'pip install numpy'})
        now[0] += 75
        feed.status('Working - step 3')   # a long command stays visible
        self.assertEqual(feed.line(), 'Running: pip install numpy · 1m 15s')
        feed.result('Exit 1\nerror')
        self.assertIn('Running: pip install numpy · failed', feed.history())
        feed.status('Working - step 4')
        self.assertEqual(feed.line(), 'Working - step 4')
        feed.finish()
        self.assertEqual(feed.line(), 'Done · 1 action')
        self.assertFalse(feed.busy)

    def test_delivery_cards_distinguish_page_pane_and_verification(self):
        def detail(tool, action, text):
            return surface_observation(tool, action, text, '.')['detail']
        self.assertIn('Page moved', detail('browser','scroll','{"scrolled":true}'))
        self.assertIn('Pane stayed', detail('browser','scroll','{"scroll_scope":"control","scrolled":false}'))
        self.assertIn('100% · reached edge', detail('computer','scroll',
                      '{"scrolled":true,"after_percent":100,"at_edge":true}'))
        self.assertIn('position unavailable',detail('computer','scroll','{"scrolled":null}'))
        self.assertEqual(detail('computer','select','{"selection_verified":true}'),'Selection verified')
        self.assertIn('no input sent',detail('browser','set_checked','{"input_delivered":false,"observed":true}'))
        self.assertIn('Clicked once',detail('computer','click_and_wait','{"input_delivered":true,"observed":false}'))
        self.assertIn('Page observed',detail('browser','click','{"input_delivered":true,"page":"sample"}'))


if __name__ == '__main__':
    unittest.main()
