"""Opt-in real browser checks against a disposable loopback HTTP fixture only."""
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from browser_tools import (BrowserTools, browser_port, find_browser_program,
                           compact_browser_observation, _tree_for_model)


class BrowserObservationTests(unittest.TestCase):
    def test_whole_refs_and_delivery_survive_two_rounds_of_compaction(self):
        lines = [f'- button "Item {i}" [ref=s12345678:e{i}]' for i in range(700)]
        lines.append('- button "Finish" [ref=s12345678:e700] [in-view]')
        data = {'page':'\n'.join(lines)+'\n\nVisible page text\nSaved', 'input_delivered':True,
                'text_verified':False, 'observed':False, 'next':'Inspect the form before trying again.',
                'url':'https://fixture.invalid/', 'title':'Local test',
                'links':[{'title':'Example','url':'https://fixture.invalid/'+'x'*5000}]}
        raw = json.dumps(data)
        for bound in (24000,2400,682):
            raw = compact_browser_observation(raw,bound)
            view = json.loads(raw)
            self.assertLessEqual(len(raw),bound)
            self.assertTrue(view['input_delivered'])
            self.assertFalse(view['observed'] or view['text_verified'])
            self.assertIn('button "Finish" [ref=s12345678:e700]',view['page'])
            self.assertIn('Saved',view['page'])
            for line in view['page'].splitlines():
                if '[ref=' in line:
                    self.assertIn(line,lines)

    def test_nested_scroll_region_clips_box_priority(self):
        raw = ('- region "Files" [ref=e1] [box=0,100,400,120]:\n'
               '  - button "Below pane" [ref=e2] [box=0,350,40,40]\n'
               '  - button "In pane" [ref=e3] [box=0,120,40,40]\n'
               '- button "Outside" [ref=e4] [box=0,350,40,40]')
        tree, refs, counts, omitted, roles = _tree_for_model(raw,'gen',set(),(640,500),'button')
        self.assertEqual(roles,{'button':3,'region':1})
        self.assertEqual(omitted,0)
        self.assertEqual(len(refs),3)
        self.assertEqual(counts['Files'],1)
        rows = tree.splitlines()
        self.assertNotIn('[in-view]',rows[0])
        self.assertIn('[in-view]',rows[1])
        self.assertIn('[in-view]',rows[2])

    def test_clipped_control_uses_exact_visible_area_from_zmath(self):
        import zchip_math
        raw='- button "Clipped" [ref=e8] [box=-20,460,80,80]'
        with patch.object(zchip_math,'control_coverage',wraps=zchip_math.control_coverage) as calc:
            tree, *_ = _tree_for_model(raw,'gen',set(),(640,500))
        calc.assert_called_once_with(2400,6400)
        self.assertIn('[partial=37%]',tree)


class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path.startswith('/report'):
            if self.path in ('/report?delayed', '/report?1', '/report?2'):
                time.sleep(.8 if self.path == '/report?2' else .4)
            html='<title>Report</title><h1>Report ready</h1><button onclick="window.close()">Close report</button>'
        elif self.path == '/title-only':
            html='<title>A document title</title><p>A page with no heading.</p>'
        elif self.path == '/long-page':
            html='<title>Scroll demo</title><h1>Start</h1><div style="height:3200px"></div><p>End</p>'
        elif self.path.startswith('/panel'):
            html='''<label>Nested player <input></label><p id="inside">Nested panel ready</p>
<button aria-label="Nested save" onclick="document.querySelector('#inside').textContent='Nested action confirmed'">Save</button>'''
        else:
            html='''<title>Fixture</title><h1>Original fixture</h1>
<button aria-label="Save project" onclick="document.querySelector('#status').textContent='Saved successfully'">+</button>
<p id="status">Waiting</p>
<button onclick="setTimeout(() => document.querySelector('#status').textContent='Delayed save verified',420)">Save asynchronously</button>
<label>Quality <select onchange="document.querySelector('#status').textContent=this.value"><option>Quick</option><option>Balanced</option></select></label>
<label>Player name <input oninput="document.querySelector('#status').textContent=this.value"
  onkeydown="if(event.key === 'Enter') document.querySelector('#status').textContent='Name confirmed'"></label>
<label>Private field <input type="password"></label>
<label>Reverting field <input oninput="this.value='reverted'"></label>
<button aria-label="Duplicate" onclick="document.querySelector('#status').textContent='Selected first duplicate'">A</button>
<button aria-label="Duplicate" onclick="document.querySelector('#status').textContent='Selected second duplicate'">B</button>
<a target="_blank" href="/report">Open report</a>
<a target="_blank" href="/report?delayed">Open delayed report</a>
<button onclick="window.open('/report?1');window.open('/report?2')">Open two reports</button>'''
            if self.path.startswith('/nested'):
                html+=f'<iframe title="Nested panel" src="http://localhost:{self.server.server_port}/panel"></iframe>'
        body=html.encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8')
        self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)


