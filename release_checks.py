"""Packaged-runtime smoke test. No user files, credentials or paid API calls."""
import json
import tempfile
import threading
import os
import re
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path


_MODEL_FIXTURE = b'GGUFtalktoai-store-fixture'


def _check_store_model_upgrade(folder, port):
    """Exercise a real HTTP range transfer using the exact 8.8 Store Qwen cache keys."""
    import hashlib
    from unittest.mock import patch
    import model_library
    from model_storage import display_path, native_path

    entry = model_library.ModelFile(model_library.QWEN_FILE.name, len(_MODEL_FIXTURE),
                                    hashlib.sha256(_MODEL_FIXTURE).hexdigest())
    with tempfile.TemporaryDirectory(dir=native_path(folder)) as temp:
        root = (Path(temp) / 'AppData' / 'Local' / 'Packages' / 'talktoai.TalkToAiCode-AICodingStudio_hj8h1ht46zkh6'
                / 'LocalCache' / 'Local' / 'TalkToAiCodeStore' / 'models')
        legacy = (root / '.partial' / 'd3c802c79ad2855215276e1093f5332d495ffde32f28322c4513398b92ce39ad'
                  / 'a33b3ef7ee7f07bcfed9405d1af59fdec88d96134efb43e76e945b717b61ca1c')
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(_MODEL_FIXTURE[:4])
        args = (model_library.QWEN_REPO, model_library.QWEN_REVISION, [entry], display_path(root),
                '', threading.Event(), lambda *_: None)
        with patch.object(model_library, 'HF_URL', f'http://127.0.0.1:{port}/model-check'):
            _, [verified] = model_library.download_files(*args)
            model_library.download_files(*args)
        return len(str(display_path(legacy))) > 260 and not legacy.exists() and verified.read_bytes() == _MODEL_FIXTURE


def _project_python_smoke(folder):
    """Create art through the real shell, including an offline dependency on packaged Windows."""
    import base64
    import hashlib
    import sys
    import zipfile
    from unittest.mock import patch
    from agent_core import ProjectTools
    from project_python import bundled_python

    with tempfile.TemporaryDirectory(dir=folder, prefix='project Python ') as temp:
        root = Path(temp).resolve()
        tools = ProjectTools(root, act=True, project_only=True)

        def command(text):
            result = tools.execute('run_command', {'command': text})
            if not result.startswith('Exit 0\n'):
                raise RuntimeError('Project Python smoke failed. ' + result[-2000:])
            return result

        offline = os.name == 'nt' and getattr(sys, 'frozen', False)
        with patch('project_python._path_executables', return_value=()):
            if offline:
                package = 'talktoai_fixture_palette'
                version = '1.0'
                dist = f'{package}-{version}.dist-info'
                wheel = f'{package}-{version}-py3-none-any.whl'
                files = {
                    package + '.py': b"COLOR = '#2468AC'\n",
                    dist + '/METADATA': b'Metadata-Version: 2.1\nName: talktoai-fixture-palette\nVersion: 1.0\n',
                    dist + '/WHEEL': b'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n',
                }
                records = []
                with zipfile.ZipFile(root / wheel, 'w') as archive:
                    for name, data in files.items():
                        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')
                        records.append(f'{name},sha256={digest},{len(data)}')
                        archive.writestr(name, data)
                    records.append(dist + '/RECORD,,')
                    archive.writestr(dist + '/RECORD', '\n'.join(records) + '\n')
                command(f'python -m pip install --no-index --no-deps --no-cache-dir {wheel}')
            else:
                (root / 'talktoai_fixture_palette.py').write_text("COLOR = '#2468AC'\n", encoding='utf-8')
            tools.execute('write_file', {'path': 'make art.py', 'content':
                "import json, sys\nfrom pathlib import Path\nimport talktoai_fixture_palette as palette\n"
                "Path('gallery.html').write_text('<svg fill=' + palette.COLOR + '></svg>', encoding='utf-8')\n"
                "print(json.dumps({'python': sys.executable, 'palette': palette.__file__}))\n"})
            receipt = json.loads(command("python 'make art.py'").split('\n', 1)[1])
            if offline:
                if not Path(receipt['python']).samefile(bundled_python()):
                    return False
                from updates import is_store_package
                if is_store_package():
                    output = command("python -c 'print(317)' | ForEach-Object { $_.Trim() }")
                    if output.splitlines()[-1] != '317':
                        return False
                packages = root / '.talktoai-code' / 'python-packages'
                if not Path(receipt['palette']).resolve().is_relative_to(packages):
                    return False
            return (root / 'gallery.html').read_text(encoding='utf-8') == '<svg fill=#2468AC></svg>'


def _autonomous_question_smoke(folder):
    from unittest.mock import patch
    from agent_core import run_agent_zero

    def reply(text='', **calls):
        message = {'content': text}
        if calls:
            message['tool_calls'] = [{'function': {'name': name, 'arguments': arguments}}
                                     for name, arguments in calls.items()]
        return iter([{'message': message, 'done': True}])

    root = Path(folder, 'answer-task')
    root.mkdir()
    question = 'What greeting name should I use?'
    events = []
    initial = [{'role':'user','content':'Create a Python script that prints a greeting.'}]
    responses = [reply(ask_user={'question':question}),
                 reply(write_file={'path':'hello.py','content':"print('Hello Ada')\n"}),
                 reply('Greeting saved and checked.')]
    with (patch('agent_core.stream_chat', side_effect=responses),
          patch('agent_core.model_supports_vision', return_value=False)):
        def run(history):
            run_agent_zero('http://127.0.0.1:11434', 'fixture', history, root, True, threading.Event(),
                           lambda kind, data: events.append((kind, data)), keep_going=True)

        run(initial)
        if ('question_pending', {'question':question}) not in events or (root / 'hello.py').exists():
            return False
        run([*initial, {'role':'assistant','content':question},
             {'role':'user','content':'Ada','answers_task_question':True}])
    return (root / 'hello.py').read_text(encoding='utf-8') == "print('Hello Ada')\n" and events[-1] == ('status','Ready')


