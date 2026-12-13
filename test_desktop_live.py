"""Opt-in Windows UIA acceptance against a disposable native test window.

Set TALKTOAI_NATIVE_ACCEPTANCE=1 to run; never drives an existing user window.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from computer_tools import ComputerSession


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