@unittest.skipUnless(os.environ.get('TALKTOAI_BROWSER_ACCEPTANCE')=='1','Opt-in disposable localhost browser acceptance')
class BrowserWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.url=f'http://127.0.0.1:{cls.server.server_port}/'
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(2)
    def _cleanup_profile(self):
        # On Windows the disposable browser's cache utility may release its
        # last file handle just after the parent process exits. Retry only
        # cleanup of this test's directory and propagate any persistent error.
        deadline=time.monotonic()+5
        while True:
            try:
                self.folder.cleanup()
                return
            except OSError as exc:
                if getattr(exc,'winerror',None) not in (5,32,145) or time.monotonic()>=deadline:
                    raise
                time.sleep(.1)

    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self._cleanup_profile)
        self.tools=BrowserTools(self.folder.name,threading.Event());self.addCleanup(self.tools.close)
        self.tools.execute('open',self.url)
    def test_preview_is_a_local_thumbnail_bound_to_the_observed_tab(self):
        import io
        from PIL import Image
        self.tools.execute('inspect')
        with Image.open(io.BytesIO(self.tools.local_preview())) as preview:
            self.assertEqual(preview.format, 'JPEG')
            self.assertLessEqual(preview.width, 480)
            self.assertLessEqual(preview.height, 270)
        self.tools.page.goto(self.url + 'report')
        self.assertIsNone(self.tools.local_preview())

    def test_page_moves_and_reports_when_already_at_the_end(self):
        self.tools.execute('open',self.url+'long-page')
        down=json.loads(self.tools.execute('scroll','down'))
        self.assertTrue(down['scrolled'])
        self.assertGreater(down['offset'],0)
        self.assertTrue(json.loads(self.tools.execute('scroll','bottom'))['at_end'])
        self.assertFalse(json.loads(self.tools.execute('scroll','down'))['scrolled'])
        self.assertEqual(json.loads(self.tools.execute('scroll','top'))['offset'],0)
        self.assertEqual(json.loads(self.tools.execute('back'))['title'],'Fixture')
        self.assertEqual(json.loads(self.tools.execute('forward'))['title'],'Scroll demo')
        with self.assertRaises(ValueError):
            self.tools.execute('scroll','execute')

    def test_accessible_name_click(self):
        result=json.loads(self.tools.execute('click','Save project'))
        self.assertIn('Saved successfully',result['page'])

    def test_long_page_filter_and_bottom_refs_keep_duplicate_detection(self):
        rows=''.join(f'<div style="height:36px"><button>Item {n}</button></div>' for n in range(420))
        self.tools.page.set_content('<button>Archive</button>'+rows+
            '<button>Archive</button><button onclick="this.textContent=\'Done\'">Final action</button>')
        initial=json.loads(self.tools.execute('inspect'))
        self.assertGreater(initial['omitted'],0)
        with self.assertRaisesRegex(ValueError,'2 visible controls'):
            self.tools.execute('click','Archive')
        part=json.loads(self.tools.execute('inspect','item 313'))
        self.assertIn('button "Item 313" [ref=',part['page'])
        self.assertNotIn('Item 312',part['page'])
        end=json.loads(self.tools.execute('scroll','bottom'))
        self.assertTrue(end['at_end'])
        self.assertIn('button "Final action" [ref=',end['page'])
        self.assertTrue(json.loads(self.tools.execute('click_and_wait','Final action','Done'))['observed'])

    def test_nested_scroll_no_page_fallback_or_stale_region(self):
        self.tools.page.set_content('''<section tabindex=0 aria-label="Scroll panel"
            style="width:240px;height:130px;overflow:auto">
            <div style="width:960px;height:1200px">Panel start</div>
            <button>Bottom</button></section><div style="height:3000px">Next section</div>''')
        snap=json.loads(self.tools.execute('inspect'))
        ref=re.search(r'region "Scroll panel" \[ref=([^\]]+)',snap['page'])[1]
        down=json.loads(self.tools.execute('scroll',ref,'down'))
        self.assertTrue(down['scrolled'] and not down['at_end'])
        self.assertEqual(down['scroll_scope'],'control')
        with self.assertRaisesRegex(ValueError,'latest browser inspection'):
            self.tools.execute('scroll',ref,'down')
        end=json.loads(self.tools.execute('scroll','Scroll panel','bottom'))
        self.assertTrue(end['at_end'])
        self.assertFalse(json.loads(self.tools.execute('scroll','Scroll panel','down'))['scrolled'])
        sideways=json.loads(self.tools.execute('scroll','Scroll panel','right'))
        self.assertTrue(sideways['scrolled'])
        self.assertEqual(sideways['axis'],'horizontal')
        with self.assertRaisesRegex(ValueError,'No scrollable area'):
            self.tools.execute('scroll','Bottom','up')
        self.assertEqual(self.tools.page.evaluate('window.scrollY'),0)

    def test_dynamic_duplicate_or_preexisting_status_cannot_trigger_a_click(self):
        self.tools.page.set_content('''<button onclick="window.count++">Confirm</button>
            <p id="msg">Ready</p><script>window.count=0</script>''')
        self.tools.execute('inspect','Confirm')
        self.tools.page.locator('#msg').evaluate("el=>el.textContent='Already done'")
        with self.assertRaisesRegex(ValueError,'already visible'):
            self.tools.execute('click_and_wait','Confirm','Already done')
        self.tools.execute('inspect')
        self.tools.page.locator('button').evaluate('el=>el.after(el.cloneNode(true))')
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            self.tools.execute('click','Confirm')
        self.assertEqual(self.tools.page.evaluate('window.count'),0)

    def test_pending_submit_cannot_be_replayed_by_name_new_ref_or_enter(self):
        for method in ('name','ref','enter'):
            self.tools.page.set_content('''<form onsubmit="window.submits++;event.preventDefault()">
                <button>Send request</button></form><script>window.submits=0</script>''')
            self.tools.execute('inspect')
            first=json.loads(self.tools.execute('click','Send request'))
            ref=re.search(r'button "Send request" \[ref=([^\]]+)',first['page'])[1]
            self.assertTrue(first['input_delivered'])
            with self.assertRaisesRegex(ValueError,'No second input'):
                if method=='enter':
                    self.tools.execute('press','Send request','Enter')
                else:
                    self.tools.execute('click',ref if method=='ref' else 'Send request')
            self.assertEqual(self.tools.page.evaluate('window.submits'),1)

    def test_focused_frame_cannot_replay_submit_with_untargeted_enter(self):
        self.tools.page.set_content('''<iframe srcdoc="<form onsubmit='window.calls++;event.preventDefault()'>
            <button>Request</button></form><script>window.calls=0</script>"></iframe>''')
        self.tools.execute('inspect')
        self.tools.execute('click','Request')
        frame=self.tools.page.frames[1]
        self.assertTrue(frame.evaluate("document.activeElement.matches('button')"))
        with self.assertRaisesRegex(ValueError,'No second input'):
            self.tools.execute('press','Enter')
        self.assertEqual(frame.evaluate('window.calls'),1)

    def test_filtered_view_does_not_allow_duplicate_button_input(self):
        self.tools.page.set_content('''<button onclick="window.calls++">Run once</button>
            <h2>Unrelated heading</h2><script>window.calls=0</script>''')
        self.tools.execute('inspect','Run once')
        first=json.loads(self.tools.execute('click','Run once'))
        self.assertIn('Do not repeat',first['next'])
        with self.assertRaisesRegex(ValueError,'No second input'):
            self.tools.execute('click','Run once')
        self.assertEqual(self.tools.page.evaluate('window.calls'),1)

    def test_transient_success_needs_stable_readback(self):
        self.tools.page.set_content('''<button onclick="window.calls++;
            document.querySelector('output').textContent='Saved';
            setTimeout(()=>document.querySelector('output').textContent='Checking',120);
            setTimeout(()=>{window.final=true;document.querySelector('output').textContent='Saved'},600)
        ">Commit</button><output>Pending</output><script>window.calls=0</script>''')
        self.tools.execute('inspect')
        receipt=json.loads(self.tools.execute('click_and_wait','Commit','Saved'))
        self.assertTrue(receipt['observed'] and receipt['stable'])
        self.assertEqual(self.tools.page.evaluate('[window.final,window.calls]'),[True,1])

    def test_delayed_field_revert_is_not_confirmed(self):
        self.tools.page.set_content('''<label>Nickname<input oninput="
           window.updates=(window.updates||0)+1;setTimeout(()=>this.value='old',140)"></label>''')
        self.tools.execute('inspect')
        state=json.loads(self.tools.execute('fill','Nickname','New'))
        self.assertTrue(state['input_delivered'])
        self.assertFalse(state['observed'] or state['text_verified'])
        self.assertEqual(self.tools.page.evaluate('window.updates'),1)

    def test_result_behind_long_text_is_checked_before_and_after_input(self):
        rows=''.join(f'<p>Long message number {i}</p>' for i in range(600))
        self.tools.page.set_content('''<button onclick="document.querySelector('#signal').textContent='Report done'">Run report</button>'''
            +rows+'<div id="signal">Awaiting approval</div>')
        self.tools.execute('inspect','Run report')
        with self.assertRaisesRegex(ValueError,'already visible'):
            self.tools.execute('click_and_wait','Run report','Awaiting approval')
        self.tools.execute('inspect','Run report')
        receipt=json.loads(self.tools.execute('click_and_wait','Run report','Report done'))
        self.assertTrue(receipt['observed'] and receipt['input_delivered'])

    def test_switch_state_is_verified_without_duplicate_activation(self):
        self.tools.page.set_content('''<button role="switch" aria-label="Grid" aria-checked="false"
          onclick="window.changes=(window.changes||0)+1;this.setAttribute('aria-checked',this.getAttribute('aria-checked')==='true'?'false':'true')">Grid</button>
          <div role="checkbox" aria-label="Some" aria-checked="mixed">Some</div>''')
        self.tools.execute('inspect')
        for value,changed in [('on',True),('on',False),('off',True)]:
            state=json.loads(self.tools.execute('set_checked','Grid',value))
            self.assertTrue(state['observed'])
            self.assertEqual((state['input_delivered'],state['changed']),(changed,changed))
        self.assertEqual(self.tools.page.evaluate('window.changes'),2)
        with self.assertRaisesRegex(ValueError,'known state'):
            self.tools.execute('set_checked','Some','on')

    def test_ambiguous_options_and_protected_global_keys_are_rejected(self):
        self.tools.page.set_content('''<select aria-label="Route"><option>Choose</option>
          <option value=1>Bus</option><option value=2>Bus</option></select>
          <input autocomplete="one-time-code" aria-label="Code">''')
        self.tools.execute('inspect')
        with self.assertRaisesRegex(ValueError,'one exact matching'):
            self.tools.execute('select','Route','Bus')
        self.assertEqual(self.tools.page.locator('select').input_value(),'Choose')
        self.tools.page.locator('input').focus()
        self.tools.execute('inspect')
        with self.assertRaisesRegex(ValueError,'verification-code'):
            self.tools.execute('press','1')
        self.assertEqual(self.tools.page.locator('input').input_value(),'')

    def test_receipt_survives_page_failure_after_input(self):
        with patch.object(self.tools,'_observe',side_effect=RuntimeError('Observation failed')):
            result=json.loads(self.tools.execute('click','Save project'))
        self.assertTrue(result['input_delivered'])
        self.assertIn('Do not repeat',result['next'])
        self.assertEqual(self.tools.page.locator('#status').text_content(),'Saved successfully')
        with self.assertRaisesRegex(ValueError,'Inspect the current'):
            self.tools.execute('click','Save project')

    def test_artifact_masks_editable_fields_and_contenteditable(self):
        from PIL import Image
        self.tools.page.set_content('''<input value="synthetic marker" style="width:380px;height:60px">
            <div contenteditable style="width:380px;height:60px">Second marker</div>''')
        self.tools.execute('inspect')
        image=json.loads(self.tools.execute('screenshot'))
        with Image.open(image['artifact']) as screenshot:
            for selector in ('input','[contenteditable]'):
                bounds=self.tools.page.locator(selector).bounding_box()
                self.assertEqual(screenshot.getpixel((int(bounds['x']+25),int(bounds['y']+20)))[:3],(36,49,69))

    def test_title_and_headings_are_distinct_observations(self):
        report = json.loads(self.tools.execute('inspect'))
        self.assertEqual(report['title'], 'Fixture')
        self.assertEqual(report['headings'], [{'level':1, 'text':'Original fixture'}])
        empty = json.loads(self.tools.execute('open', self.url + 'title-only'))
        self.assertEqual(empty['title'], 'A document title')
        self.assertEqual(empty['headings'], [])
        self.assertFalse(empty['headings_truncated'])

    def test_consecutive_identical_captures_share_one_evidence_file(self):
        first, second, third = [json.loads(self.tools.execute('screenshot')) for _ in range(3)]
        self.assertEqual([first['unchanged_captures'], second['unchanged_captures'], third['unchanged_captures']], [0, 1, 2])
        self.assertEqual(first['artifact'], third['artifact'])
        self.assertEqual(len(list(Path(first['artifact']).parent.glob('*.png'))), 1)
        self.assertEqual(first['headings'][0]['text'], 'Original fixture')
        self.tools.execute('click', 'Save project')
        changed = json.loads(self.tools.execute('screenshot'))
        self.assertEqual(changed['unchanged_captures'], 0)
        self.assertNotEqual(changed['artifact'], first['artifact'])
    def test_checkbox_changes_exactly_once_and_reports_page_reverts(self):
        self.tools.page.set_content('''<label>Alerts <input type="checkbox" onchange="window.events=(window.events||0)+1"></label>
            <label>Revert <input type="checkbox" onchange="this.checked=false"></label>''')
        self.tools.execute('inspect')
        for value,changed in [('on',True),('on',False),('off',True)]:
            report=json.loads(self.tools.execute('set_checked','Alerts',value))
            self.assertTrue(report['observed'])
            self.assertEqual(report['changed'],changed)
        self.assertEqual(self.tools.page.evaluate('window.events'),2)
        self.assertFalse(json.loads(self.tools.execute('set_checked','Revert','on'))['observed'])

    def test_click_and_wait_observes_one_delayed_result(self):
        done=json.loads(self.tools.execute('click_and_wait','Save asynchronously','Delayed save verified'))
        self.assertTrue(done['input_delivered'])
        self.assertTrue(done['observed'])
        with self.assertRaisesRegex(ValueError,'already visible'):
            self.tools.execute('click_and_wait','Save asynchronously','Delayed save verified')
        with self.assertRaisesRegex(ValueError,'exact expected'):
            self.tools.execute('click_and_wait','Save project','')

    def test_input_compares_actual_field_and_option_values(self):
        self.assertTrue(json.loads(self.tools.execute('fill','Player name','Sample'))['text_verified'])
        receipt=json.loads(self.tools.execute('fill','Reverting field','Uncommitted'))
        self.assertFalse(receipt['text_verified'])
        self.assertFalse(receipt['observed'])
        self.assertTrue(json.loads(self.tools.execute('select','Quality','Balanced'))['selection_verified'])

    def test_select_targeted_key_and_wait_for_observable_result(self):
        observation = json.loads(self.tools.execute('select', 'Quality', 'Balanced'))
        self.assertIn('Balanced', observation['page'])
        observation = json.loads(self.tools.execute('press', 'Player name', 'Enter'))
        self.assertIn('Name confirmed', observation['page'])
        self.tools.execute('click', 'Save asynchronously')
        waited = json.loads(self.tools.execute('wait_for', 'Delayed save verified', '3'))
        self.assertTrue(waited['observed'])
        self.assertFalse(json.loads(self.tools.execute('wait_for', 'Another result', '0'))['observed'])
        with self.assertRaisesRegex(PermissionError, 'Name one Store package'):
            self.tools.execute('upload_package', 'Save asynchronously')

    def test_ambiguous_name_never_clicks(self):
        with self.assertRaisesRegex(ValueError,'2 visible controls'):
            self.tools.execute('click','Duplicate')
        self.assertIn('Waiting',self.tools.page.locator('#status').inner_text())

    def test_partner_center_uploads_only_the_reviewed_bytes_without_submitting(self):
        import hashlib
        # Intercept this exact origin inside the disposable browser. No Partner Center traffic leaves the fixture.
        url = 'https://partner.microsoft.com/dashboard/products/example/packages'
        html = '''<title>Partner Center fixture</title><label>Store package <input type="file"
          onchange="document.querySelector('output').textContent=this.files[0].name"></label>
          <output>Waiting</output><button onclick="document.title='Submitted'">Submit for certification</button>'''
        self.tools.page.route(url, lambda route: route.fulfill(content_type='text/html', body=html))
        self.tools.execute('open', url)
        path = Path(self.folder.name) / 'Reviewed.msix'
        path.write_bytes(b'fixture store payload')
        self.tools.approved_partner_package = path.name
        self.tools.approved_partner_digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.tools.execute('upload_package', 'Store package')
        self.assertEqual(self.tools.page.locator('output').inner_text(), path.name)
        self.assertEqual(self.tools.page.title(), 'Partner Center fixture')
        path.write_bytes(b'a different payload')
        with self.assertRaisesRegex(ValueError, 'changed after review'):
            self.tools.execute('upload_package', 'Store package')

    def test_partner_signin_waits_for_the_return_page_without_reporting_the_form(self):
        sign_in = 'https://login.microsoftonline.com/test-only'
        home = 'https://partner.microsoft.com/dashboard/test-only'
        self.tools.page.route(sign_in, lambda route: route.fulfill(content_type='text/html',
            body=f'<title>Private approval form</title><input type=password><script>setTimeout(()=>location.replace("{home}"),750)</script>'))
        self.tools.page.route(home, lambda route: route.fulfill(content_type='text/html',
            body='<title>Store dashboard</title><h1>Products</h1>'))
        notices = []
        self.tools.partner_signin = notices.append
        result = json.loads(self.tools.execute('open', sign_in))
        self.assertTrue(notices)
        self.assertEqual(result['url'], home)
        self.assertIn('Products', result['page'])
        self.assertNotIn('Private approval form', str(result))

    def test_complete_store_draft_uses_only_a_matching_products_verified_package(self):
        import hashlib
        from urllib.parse import urlsplit
        from partner_browser import PartnerDraft
        package = Path(self.folder.name) / 'Sample.msix'
        package.write_bytes(b'known browser upload')
        record = {'path':str(package), 'sha256':hashlib.sha256(package.read_bytes()).hexdigest(),
                  'version':'3.1.0.0', 'identity':'Example.Sample', 'publisher':'CN=Example'}
        base = 'https://partner.microsoft.com/en-us/dashboard/products/9TEST0000001/'
        transitions = []
        def site(route):
            action = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
            transitions.append(action)
            overview = '<a href="identity">Product Identity</a>'
            if 'draft' in transitions:
                overview += '<a href="packages">Packages Status: Complete</a><a href="submitted">Submit for certification</a>'
            else:
                overview += '<a href="draft">Start update</a>'
            pages = {'overview':overview,'identity':'<p>Package/Identity/Name Example.Sample</p><p>Package/Identity/Publisher CN=Example</p>',
                     'draft':'<a href="packages">Packages Status: Not started</a>', 'submitted':'<h1>Update in certification</h1>',
                     'packages':'''<label>Browse <input type=file onchange="document.querySelector('output').textContent=
                         'Validation passed for '+this.files[0].name+' · version 3.1.0.0'"></label><output>Choose a file</output>
                         <a href="overview">Save</a>'''}
            route.fulfill(status=200 if action in pages else 404, content_type='text/html', body=pages.get(action,'Unknown route'))
        self.tools.page.route('https://partner.microsoft.com/**', site)
        other = PartnerDraft(self.tools, {**record, 'publisher':'CN=Different'}, lambda _: None)
        wait = other.wait
        with patch.object(other, 'wait', side_effect=lambda predicate, timeout, message: wait(predicate, min(timeout, 1), message)):
            with self.assertRaisesRegex(ValueError, 'exact package identity and publisher'):
                other.run('Update my Microsoft Store app '+base+'overview')
        self.assertNotIn('draft', transitions)
        driver = PartnerDraft(self.tools, record, lambda _: None)
        receipt = driver.run('Update my Microsoft Store app '+base+'overview')
        self.assertEqual(receipt['product'], '9TEST0000001')
        self.assertFalse(receipt['certifying'])
        self.assertNotIn('submitted', transitions)
        receipt = driver.run('Submit my Microsoft Store update', receipt['product'], True)
        self.assertTrue(receipt['certifying'])
        self.assertEqual(transitions.count('draft'), 1)
        self.assertEqual(transitions.count('submitted'), 1)

    def test_separate_managed_profile_persists_between_store_tasks(self):
        self.tools.close()
        profile = Path(self.folder.name) / 'store-profile'
        for turn in range(2):
            browser = BrowserTools(self.folder.name, threading.Event())
            browser.profile_root = profile
            try:
                browser.execute('open', self.url)
                if turn == 0:
                    browser.page.evaluate("localStorage.setItem('fixture-pref','remembered')")
                else:
                    self.assertEqual(browser.page.evaluate("localStorage.getItem('fixture-pref')"), 'remembered')
            finally:
                browser.close()
    def test_unique_reference_targets_one_duplicate(self):
        snapshot=json.loads(self.tools.execute('inspect'))['page']
        refs=re.findall(r'button "Duplicate" \[ref=([^\]]+)\]',snapshot)
        self.assertEqual(len(refs),2)
        result=json.loads(self.tools.execute('click',refs[1]))
        self.assertIn('Selected second duplicate',result['page'])
        self.assertNotIn('Selected first duplicate',result['page'])
    def test_reference_cannot_act_on_replacement_or_next_observation(self):
        snapshot=json.loads(self.tools.execute('inspect'))['page']
        old_ref=re.search(r'button "Save project" \[ref=([^\]]+)\]',snapshot).group(1)
        self.tools.page.get_by_role('button',name='Save project').evaluate(
            'element => element.replaceWith(element.cloneNode(true))')
        with self.assertRaisesRegex(ValueError,'changed or was replaced'):
            self.tools.execute('click',old_ref)
        self.assertEqual(self.tools.page.locator('#status').inner_text(),'Waiting')
        self.tools.execute('inspect')
        with self.assertRaisesRegex(ValueError,'latest browser inspection'):
            self.tools.execute('click',old_ref)
    def test_same_dom_node_with_changed_name_requires_reinspection(self):
        self.tools.page.get_by_role('button',name='Save project').evaluate(
            "element => element.setAttribute('aria-label', 'Save elsewhere')")
        with self.assertRaisesRegex(ValueError,'changed or was replaced'):
            self.tools.execute('click','Save project')
        self.assertEqual(self.tools.page.locator('#status').inner_text(),'Waiting')
    def test_cross_origin_frame_references_support_edit_and_click(self):
        snapshot=json.loads(self.tools.execute('open',self.url+'nested'))['page']
        field=re.search(r'textbox "Nested player" \[ref=([^\]]+)\]',snapshot).group(1)
        edited=json.loads(self.tools.execute('fill',f'[ref={field}]','Tester'))['page']
        found=self.tools.page.frame_locator('iframe').get_by_label('Nested player')
        self.assertEqual(found.input_value(),'Tester')
        button=re.search(r'button "Nested save" \[ref=([^\]]+)\]',edited).group(1)
        result=json.loads(self.tools.execute('click',button))
        self.assertIn('Nested action confirmed',result['page'])
    def test_editable_values_are_not_exposed_by_aria_or_visible_text(self):
        marker='synthetic-form-fixture'
        self.tools.page.set_content(f'''<p>Ordinary visible page text</p>
<label>Private <input type=password role=button value="{marker}"></label>
<textarea>{marker}</textarea><div contenteditable>{marker}</div>''')
        result=self.tools.execute('inspect')
        self.assertFalse(marker in result,'A synthetic form value reached the tool observation.')
        self.assertIn('Ordinary visible page text',result)
        with self.assertRaisesRegex(ValueError,'password field'):
            self.tools.execute('fill','Private','typed fixture')
    def test_popup_follow_and_closed_popup_recovery(self):
        result=json.loads(self.tools.execute('click','Open report'))
        self.assertTrue(result['url'].endswith('/report'));self.assertIn('Report ready',result['page'])
        self.assertEqual(len(self.tools.context.pages),2)
        result=json.loads(self.tools.execute('click','Close report'))
        self.assertIn('Original fixture',result['page']);self.assertEqual(result['url'],self.url)
        self.assertEqual(len(self.tools.context.pages),1)

    def test_popup_closing_before_click_acknowledgment_returns_to_opener(self):
        from playwright.sync_api import ElementHandle, Error
        self.tools.execute('click', 'Open report')
        real_click = ElementHandle.click
        def delayed_acknowledgment(element, **options):
            real_click(element, **options)
            if not self.tools.page.is_closed():
                self.tools.page.wait_for_event('close', timeout=2500)
            raise Error('Popup closed while acknowledging click')
        with patch.object(ElementHandle, 'click', delayed_acknowledgment):
            result = json.loads(self.tools.execute('click', 'Close report'))
        self.assertEqual(result['url'], self.url)
        self.assertIn('Original fixture', result['page'])
    def test_new_tab_waits_for_its_initial_response(self):
        report = json.loads(self.tools.execute('click', 'Open delayed report'))
        self.assertEqual(report['url'], self.url + 'report?delayed')
        self.assertIn('Report ready', report['page'])
        self.assertEqual(len(report['tabs']), 2)

    def test_click_receipt_when_popup_is_ambiguous(self):
        result=json.loads(self.tools.execute('click_and_wait','Open two reports','Report loaded'))
        self.assertTrue(result['input_delivered'])
        self.assertFalse(result['observed'])
        self.assertIn('Do not click again',result['next'])
        self.assertEqual(len(self.tools.context.pages),3)

    def test_multiple_popups_not_guessed(self):
        original=self.tools.page
        with self.assertRaisesRegex(ValueError,'multiple browser pages'):
            self.tools.execute('click','Open two reports')
        self.assertIs(self.tools.page,original);self.assertEqual(len(self.tools.context.pages),3)
        with self.assertRaisesRegex(ValueError,'Inspect the current'):
            self.tools.execute('click','Save project')
    def test_new_url_requires_fresh_observation(self):
        self.tools.page.goto(self.url+'report')
        with self.assertRaisesRegex(ValueError,'Inspect the current'):
            self.tools.execute('click','Save project')
    def test_reload_at_same_url_invalidates_old_observation(self):
        self.tools.page.reload()
        with self.assertRaisesRegex(ValueError,'Inspect the current'):
            self.tools.execute('click','Save project')
        self.assertEqual(self.tools.page.locator('#status').inner_text(),'Waiting')
    def test_cancel_during_target_resolution_does_not_click(self):
        resolve=self.tools._target
        def stop_after_resolution(target):
            element=resolve(target)
            self.tools.cancel.set()
            return element
        with patch.object(self.tools,'_target',side_effect=stop_after_resolution):
            with self.assertRaises(InterruptedError):self.tools.execute('click','Save project')
        self.assertEqual(self.tools.page.locator('#status').inner_text(),'Waiting')

    def test_unrelated_tab_is_not_selected_as_action_popup(self):
        original=self.tools.page
        resolve=self.tools._target
        def open_unrelated_tab(target):
            element=resolve(target)
            background=self.tools.context.new_page()
            background.goto(self.url+'report')
            return element
        with patch.object(self.tools,'_target',side_effect=open_unrelated_tab):
            result=json.loads(self.tools.execute('click','Save project'))
        self.assertIs(self.tools.page,original)
        self.assertIn('Saved successfully',result['page'])

    def test_browser_errors_are_scoped_and_omit_script_payloads(self):
        original=self.tools.page
        background=self.tools.context.new_page()
        background.evaluate("() => setTimeout(() => { throw Error('Other page fixture marker'); }, 0)")
        background.wait_for_timeout(100)
        isolated=json.loads(self.tools.execute('inspect'))
        self.assertEqual(isolated['errors'],[])
        original.evaluate("() => setTimeout(() => { throw Error('Selected page fixture marker'); }, 0)")
        original.wait_for_timeout(100)
        result=json.loads(self.tools.execute('inspect'))
        self.assertEqual(result['errors'],['Page script reported an error.'])

    def test_tab_switch_and_labelled_fill(self):
        home=json.loads(self.tools.execute('open',self.url))
        home_id=next(tab['id'] for tab in home['tabs'] if tab['current'])
        opened=json.loads(self.tools.execute('new_tab',self.url+'report'))
        self.assertEqual(len(opened['tabs']),2)
        self.assertIn('Report ready',opened['page'])
        reopened=json.loads(self.tools.execute('switch',home_id))
        self.assertEqual(reopened['url'],self.url)
        filled=json.loads(self.tools.execute('fill','Player name','Builder'))
        self.assertIn('Builder',filled['page'])
        with self.assertRaisesRegex(ValueError,'password field'):
            self.tools.execute('fill','Private field','fake fixture text')

    def test_installed_chromium_browsers_launch(self):
        self.tools.close()
        tested=0
        for name in ('brave','chrome','edge'):
            if not find_browser_program(name):continue
            tested+=1
            with self.subTest(browser=name):
                tools=BrowserTools(self.folder.name,threading.Event(),name,strict_browser=True)
                try:
                    result=json.loads(tools.execute('open',self.url))
                    self.assertEqual(result['browser'],name)
                    self.assertIn('Original fixture',result['page'])
                    ref=re.search(r'button "Save project" \[ref=([^\]]+)\]',result['page']).group(1)
                    self.assertIn('Saved successfully',json.loads(tools.execute('click',ref))['page'])
                finally:
                    tools.close()
        if not tested:self.skipTest('No installed Chromium browser for launch')

    def test_local_attachment_selects_tab_without_closing_browser(self):
        self.tools.close()
        executable=find_browser_program('brave') or find_browser_program('chrome') or find_browser_program('edge')
        if not executable:self.skipTest('No installed Chromium browser for CDP attachment')
        profile=Path(self.folder.name)/'test-browser-profile'
        process=subprocess.Popen([executable,f'--user-data-dir={profile}','--headless',
                                  '--remote-debugging-port=0','--disable-gpu','--no-first-run',self.url],
                                 stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.addCleanup(self._stop_browser,process)
        endpoint_file=profile/'DevToolsActivePort'
        deadline=time.monotonic()+15
        while not endpoint_file.is_file() and time.monotonic()<deadline and process.poll() is None:
            time.sleep(.1)
        self.assertTrue(endpoint_file.is_file(),'Disposable browser failed to start its CDP endpoint')
        port=browser_port(endpoint_file.read_text(encoding='ascii').splitlines()[0])
        tools=BrowserTools(self.folder.name,threading.Event(),mode='attach',cdp_port=port)
        try:
            with self.assertRaisesRegex(ValueError,'List the connected browser tabs'):
                tools.execute('inspect')
            deadline=time.monotonic()+7
            tab=None
            while time.monotonic()<deadline and tab is None:
                tabs=json.loads(tools.execute('tabs'))['tabs']
                tab=next((item for item in tabs if item['url']==self.url),None)
                if tab is None:time.sleep(.1)
            self.assertIsNotNone(tab,'Fixture tab was not recognized')
            self.assertIn('Original fixture',json.loads(tools.execute('switch',tab['id']))['page'])
            self.assertIn('Saved successfully',json.loads(tools.execute('click','Save project'))['page'])
        finally:
            tools.close()
        with urlopen(f'http://127.0.0.1:{port}/json/list',timeout=5) as response:
            self.assertTrue(any(item['url']==self.url for item in json.load(response)))

    @staticmethod
    def _stop_browser(process):
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)


if __name__=='__main__':unittest.main()