def _offline_scene_checklist_smoke(folder):
    """Save a real offline scene and let its registered evidence advance the checklist."""
    import base64
    import hashlib
    from agent_core import ProjectTools
    from chat_intent import scene_creation_brief
    from scene_browser import prepare_viewer, preview_request, verified_viewer
    from scene_kit import check_glb
    from scene_outputs import build_scene_files, local_design, requests_local_generator
    import task_checklist

    root = Path(folder, 'offline scene')
    root.mkdir()
    tools = ProjectTools(root, True, project_only=True)
    brief = scene_creation_brief('Create a 3D scene of a lunar landscape offline')
    if not brief or not requests_local_generator(brief):
        return False
    task = {'project': str(root), 'messages': [{'role': 'user', 'content': brief}]}
    plan = task_checklist.begin(task, brief, scene=True)
    events = []
    _, verification, _ = build_scene_files(tools, local_design(brief), None,
                                           lambda kind, data: events.append((kind, data)))
    artifacts = [data for kind, data in events if kind == 'artifact']
    primary = verification['primary_output']
    name, digest = primary['name'], primary['sha256']
    model_file = root / name
    model_bytes = model_file.read_bytes()
    if (verification['status'] != 'passed' or model_file.suffix != '.glb'
            or hashlib.sha256(model_bytes).hexdigest() != digest):
        return False
    registered = {(Path(record['artifact']).name, record['sha256']) for record in artifacts}
    task_checklist.observe(plan, verification, {(name, '0' * 64), ('unrelated.glb', digest)})
    if any(item['status'] != 'pending' for item in plan['steps']):
        return False
    task_checklist.observe(plan, verification, registered)
    shown = task_checklist.apply(task, task_checklist.command('Show my to-do list'))
    if len(shown['steps']) != 2 or not all(
            item['status'] == 'completed' and item.get('basis') == 'observed' and item.get('evidence') == name
            for item in shown['steps']):
        return False
    choice = preview_request('how do i open file sir with browser?', artifacts)
    if not choice or choice[1] or choice[0]['sha256'] != digest:
        return False
    viewer = prepare_viewer(tools, choice[0], artifacts)
    page = verified_viewer(tools, viewer).read_text(encoding='utf-8')
    embedded = re.search(r'^const SCENE=(\{.*\});$', page, re.M)
    if not embedded or re.search(r'https?://', page):
        return False
    batches = json.loads(embedded[1])['batches']
    # The standalone viewer stores three uint16 vertex indices per triangle.
    triangles = sum(len(base64.b64decode(batch['i'], validate=True)) for batch in batches) // 6
    return triangles > 0 and triangles == check_glb(model_bytes)['triangles']


def _check_live_hands():
    """Exercise the installed call screen and actual rendered pixels, offline."""
    import hashlib
    from unittest.mock import patch
    from PySide6.QtTest import QTest
    from ai_person import PersonPage
    from live_gestures import ArmSurface, Gestures
    from hand_actions import Hands,hand_sequence,hand_pose

    surface=ArmSurface()
    for hood in (False, True):
        seen=[{},{}]
        for right in range(6):
            for left in range(6):
                poses=hand_sequence(f'Hold up {right} fingers on one hand and {left} fingers on the other')
                if poses!=(Hands(left,right),):
                    return False
                targets=hand_pose(poses,1.2)[1]
                arms=Gestures(42).sample(1.2,1.36,(0.,)*14,targets)[1]
                if not surface.draw(arms,hood) or not surface.palms_visible(arms):
                    return False
                for side,(x,n) in enumerate(((0,right),(578,left))):
                    region=surface.layer.copy(x,0,510,570)
                    digest=hashlib.sha256(region.constBits()).digest()
                    if seen[side].setdefault(n,digest)!=digest:
                        return False
        if any(len(set(hand.values()))!=6 for hand in seen):
            return False
    with tempfile.TemporaryDirectory() as folder, patch('ai_person.reply') as model:
        page=PersonPage(folder,motion=True)
        try:
            with patch.object(page.voice,'listen'):
                page.resize(1152,768)
                page.show()
                QTest.qWait(25)
                page.voice.active=True
                page.voice.muted=True
                stage=page.stage
                quiet=Gestures(14)
                from live_gestures import DOWN
                if any(quiet.sample(n/30,1.15,(0.,)*14,None,'speaking',.92,True)[1]!=DOWN
                       for n in range(360)):
                    return False
                for text,expected in (
                        ('AI Person, show me all your fingers please',Hands(5,5)),
                        ('Show me two fingers on your left hand',Hands(2)),
                        ('Now three on the other hand',Hands(None,3)),
                        ('Show two fingers and one finger. Right hand, left hand.',Hands(1,2)),
                        ('Two fingers on one hand and three on the other',Hands(3,2)),
                        ('I did not see anything',Hands(3,2)),
                        ('Switch hands',Hands(2,3))):
                    before=len(page.history)
                    page.voice._heard(text)
                    deadline=time.monotonic()+2
                    while len(page.history)==before and time.monotonic()<deadline:
                        QTest.qWait(10)
                    if len(page.history)!=before+2 or stage.hand_steps!=(expected,):
                        return False
                    stage.hand_started=time.monotonic()-1.2
                    if stage.grab().isNull() or stage.presented_hand!=expected:
                        return False
                    deadline=time.monotonic()+2
                    while page.hand_entry is not None and time.monotonic()<deadline:
                        QTest.qWait(10)
                    if not page.history[-1].get('content','').startswith('Displayed'):
                        return False
                page.submit('Hands down')
                return not stage.hand_steps and not model.called
        finally:
            page.voice.active=False
            page.close()


