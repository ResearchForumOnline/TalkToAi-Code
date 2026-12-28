"""Opt-in Windows UIA acceptance against a disposable native test window.

Set TALKTOAI_UIA_FIXTURE=1 for a scoped accessibility-only test. The separate
TALKTOAI_NATIVE_ACCEPTANCE=1 test also exercises physical clicks and captures.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from computer_tools import ComputerSession, ComputerTools, _observed_action


@unittest.skipUnless(os.name == 'nt' and os.environ.get('TALKTOAI_UIA_FIXTURE') == '1',
                     'Private Windows control fixture is opt-in')
class ScopedDesktopAcceptance(unittest.TestCase):
    def test_isolated_uia_fill_and_click(self):
        """No window enumeration, screenshots, clipboard, key events or pointer fallback."""
        import win32gui
        import win32process
        token = uuid.uuid4().hex[:12]
        title = 'TalkToAi PC Pilot - temporary control test ' + token
        program = r'''
Add-Type -AssemblyName System.Windows.Forms
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @"
public class PilotFixture : System.Windows.Forms.Form {
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override System.Windows.Forms.CreateParams CreateParams {
        get {
            var p = base.CreateParams;
            p.ExStyle |= 0x08000000;
            return p;
        }
    }
}
"@
$form = New-Object PilotFixture
$form.Text = 'TalkToAi PC Pilot - temporary control test TOKEN'
$form.Width = 480; $form.Height = 252
$form.ShowInTaskbar = $false
$form.StartPosition = 'Manual'
$form.Left = 18; $form.Top = 42
$form.MaximizeBox = $false
$field = New-Object System.Windows.Forms.TextBox
$field.AccessibleName = 'Fixture input'
$field.Left = 22; $field.Top = 52; $field.Width = 246
$apply = New-Object System.Windows.Forms.Button
$apply.Text = 'Test input'; $apply.Left = 282; $apply.Top = 50; $apply.Width = 145
$status = New-Object System.Windows.Forms.Label
$status.Text = 'PC Pilot control test. This window will close automatically.'
$status.Left = 22; $status.Top = 16; $status.Width = 418
$flag = New-Object System.Windows.Forms.CheckBox
$flag.Text = 'Test flag'; $flag.Left = 282; $flag.Top = 98
$queued = New-Object System.Windows.Forms.Button
$queued.Text = 'Queue once'; $queued.Left = 282; $queued.Top = 144; $queued.Width = 145
$script:queuedCount = 0
$queued.Add_Click({
    $script:queuedCount++
    if ($script:queuedCount -gt 1) { $status.Text = 'Duplicate submission' }
})
$choices = New-Object System.Windows.Forms.ListBox
$choices.AccessibleName = 'Test list'
$choices.Left = 22; $choices.Top = 92; $choices.Width = 246; $choices.Height = 100
1..24 | ForEach-Object { $null = $choices.Items.Add("Entry $_") }
$script:clicks = 0
$delay = New-Object System.Windows.Forms.Timer
$delay.Interval = 300
$delay.Add_Tick({ $delay.Stop(); $status.Text = 'One verified click' })
$apply.Add_Click({
    $script:clicks++
    if ($field.Text -ceq 'Pilot sample' -and $script:clicks -eq 1) {
        $status.Text = 'Working'
        $delay.Start()
    } else { $status.Text = 'Fixture mismatch' }
})
$form.Controls.AddRange(@($field, $apply, $status, $flag, $choices, $queued))
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 45000
$timer.Add_Tick({ $form.Close() })
$form.Add_Shown({
    $timer.Start()
    [IO.File]::WriteAllText((Join-Path $env:TEMP 'TOKEN.hwnd'), $form.Handle.ToInt64().ToString())
})
[System.Windows.Forms.Application]::Run($form)
'''.replace('TOKEN', token)
        with tempfile.TemporaryDirectory(prefix='TalkToAi-UIA-') as folder:
            ready = Path(folder, token + '.hwnd')
            environment = dict(os.environ, TEMP=folder, TMP=folder)
            # Initialize the native provider before showing the short-lived window.
            provider = ComputerTools(folder,threading.Event())
            provider.connect()
            fixture = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-STA','-Command',program],
                cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                # Load UIA in this process, targeting only the test form's own handle.
                def require_owner():
                    if (fixture.poll() is not None or not win32gui.IsWindow(handle)
                            or win32process.GetWindowThreadProcessId(handle)[1] != fixture.pid
                            or win32gui.GetWindowText(handle) != title):
                        raise InterruptedError('The test window was closed or replaced.')

                class FixturePilot(ComputerTools):
                    def _windows(self):
                        require_owner()
                        self.window_processes = {handle:self._process(handle)}
                        return [{'handle':str(handle), 'title':title, 'pid':fixture.pid}]

                    def _validate_window(self):
                        require_owner()
                        return super()._validate_window()

                    def _validate_control(self, observed):
                        control = super()._validate_control(observed)
                        require_owner()
                        if control.element_info.process_id != fixture.pid or control.top_level_parent().handle != handle:
                            raise AssertionError('Control was not owned by the private fixture.')
                        return control

                    def _click_control(self, observed):
                        raise AssertionError('Physical mouse input is disabled in this fixture.')

                    def _activate(self):
                        raise AssertionError('Foreground changes are disabled in this fixture.')

                engine = FixturePilot(folder,threading.Event())
                engine.desktop = provider.desktop
                deadline = time.monotonic() + 40
                while time.monotonic() < deadline and fixture.poll() is None:
                    if ready.is_file() and ready.stat().st_size:
                        break
                    time.sleep(.05)
                self.assertTrue(ready.is_file(), 'The private form did not start.')
                handle = int(ready.read_text())
                require_owner()
                snapshot = json.loads(engine.execute('find_window',title))
                self.assertEqual(snapshot['handle'], str(handle))
                edit = next(item for item in snapshot['controls'] if item['type']=='Edit')
                receipt = json.loads(_observed_action(engine,'fill',edit['id'],'Pilot sample'))
                self.assertTrue(receipt['input_delivered'])
                self.assertEqual(receipt['input_method'], 'uia_value')
                self.assertTrue(receipt['text_verified'])
                self.assertNotIn('Pilot sample', str(receipt))
                button = next(item for item in receipt['window_after']['controls'] if item['name']=='Test input')
                click = json.loads(_observed_action(engine,'click_and_wait',button['id'],'One verified click'))
                self.assertTrue(click['input_delivered'] and click['observed'])
                self.assertTrue(click['stable'])
                self.assertEqual(click['input_method'], 'uia_invoke')
                snapshot = json.loads(engine.execute('inspect',str(handle),'Test input'))
                with self.assertRaisesRegex(ValueError, 'already visible'):
                    _observed_action(engine,'click_and_wait',snapshot['controls'][0]['id'],'One verified click')
                snapshot = json.loads(engine.execute('inspect',str(handle)))
                self.assertIn('One verified click', [c['name'] for c in snapshot['controls']])
                flag = next(item for item in snapshot['controls'] if item['name'] == 'Test flag')
                toggled = json.loads(_observed_action(engine,'set_checked',flag['id'],'on'))
                self.assertTrue(toggled['input_delivered'] and toggled['observed'])
                same = json.loads(_observed_action(engine,'set_checked','Test flag','on'))
                self.assertFalse(same['input_delivered'])
                self.assertTrue(same['observed'])
                listing = next(item for item in same['window_after']['controls'] if item['type'] == 'List')
                selected = json.loads(_observed_action(engine,'select',listing['id'],'Entry 2'))
                self.assertEqual(selected['input_method'],'uia_selection')
                self.assertTrue(selected['selection_verified'], selected)
                panes = json.loads(engine.execute('inspect','','@scroll'))
                listing = next(item for item in panes['controls'] if item['type'] == 'List')
                self.assertEqual(listing['scroll_percent']['vertical'],0)
                moved = json.loads(_observed_action(engine,'scroll',listing['id'],'down,line,2'))
                self.assertEqual(moved['input_method'],'uia_scroll')
                self.assertTrue(moved['scrolled'] and moved['observed'], moved)
                self.assertGreater(moved['after_percent'], moved['before_percent'])
                self.assertNotIn('Pilot sample', str(moved))
                submitted = json.loads(_observed_action(engine,'click','Queue once',''))
                self.assertTrue(submitted['input_delivered'])
                self.assertFalse(submitted['labels_changed'])
                again = next(row['id'] for row in submitted['window_after']['controls'] if row['name']=='Queue once')
                with self.assertRaisesRegex(ValueError, 'No second input'):
                    _observed_action(engine,'click',again,'')
                refreshed = json.loads(engine.execute('inspect'))
                self.assertNotIn('Duplicate submission', [row['name'] for row in refreshed['controls']])
            finally:
                if fixture.poll() is None:
                    fixture.terminate()
                fixture.wait(timeout=5)


@unittest.skipUnless(os.name == 'nt' and os.environ.get('TALKTOAI_NATIVE_ACCEPTANCE') == '1',
                     'Native Windows test window is opt-in')
class NativeDesktopAcceptance(unittest.TestCase):
    def test_observe_fill_click_observe(self):
        with tempfile.TemporaryDirectory(prefix='TalkToAi-Control-Test-') as folder:
            script=Path(folder)/'fixture.ps1'
            script.write_text('''Add-Type -AssemblyName System.Windows.Forms
$form = New-Object System.Windows.Forms.Form
$form.Text = 'TalkToAi disposable control acceptance'
$form.Width = 520; $form.Height = 250
$inputBox = New-Object System.Windows.Forms.TextBox
$inputBox.AccessibleName = 'Acceptance player name'
$inputBox.Left = 20; $inputBox.Top = 20; $inputBox.Width = 250
$button = New-Object System.Windows.Forms.Button
$button.Text = 'Apply fixture'; $button.Left = 290; $button.Top = 20; $button.Width = 150
$label = New-Object System.Windows.Forms.Label
$label.Text = 'Fixture ready'; $label.Left = 20; $label.Top = 80; $label.Width = 440
$plain = New-Object System.Windows.Forms.Label
$plain.Text = 'Click plain label'; $plain.Left = 20; $plain.Top = 120; $plain.Width = 170; $plain.Height = 35
$plain.Add_Click({ $label.Text = 'Plain label received one click' })
$script:clicks = 0
$button.Add_Click({
    $script:clicks++
    $label.Text = 'Hello ' + $inputBox.Text
    if ($script:clicks -gt 1) { $label.Text += ' click ' + $script:clicks }
})
$check = New-Object System.Windows.Forms.CheckBox
$check.Text = 'Verify checkbox'
$check.Left = 20; $check.Top = 166; $check.Width = 170
$form.Controls.AddRange(@($inputBox,$button,$label,$plain,$check))
[System.Windows.Forms.Application]::Run($form)
''',encoding='utf-8')
            fixture=subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script)],
                                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            session=ComputerSession(folder,threading.Event())
            try:
                target=None; deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    windows=json.loads(session.execute('windows'))
                    target=next((w for w in windows if w['title']=='TalkToAi disposable control acceptance'),None)
                    if target:break
                    time.sleep(.2)
                self.assertIsNotNone(target,'Disposable native window was not observable')
                observed=json.loads(session.execute('find_window',target['title']))
                self.assertTrue(observed['observed'])
                self.assertEqual(observed['handle'],target['handle'])
                control=next(c for c in observed['controls'] if c['type']=='Edit')
                session.execute('fill',control['id'],'Builder')
                observed=json.loads(session.execute('inspect'))
                edit=next(c for c in observed['controls'] if c['type']=='Edit')
                self.assertEqual(json.loads(session.execute('verify_text',edit['id'],'Builder')),{'observed':True})
                button=next(c for c in observed['controls'] if c['name']=='Apply fixture')
                receipt=json.loads(session.execute('click_and_wait',button['name'],'Hello Builder'))
                self.assertTrue(receipt['input_delivered'])
                self.assertTrue(receipt['observed'])
                with self.assertRaisesRegex((RuntimeError,ValueError),'already visible'):
                    session.execute('click_and_wait',button['name'],'Hello Builder')
                observed=json.loads(session.execute('wait_for',target['handle'],'Hello Builder'))
                self.assertTrue(observed['observed'], observed)
                self.assertEqual(observed['controls'][0]['name'], 'Hello Builder')
                selected=json.loads(session.execute('inspect',target['handle'],'Apply fixture'))
                self.assertEqual([control['name'] for control in selected['controls']],['Apply fixture'])
                image=json.loads(session.execute('screenshot'))
                self.assertTrue(Path(image['artifact']).is_file())
                left,top,_,_=image['window_bounds']
                x1,y1,x2,y2=selected['controls'][0]['bounds']
                session.execute('click_point','',f'{(x1+x2)//2-left},{(y1+y2)//2-top}')
                observed=json.loads(session.execute('wait_for',target['handle'],'Hello Builder click 2'))
                self.assertTrue(observed['observed'], observed)
                self.assertEqual([control['name'] for control in observed['controls']],['Hello Builder click 2'])
                session.execute('inspect')
                session.execute('click','Click plain label')
                observed=json.loads(session.execute('inspect','','Plain label received one click'))
                self.assertEqual([control['name'] for control in observed['controls']],['Plain label received one click'])
                checkbox = json.loads(session.execute('inspect', '', 'Verify checkbox'))['controls'][0]
                self.assertEqual(checkbox['checked'], 'off')
                receipt = json.loads(session.execute('set_checked', checkbox['id'], 'on'))
                self.assertTrue(receipt['observed'])
                checkbox = json.loads(session.execute('inspect', '', 'Verify checkbox'))['controls'][0]
                self.assertEqual(checkbox['checked'], 'on')
                session.close()
                self.assertTrue(any(item['handle']==target['handle'] for item in json.loads(session.execute('windows'))))
            finally:
                session.close()
                if fixture.poll() is None:fixture.terminate()
                fixture.wait(timeout=10)


if __name__=='__main__':unittest.main()