def smoke(destination):
    from model_library import DEFAULT_LOCAL_MODEL
    from runtime_diagnostics import REPLY_CHECK_PROMPT, last_reply_check, measure_local_reply
    result={}
    chat_requests=[]
    model_ranges=[]
    desktop_worker_check=os.name=='nt' and os.environ.get('TALKTOAI_VERIFY_WINDOWS_WORKER')=='1'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if self.path != '/api/chat':
                self.send_error(404)
                return
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            chat_requests.append(request)
            text = 'I will remember Luna.' if len(chat_requests) == 1 else 'Luna.'
            if request['messages'][-1]['content'] == REPLY_CHECK_PROMPT:
                text = '</think>\n\n5'
            body = (json.dumps({'message': {'content': text}, 'done': True}) + '\n').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ('/api/tags','/api/ps'):
                models = [{'name':DEFAULT_LOCAL_MODEL,'digest':'a'*64}] if self.path == '/api/tags' else []
                data = json.dumps({'models':models}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path.startswith('/model-check/'):
                requested = self.headers.get('Range')
                model_ranges.append(requested)
                data = _MODEL_FIXTURE
                if requested == 'bytes=4-':
                    self.send_response(206)
                    self.send_header('Content-Range', f'bytes 4-{len(data)-1}/{len(data)}')
                    data = data[4:]
                else:
                    self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers()
            if self.path=='/report':
                self.wfile.write(b'<title>Report</title><h1>Packaged report ready</h1>')
            elif self.path == '/art-check':
                self.wfile.write(art_page.read_bytes())
            else:
                self.wfile.write(b'<label>Player<input aria-label="Player"></label><button aria-label="Start" onclick="document.querySelector(\'h1\').textContent=\'Hello \'+document.querySelector(\'input\').value">+</button><h1>Ready</h1><a href="/report" target="_blank">Open report</a>')
    server=None;browser=None
    try:
        from PySide6.QtWidgets import QApplication
        from zero_avatar import STATES, ZeroAvatar
        qt_app = QApplication.instance() or QApplication([])
        from connection_center import ConnectionCenter, astra_profile
        from connection_requests import request as connection_request, private_draft
        from PySide6.QtWidgets import QLineEdit,QWidget
        from providers import request_effort
        from ionq_telemetry import _format_backends
        owner=QWidget()
        owner.config={}
        owner.set_ionq_telemetry=lambda checked:None
        with tempfile.TemporaryDirectory() as sample:
            panel=ConnectionCenter(owner,Path(sample),Path(sample)/'profiles.json')
            result['guided_connections']=bool(
                panel.tabs.count()==4 and panel.repo_action.count()>=9 and
                all(f.echoMode()==QLineEdit.Password for f in (panel.token,panel.ai_key,panel.ion_key)) and
                connection_request('connect my github')==('github','signin') and
                not private_draft('ghp_'+'x'*24))
            profile=astra_profile('max')
            result['astra_api']=bool(profile.is_openai and profile.model=='gpt-6.3-astra'
                and profile.api_mode=='responses' and request_effort(profile)=='max' and not profile.fallback_enabled)
            sample_qpu=dict(backend='qpu.test',status='available',qubits=32,average_queue_time=60000)
            result['ionq_compare']='qpu.test · 1.0 min' in _format_backends([sample_qpu],24).splitlines()[1]
            panel.close()
            owner.deleteLater()
        from PySide6.QtTest import QTest
        from person_stage import PersonStage
        from person_audio import native_analyser, SpeechTrack
        from live_gestures import LABELS, direction
        from call_effects import _tracks
        from call_motion import AGENTS, portrait as agent_portrait
        from hand_actions import Hands, hand_sequence
        import sys
        assets=Path(__file__).resolve().parent/'assets'
        result['no_call_clips']=not getattr(sys,'frozen',False) or not any(
            f.suffix.lower() in ('.mp4','.frames','.mov','.avi','.webm') or
            f.name in ('idle.jpg','waking.jpg','complete.jpg','making.jpg','typing.jpg','working.jpg')
            for folder in ('zero-video','zero-avatar') for f in (assets/folder).rglob('*'))
        avatar=ZeroAvatar()
        avatar.show()
        qt_app.processEvents()
        for state in STATES:
            avatar.display(state,state)
        before=avatar.portrait.grab().toImage()
        QTest.qWait(190)
        result['zero_live_avatar']=avatar.portrait.ready and before!=avatar.portrait.grab().toImage()
        avatar.close()
        stage=PersonStage(Path(destination).parent)
        stage.resize(864,648)
        stage.show()
        qt_app.processEvents()
        stage.timer.stop()
        result['zero_native_audio']=native_analyser() is not None
        stage.playback(SpeechTrack((('wide',.6),)*12,.04))
        camera=stage.film
        source=camera.read(1)
        result['zero_portrait']=(source.width(),source.height())==(1056,792)
        result['zero_speech_surface']=False
        if camera.surface:
            shut=camera.surface.draw(source,1,[0,1]+[0]*14)
            opened=camera.surface.draw(source,1,[0]*4+[1]+[0]*11)
            result['zero_speech_surface']=bool(camera.motion and shut and opened
                and shut.copy(415,345,185,70)!=opened.copy(415,345,185,70)
                and shut.copy(490,435,60,45)!=opened.copy(490,435,60,45)
                and shut.copy(380,180,255,85)==opened.copy(380,180,255,85))
        stage.playback(None)
        stage.call_agent='angry'
        result['zero_call_effects']=stage.effect_agent()=='angry' and len(_tracks().get('portrait/speaking',()))==250
        result['zero_responsive_call']=all(not agent_portrait(key).isNull() for key in AGENTS)
        result['live_motion']=True
        result['ai_person_hd_gestures']=all(direction(label)==(key,) for key,label in LABELS.items())
        poses=hand_sequence('Show four fingers on your left hand and two on your right')
        result['zero_gloves']=poses==(Hands(4,2),)
        for hood in (False,True):
            stage.set_faceless(hood)
            rig=stage.rigs[hood]
            a=rig.render((0.,)*14,0.)
            b=rig.render((.073,-.05,.028)+(0.,)*11,.5)
            result['live_motion'] &= stage.live_mode and not a.isNull() and not b.isNull() and a!=b
            stage.status('listening','Listening')
            stage.input_level(.05)
            stage.listen_cue()
            stage.show_hands(poses)
            stage.hand_started=time.monotonic()-1.
            closeup=stage.grab().toImage()
            result['zero_responsive_call'] &= rig.motion.active
            result['zero_gloves'] &= stage.presented_hand==Hands(4,2) and stage.gestures.layer.width()==1088
            if hood:
                black=closeup.pixelColor(closeup.width()//2,closeup.height()//3)
                result['faceless_agent_zero']=max(black.getRgb()[:3])<8
            stage.perform(['wave'])
            stage.performance.transition=None
            stage.performance.start=time.monotonic()-1.1
            stage.grab()
            first=stage.gestures.layer.copy()
            stage.performance.start=time.monotonic()-1.45
            stage.grab()
            changed=stage.waving and not first.isNull() and first!=stage.gestures.layer
            result['ai_person_hd_gestures'] &= changed
            if hood:
                result['faceless_motion']=changed
            stage.interrupt()
        stage.close()
        result['zero_paired_hands']=_check_live_hands()
        if os.name=='nt':
            import pywinauto
            result['computer_dependency']=pywinauto.__version__
            if getattr(__import__('sys'),'frozen',False):
                import ctypes
                user32=ctypes.windll.user32
                user32.GetThreadDpiAwarenessContext.restype=ctypes.c_void_p
                user32.AreDpiAwarenessContextsEqual.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
                result['per_monitor_v2']=bool(user32.AreDpiAwarenessContextsEqual(user32.GetThreadDpiAwarenessContext(),ctypes.c_void_p(-4)))
        else:
            result['computer_dependency']='Windows-only PC Pilot; portable browser checks remain available'
        from ethics_policy import verify_release_policy
        result['operating_policy']=verify_release_policy()['status']=='verified'
        import paramiko
        from ssh_login_dialog import ServerLoginDialog
        result['ssh_login_runtime'] = callable(ServerLoginDialog) and paramiko.RSAKey.generate(2048).fingerprint.startswith('SHA256:')
        from providers import ProviderProfile, configure_request
        free_profile=ProviderProfile('Packaged free fixture','https://openrouter.ai/api/v1','openrouter/free',cost_tier='free',free_only=True)
        free_request=configure_request(free_profile,{'models':['paid/fixture'],'plugins':[{'id':'web'}]}, {})
        result['free_provider_policy']=(free_request['model']=='openrouter/free'
            and free_request['provider']['max_price']=={'prompt':0,'completion':0,'request':0,'image':0}
            and free_request['provider']['require_parameters'] and 'models' not in free_request and 'plugins' not in free_request)
        if os.name=='nt':
            from control_cancel import EscapeCancel
            escape=EscapeCancel()
            try:result['escape_hook_registration']=escape.arm(lambda:None)
            finally:escape.disarm()
        from browser_tools import BrowserTools
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        import agent_core
        previous_provider, previous_pool = agent_core.ACTIVE_PROVIDER, agent_core.ACTIVE_PROVIDER_POOL
        chat_history = []
        visible_replies = []
        try:
            agent_core.set_active_provider(None)
            for prompt, performance in (('Remember Luna.', {}), ('What was her name?', {'ollama_keep_alive':'4h'})):
                chat_history.append({'role': 'user', 'content': prompt})
                events = []
                agent_core.run_conversation(f'http://127.0.0.1:{server.server_port}', 'fixture-chat', chat_history,
                                             threading.Event(), lambda kind, value: events.append((kind, value)), performance)
                visible_replies.append(''.join(value for kind, value in events if kind == 'delta'))
                chat_history.extend(value for kind, value in events if kind == 'message')
        finally:
            agent_core.set_active_provider(previous_provider, previous_pool)
        result['conversation_round_trip'] = (visible_replies == ['I will remember Luna.', 'Luna.']
            and len(chat_requests) == 2 and all('tools' not in request for request in chat_requests)
            and chat_requests[1]['messages'][1:] == chat_history[:3]
            and chat_history[-1] == {'role': 'assistant', 'content': 'Luna.'})
        result['local_model_retention'] = [request.get('keep_alive') for request in chat_requests] == ['60m','4h']
        from chat_intent import chat_requests_tools, media_request
        from media_generation import generate_media
        result['automatic_chat_tools'] = (chat_requests_tools('Hi, can you open Brave and inspect the downloads?')
                                          and chat_requests_tools('Review the implementation, tests and README in this project.')
                                          and not chat_requests_tools('Show me how to open Brave.'))
        result['local_media_entrypoints'] = (callable(generate_media)
                                             and media_request('Create an image of a pine tree.')[0] == 'image'
                                             and media_request('Make a short video of rainfall.')[0] == 'video')
        from agent_focus import resolve_focus
        from project_workers import plan_reviews
        games_request = 'Review gameplay, tests and asset licenses in this Godot project.'
        game_focus = resolve_focus('auto', games_request)
        shopping_request = 'Find a 2 TB SSD under £100.'
        result['agent_specialties'] = (agent_core.AGENT_NAME == 'Agent Zero' and game_focus == 'game'
            and resolve_focus('auto', 'Review sources, methods and claims in my research project.') == 'research'
            and resolve_focus('writing', games_request) == 'writing'
            and resolve_focus('auto', shopping_request) == 'shopping' and chat_requests_tools(shopping_request)
            and [item.role for item in plan_reviews(games_request, focus=game_focus)] ==
                ['gameplay_reviewer','playtest_reviewer','asset_reviewer'])
        from inkling_models import INKLING_PRESETS, INKLING_REPO, preset_for_hub
        from inspect import signature
        from inkling_cuda import CUDA_ARCHIVES
        from inkling_runtime import InklingRuntime, InklingStatus, _GpuDevice, _offloaded_layers
        from model_library import QWEN_LOCAL_MODEL
        q8 = INKLING_PRESETS['q8']
        result['inkling_support'] = (
            callable(InklingRuntime.start) and QWEN_LOCAL_MODEL == 'qwen3.6:35b'
            and preset_for_hub(INKLING_REPO, [q8.legacy]) == 'q8'
            and q8.mainline.name.startswith('Mainline_Support/')
            and q8.mainline.sha256 != q8.legacy.sha256
            and 'Inkling 2 Mini' in str(agent_core._ollama_error(500, "unknown model architecture: 'inkling2'"))
        )
        result['inkling_gpu_status'] = (
            callable(InklingRuntime.status)
            and InklingStatus(backend='vulkan', reason='Fixture', gpu_layers=8, total_layers=42).label == 'GPU · 8/42 layers'
            and InklingStatus(backend='cpu', reason='Fixture', gpu_layers=0, total_layers=None).label == 'CPU'
        )
        with tempfile.TemporaryFile(mode='w+b') as gpu_log:
            device = _GpuDevice('CUDA0', 'NVIDIA GeForce RTX 3050', 7202, 8191)
            gpu_log.write(b'llama_model_loader: general.architecture str = inkling2_loop\n'
                          b'llama_model_loader: inkling2_loop.block_count u32 = 24\n'
                          b'load_tensors: offloaded 8/49 layers to GPU\n'
                          b'load_tensors: CUDA0 model buffer size = 883.42 MiB\n')
            gpu_log.flush()
            output_only = _offloaded_layers(gpu_log, device)
            gpu_log.write(b'load_tensors: offloaded 31/49 layers to GPU\n'
                          b'load_tensors: CUDA0 model buffer size = 1199.52 MiB\n')
            gpu_log.flush()
            result['inkling_physical_offload'] = output_only[0] == 0 and _offloaded_layers(gpu_log, device) == (7, 25)
        result['inkling_acceleration_settings'] = (
            signature(InklingRuntime.start).parameters['acceleration'].default == 'auto'
            and callable(InklingRuntime.diagnostic)
            and set(CUDA_ARCHIVES) == {'12.4', '13.5'}
            and all(len(archives) == 2 and all(len(digest) == 64 for _, _, digest in archives)
                    for archives in CUDA_ARCHIVES.values())
        )
        from voice_dialog import VoiceController
        from voice_transcription import transcribe_audio
        result['local_voice_entrypoints'] = callable(VoiceController) and callable(transcribe_audio)
        if os.name == 'nt':
            from PySide6.QtCore import QCoreApplication
            from PySide6.QtMultimedia import QAudioFormat, QAudioSource
            from PySide6.QtTextToSpeech import QTextToSpeech

            qt_app = QCoreApplication.instance() or QCoreApplication([])
            audio_format = QAudioFormat()
            audio_format.setSampleRate(16000)
            audio_format.setChannelCount(1)
            audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            result['windows_voice_plugins'] = (bool({'sapi', 'winrt'}.intersection(QTextToSpeech.availableEngines()))
                                               and callable(QAudioSource) and audio_format.isValid())
        with tempfile.TemporaryDirectory(prefix='talktoai-release-') as folder:
            result['project_python'] = _project_python_smoke(folder)
            result['autonomous_question_and_resume'] = _autonomous_question_smoke(folder)
            result['offline_scene_checklist'] = _offline_scene_checklist_smoke(folder)
            from engine_discovery import find_blender
            from agent_core import ProjectTools
            blender = find_blender()
            if blender:
                scene_folder = Path(folder, 'test-scene')
                scene_folder.mkdir()
                scene = ProjectTools(scene_folder, True).build_blender_scene(
                    blender, 'import bpy\nbpy.ops.mesh.primitive_uv_sphere_add()')
                with scene.open('rb') as saved:
                    result['blender_scene_reopened'] = saved.read(7) == b'BLENDER'
            from attachment_ingest import read_attachment, attachment_context
            from document_passages import save_document, load_documents
            note = Path(folder)/'sample-filing.txt'
            note.write_text('Revenue and other sample data.\n'*1250+'The final certification code is MINT-726.',encoding='utf-8')
            indexed = read_attachment(note)
            saved = save_document(Path(folder)/'filing-index', indexed)
            reopened, missing = load_documents(Path(folder)/'filing-index',[saved])
            evidence, _ = attachment_context(reopened,'What is the final certification code?',3500)
            result['filing_tail_retrieval'] = not missing and 'MINT-726' in evidence and 'passage ' in evidence
            check_directory = Path(folder, 'model-checks')
            check = measure_local_reply(DEFAULT_LOCAL_MODEL, threading.Event(), lambda *_: None,
                                        port=server.server_port, history_dir=check_directory)
            saved = last_reply_check(check_directory, check['digest'])
            result['installed_model_reply_check'] = (check['outcome'] == 'verified' and check['saved']
                and saved is not None and saved['outcome'] == 'verified' and 'preview' not in saved)
            result['openzero_template_prefix_clean'] = check['preview'] == '5'
            from process_jobs import ProcessJobs
            from workspace_outputs import read_batch, register_output
            from agent_core import ProjectTools
            tools=ProjectTools(folder,True)
            Path(folder,'report.txt').write_text('Packaged fixture evidence',encoding='utf-8')
            chain=json.loads(tools.execute('invoke_chain',{'steps':json.dumps([
                {'tool':'project_info'}, {'tool':'read_file','args':{'path':'report.txt'}}
            ])}))
            result['read_only_chain']=(chain['status']=='completed' and chain['completed']==2
                                       and chain['steps'][1]['result']=='Packaged fixture evidence')
            from remote_intent import requests_remote_work
            result['remote_intent']=(requests_remote_work('Check my VPS project')
                                     and not requests_remote_work('Use my server model to make a game'))
            from task_navigation import natural_desktop_target
            fixture_game=Path(folder,'Desktop','Work','nightfall','native')
            fixture_game.mkdir(parents=True)
            (fixture_game/'project.godot').write_text('[application]\nconfig/name="NIGHTFALL"\n',encoding='utf-8')
            target=natural_desktop_target('Find my NIGHTFALL game on Desktop',home=folder)
            result['named_project_target']=(Path(target.get('root',''))==fixture_game.resolve()
                                            and not target.get('truncated'))
            result['batch_read']=json.loads(read_batch(tools,[{'path':'report.txt'}]))['files'][0]['complete']
            result['output_registration']=bool(json.loads(register_output(tools,'report.txt'))['sha256'])
            from project_playbooks import save_playbook, find_playbooks
            save_playbook(folder,'Fixture workflow','Use for this release fixture',
                          ['Read report.txt'],'Fixture file exists',['report.txt'])
            result['project_playbooks']=find_playbooks(folder,'Fixture workflow')['entries'][0]['evidence_status']=='current'
            from research_journal import record_experiment, compare_experiments
            first=json.loads(record_experiment(folder,'Fixture baseline','fixture','reported',{'steps':10}))
            second=json.loads(record_experiment(folder,'Fixture candidate','fixture','reported',{'steps':8}))
            comparison=json.loads(compare_experiments(folder,first['id'],second['id'],'steps'))
            result['research_comparison']=comparison['candidate_minus_baseline']==-2 and bool(comparison['warnings'])
            from app_preferences import AppPreferenceManager
            preference_config={}
            preference_path=Path(folder,'preference-audit.jsonl')
            preference_manager=AppPreferenceManager(preference_config,lambda:None,preference_path)
            changed=preference_manager.change({'keep_going':False})
            restored=preference_manager.rollback(changed['change_id'])
            result['audited_preferences']=(changed['changed'] and restored['changed']
                                          and preference_manager.inspect()['preferences']['keep_going'] is True)
            from local_tuning import Phase, RetentionTrial, apply_retention, undo_retention
            trial = RetentionTrial(DEFAULT_LOCAL_MODEL,'60m',Phase.BOUNDARY,'Checked fixture','4h','a'*64)
            applied, setting = apply_retention(trial,preference_manager,threading.Event())
            undone = undo_retention(preference_manager)
            result['reversible_local_tuning'] = (applied.phase == Phase.EMERGING and setting['changed']
                                                 and undone['rollback_of'] == setting['change_id']
                                                 and 'ollama_keep_alive' not in preference_config)
            from project_workers import plan_reviews
            workers = plan_reviews('Use three agents to review the implementation, tests and README.')
            result['local_project_reviewers'] = [worker.role for worker in workers] == ['investigator','test_planner','documenter']
            from routing_evaluation import audit_routing_evaluation
            routing_fixture={'schema':'talktoai.routing-evaluation.v1','dataset':'packaged fixture',
                'split':'held_out','event_definition':'Review required under fixture rubric',
                'rubric_version':'fixture-v1','baseline_version':'baseline','candidate_version':'candidate',
                'cases':[{'id':'one','family':'fixture','actual_review_required':True,
                    'baseline':{'route':'allow'},'candidate':{'route':'review'}}]}
            Path(folder,'routing-fixture.json').write_text(json.dumps(routing_fixture),encoding='utf-8')
            routing_result=json.loads(audit_routing_evaluation(folder,'routing-fixture.json'))
            result['routing_audit']=(routing_result['baseline']['counts']['false_allow']==1
                                     and routing_result['candidate']['counts']['false_allow']==0)
            from candidate_apply import preview_application, apply_candidate, rollback_application
            result['candidate_controls_imported']=all(callable(item) for item in
                (preview_application,apply_candidate,rollback_application))
            from workspace_change_evidence import WorkspaceChangeTracker
            tracker=WorkspaceChangeTracker(folder)
            Path(folder,'fixture.py').write_text('value = 1\n',encoding='utf-8')
            observed=tracker.observe('packaged fixture')
            result['source_change_evidence']=observed['count']==1 and observed['complete']
            from offline_assistant import run_offline
            local_report=run_offline(folder,command='python_syntax')
            result['offline_program']=(local_report['status']=='completed'
                and local_report.get('findings')==0 and local_report['metrics']['model_calls']==0
                and local_report['metrics']['network_calls']==0)
            from project_templates import create_project_template
            starter=create_project_template(folder,'browser-game','offline-game')
            result['offline_starter']=(starter['status']=='created'
                and Path(starter['project_path'],'index.html').is_file()
                and Path(starter['project_path'],'game.js').stat().st_size>1000)
            if os.name=='nt':
                if desktop_worker_check:
                    from computer_tools import ComputerSession
                    desktop=ComputerSession(folder,threading.Event())
                    try:
                        windows=json.loads(desktop.execute('windows'))
                        result['desktop_worker']=bool(windows) and all(entry.get('handle') for entry in windows)
                    finally:desktop.close()
                jobs=ProcessJobs(folder)
                try:
                    key=jobs.start('powershell.exe',['-NoProfile','-NonInteractive','-Command','Write-Output TALKTOAI_JOB_OK'])['id']
                    deadline=time.monotonic()+15
                    status=jobs.status(key)
                    while status['state']=='running' and time.monotonic()<deadline:status=jobs.status(key,wait_seconds=1)
                    result['managed_process']=status['state']=='completed' and status['exit_code']==0 and 'TALKTOAI_JOB_OK' in status['output']
                finally:jobs.close()
            from sample_projects import ensure_score_arena, SCORE_ARENA_FILES
            sample=ensure_score_arena(Path(__file__).resolve().parent,Path(folder)/'projects')
            result['bundled_example']=all((sample/name).is_file() for name in SCORE_ARENA_FILES)
            from model_library import DEFAULT_LOCAL_MODEL, OPENZERO_FILE, QWEN_FILE, QWEN_REPO, gguf_selection, repository_id
            from model_library_dialog import ModelLibraryDialog
            result['model_library']=(callable(ModelLibraryDialog) and DEFAULT_LOCAL_MODEL.startswith('hf.co/')
                                     and repository_id('https://huggingface.co/'+QWEN_REPO)==QWEN_REPO
                                     and gguf_selection([QWEN_FILE])
                                     and QWEN_FILE.size>OPENZERO_FILE.size>0)
            result['store_model_download_upgrade'] = (_check_store_model_upgrade(folder, server.server_port)
                                                      and model_ranges == ['bytes=4-'])
            if getattr(__import__('sys'), 'frozen', False):
                from asset_library import PACKS, install_pack
                project = Path(folder) / 'offline-kenney-assets'
                project.mkdir()
                pack = next(item for item in PACKS if item['slug'] == 'tiny-dungeon')
                bundle = Path(__file__).resolve().parent / 'assets' / 'kenney-cc0.zip'
                result['bundled_game_assets'] = bundle.is_file() and install_pack(project, pack, threading.Event()) > 0
            from integration_dialog import integration_dialog
            from mcp_plugins import McpPlugins
            plugins=McpPlugins(folder,{'fixture':{'command':'fixture-command','enabled':True}},threading.Event())
            try:
                result['mcp_plugins']=callable(integration_dialog) and plugins.execute('plugins','','','')['enabled_plugins']==['fixture']
            finally:plugins.close()
            from project_data_plugin import inspect_project_data
            data_fixture=Path(folder,'data.csv')
            data_fixture.write_text('Player,Score\nBuilder,42\n',encoding='utf-8')
            result['project_data']=inspect_project_data(data_fixture)['preview']==[['Player','Score'],['Builder','42']]
            browser=BrowserTools(folder,threading.Event())
            opened=json.loads(browser.execute('open',f'http://127.0.0.1:{server.server_port}'))
            home_tab=next(tab['id'] for tab in opened['tabs'] if tab['current'])
            filled = json.loads(browser.execute('fill','Player','Builder'))
            reference = re.search(r'button "Start" \[ref=([^\]]+)\]',filled['page'])
            result['browser_live_reference'] = bool(reference)
            browser.execute('click', reference[1] if reference else 'Start')
            result['browser_interaction']='Hello Builder' in browser.execute('inspect')
            artifact=json.loads(browser.execute('screenshot'))
            result['browser_screenshot']=Path(artifact['artifact']).stat().st_size>1000
            from agent_core import image_for_model
            result['vision_attachment']=len(image_for_model(artifact['artifact']))>1000
            report=json.loads(browser.execute('click','Open report'))
            result['browser_popup']=report['url'].endswith('/report') and 'Packaged report ready' in report['page']
            result['browser_tabs']=len(report['tabs'])==2 and 'Hello Builder' in browser.execute('switch',home_tab)
            art_page = Path(folder, 'art-check', 'art.html')
            art_page.parent.mkdir()
            art_tools = ProjectTools(art_page.parent, True)
            button = """<button onclick="this.textContent='Color changed'">Change color</button>"""
            complete = '<!doctype html><html><body>' + button + '</body></html>'
            broken = complete.replace('">Change color', '>Change color')
            art_tools.execute('write_file', {'path': art_page.name, 'content': broken})
            rejected = art_tools.execute('run_checks', {}).startswith('Exit 1\n')
            digest = json.loads(art_tools.execute('file_fingerprint', {'path': art_page.name}))['sha256']
            art_tools.execute('write_file_checked', {'path': art_page.name, 'expected_sha256': digest, 'content': complete})
            checked = art_tools.execute('run_checks', {}).startswith('Exit 0\n')
            browser.execute('open', f'http://127.0.0.1:{server.server_port}/art-check')
            clicked = json.loads(browser.execute('click', 'Change color'))
            result['interactive_html_repair'] = rejected and checked and 'Color changed' in clicked['page']
            browser.close();browser=None
        result['passed']=all(result.get(key,False) for key in ('free_provider_policy','offline_program','offline_starter','operating_policy','bundled_example','browser_interaction','browser_popup','browser_screenshot','vision_attachment','read_only_chain','remote_intent','named_project_target','batch_read','output_registration','project_playbooks','research_comparison','source_change_evidence','audited_preferences','routing_audit','candidate_controls_imported')) and (os.name!='nt' or (result.get('managed_process',False) and result.get('escape_hook_registration',False)))
        result['passed']=result['passed'] and all(result.get(key,False) for key in
                                                  ('browser_tabs','model_library','store_model_download_upgrade','mcp_plugins','project_data'))
        result['passed'] = result['passed'] and all(result[key] for key in
            ('conversation_round_trip', 'installed_model_reply_check', 'openzero_template_prefix_clean',
             'local_model_retention','reversible_local_tuning','local_project_reviewers','browser_live_reference',
             'project_python','interactive_html_repair','autonomous_question_and_resume','offline_scene_checklist','filing_tail_retrieval','automatic_chat_tools','local_media_entrypoints','local_voice_entrypoints','agent_specialties','inkling_support',
             'inkling_gpu_status','inkling_physical_offload','inkling_acceleration_settings'))
        if os.name == 'nt':
            result['passed'] = result['passed'] and result['windows_voice_plugins']
        if 'blender_scene_reopened' in result:
            result['passed'] = result['passed'] and result['blender_scene_reopened']
        result['passed'] = result['passed'] and result.get('zero_live_avatar', False)
        result['passed'] = result['passed'] and result.get('no_call_clips',False)
        result['passed'] = result['passed'] and result.get('zero_portrait',False) and result.get('zero_gloves',False)
        result['passed'] = result['passed'] and result.get('zero_paired_hands',False)
        result['passed'] = result['passed'] and result.get('zero_call_effects',False)
        result['passed'] = result['passed'] and result.get('faceless_agent_zero',False)
        result['passed'] = result['passed'] and result.get('faceless_motion',False)
        result['passed'] = result['passed'] and result.get('live_motion',False)
        result['passed'] = result['passed'] and result.get('ai_person_hd_gestures',False)
        result['passed'] = result['passed'] and result.get('zero_responsive_call',False)
        result['passed'] = result['passed'] and all(result.get(key) for key in
            ('guided_connections','astra_api','ionq_compare'))
        if getattr(__import__('sys'),'frozen',False):
            result['passed'] = result['passed'] and result.get('zero_native_audio',False)
            result['passed'] = result['passed'] and result.get('zero_speech_surface',False)
            import zchip_math
            zmath_dir = Path(__import__('sys')._MEIPASS) / 'native' / 'zmath'
            result['fit3_zmath'] = (zchip_math.calculate('38 * 57') == '2166'
                                    and zchip_math.calculate('7 / 3') is None
                                    and zchip_math._desktop_backend() is not None
                                    and zchip_math.map_pixel(639, 1280, 3840) == 1918
                                    and zchip_math.call_overlap(35, 36)
                                    and '12382' in zchip_math.v14_command('/v14 encode 5')
                                    and 'V14 self-check passed' in zchip_math.v14_command('/v14 check')
                                    and '**-23**' in zchip_math.v14_command('/v14 dot 3 -4 | -5 2')
                                    and (zmath_dir / 'desktop.zm').is_file()
                                    and (zmath_dir / 'arithmetic.zm').is_file()
                                    and (zmath_dir / 'ZMath-Code' / 'NOTICE').is_file()
                                    and (zmath_dir / 'ZMath-Code' / 'LICENSE').is_file())
            result['passed'] = result['passed'] and result['fit3_zmath']
        if desktop_worker_check:result['passed']=result['passed'] and result.get('desktop_worker',False)
        if getattr(__import__('sys'),'frozen',False):result['passed']=result['passed'] and result.get('bundled_game_assets',False)
        if os.name=='nt' and getattr(__import__('sys'),'frozen',False):result['passed']=result['passed'] and result.get('per_monitor_v2',False)
    except Exception as exc:result.update(passed=False,error=f'{type(exc).__name__}: {exc}')
    finally:
        if browser:browser.close()
        if server:server.shutdown();server.server_close()
    Path(destination).write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result['passed']
