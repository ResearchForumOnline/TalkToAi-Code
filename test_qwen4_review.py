"""Exercise split downloads and native model lifetimes with tiny local fixtures."""
import atexit
from contextlib import contextmanager
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox

import model_library_dialog as model_ui
from model_library import DownloadCancelled, ModelFile, QWEN_LOCAL_MODEL
from model_storage import library_root, storage_lock
import qwen4_runtime as native
import studio


class Qwen4ReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cancel = threading.Event()

    def runtime(self):
        runner = native.Qwen4Runtime()
        self.addCleanup(atexit.unregister, runner.stop)
        self.addCleanup(runner.stop)
        return runner

    def test_single_file_import_checks_bytes_and_supports_renames_and_cancellation(self):
        model=native.QWEN4_RESEARCH_MODEL
        label,repo,revision,(published,)=native.edition(model)
        self.assertIn('v2',label)
        self.assertIn('v2',published.name)
        source=self.root/'renamed.gguf'
        data=b'GGUF Research v2'
        item=ModelFile(published.name,len(data),hashlib.sha256(data).hexdigest())
        self.enterContext(patch.dict(native.EDITIONS,{model:(label,repo,revision,(item,))}))
        notify=Mock()
        folder=self.root/'library'
        source.write_bytes(b'GGUF Research v1')
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            native.import_edition(source,folder,model,self.cancel,notify)
        self.assertIsNone(native.installed_weights(folder,model))
        source.write_bytes(data)
        self.cancel.set()
        with self.assertRaises(DownloadCancelled):
            native.import_edition(source,folder,model,self.cancel,notify)
        self.cancel.clear()
        self.assertIsNone(native.installed_weights(folder,model))
        with patch.object(native.os,'link',side_effect=OSError):
            path=native.import_edition(source,folder,model,self.cancel,notify)
        self.assertEqual(notify.call_args.args[1:],(len(data),len(data)))
        self.assertEqual(path,native.installed_weights(folder,model))
        self.assertEqual(path.read_bytes(),data)
        self.assertFalse(path.samefile(source))

    def test_interrupted_second_shard_resumes_with_verified_receipt_only_after_both(self):
        contents = (b'GGUFgolden-temple', b'GGUFjungle-and-courtyard')
        files = tuple(ModelFile(f'IQ3_S/model-0000{i}-of-00002.gguf', len(data), hashlib.sha256(data).hexdigest())
                      for i, data in enumerate(contents, 1))
        self.enterContext(patch.object(native, 'QWEN4_FILES', files))
        self.enterContext(patch.object(native, 'ensure_engine', return_value=self.root / 'llama-server'))
        self.enterContext(patch.object(native.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, b'build 12969', b'')))
        requests = []
        interrupted = False
        locked = False
        @contextmanager
        def transaction(root):
            nonlocal locked
            with storage_lock(root):
                locked = True
                try:
                    yield
                finally:
                    locked = False
        save_receipt = native._save_receipt
        def record_receipt(root, cancel, model):
            self.assertTrue(locked, 'Publish the receipt inside the transaction that verified both shards')
            save_receipt(root, cancel, model)
        self.enterContext(patch('model_library.storage_lock', transaction))
        receipt = self.enterContext(patch.object(native, '_save_receipt', side_effect=record_receipt))

        def response(req, **kwargs):
            nonlocal interrupted
            index = next(i for i, file in enumerate(files) if file.name in req.full_url)
            requested = req.get_header('Range')
            requests.append((index, requested))
            data = contents[index]
            if requested:
                start = int(requested.removeprefix('bytes=').removesuffix('-'))
                part = io.BytesIO(data[start:])
                part.status = 206
                part.headers = {'Content-Range': f'bytes {start}-{len(data)-1}/{len(data)}'}
            else:
                if index == 1 and not interrupted:
                    interrupted = True
                    data = data[:7]
                part = io.BytesIO(data)
                part.status = 200
                part.headers = {}
            return part

        def observe(label, downloaded, size):
            if label == 'Downloading ' + files[1].name and downloaded == 7:
                self.cancel.set()

        self.enterContext(patch('model_library.urlopen', side_effect=response))
        folder = self.root / 'library'
        with self.assertRaises(DownloadCancelled):
            native.prepare_qwen4(folder, self.cancel, observe)
        self.assertIsNone(native.installed_weights(folder))
        self.assertFalse((folder / '.qwen4-verified.json').exists())
        receipt.assert_not_called()
        self.cancel.clear()
        first = native.prepare_qwen4(folder, self.cancel, Mock())
        self.assertEqual(requests, [(0, None), (1, None), (1, 'bytes=7-')])
        self.assertEqual(native.installed_weights(folder), first)
        self.assertEqual(native.prepare_qwen4(folder, self.cancel, Mock()), first)
        receipt.assert_called_once()
        self.assertEqual(len(requests), 3)
        second = first.parent / Path(files[1].name).name
        original = second.stat()
        second.write_bytes(b'X' * len(contents[1]))
        os.utime(second, ns=(original.st_atime_ns, original.st_mtime_ns + 2_000_000_000))
        self.assertIsNone(native.installed_weights(folder))

    def test_setup_probes_cpu_before_downloading_weights_if_gpu_program_cannot_start(self):
        def binary(folder, cancel, notify, *, cpu=False):
            return self.root / ('cpu' if cpu else 'vulkan') / 'llama-server'
        cpu, gpu = binary(None,None,None,cpu=True), binary(None,None,None)
        self.enterContext(patch.object(native,'ensure_engine',side_effect=binary))
        self.enterContext(patch.object(native,'_platform_engine',side_effect=lambda cpu=False: 'cpu' if cpu else 'gpu'))
        self.enterContext(patch.object(native,'installed_weights',return_value=None))
        download = self.enterContext(patch.object(native,'download_qwen4',return_value=self.root/'model.gguf'))
        failure = subprocess.CompletedProcess([],1,b'',b'Graphics loader unavailable')
        success = subprocess.CompletedProcess([],0,b'build 12969',b'')
        with patch.object(native.subprocess,'run',side_effect=[failure,success]) as probe:
            self.assertEqual(native.prepare_qwen4(self.root,self.cancel,Mock()),self.root/'model.gguf')
            self.assertEqual([invocation.args[0] for invocation in probe.call_args_list],
                             [[str(gpu),'--version'],[str(cpu),'--version']])
        download.assert_called_once()
        download.reset_mock()
        with patch.object(native.subprocess,'run',side_effect=[failure,failure]):
            with self.assertRaisesRegex(RuntimeError,'Graphics loader unavailable'):
                native.prepare_qwen4(self.root,self.cancel,Mock())
        download.assert_not_called()

    def test_remove_library_stops_only_its_resident_process_and_forgets_key(self):
        runner = self.runtime()
        engine = self.root / 'runtime' / 'bin' / 'llama-server'
        engine.parent.mkdir(parents=True)
        inventory = native._first_shard(library_root(self.root))
        process = Mock()
        process.poll.return_value = None
        self.enterContext(patch.object(native, 'installed_weights', return_value=inventory))
        self.enterContext(patch.object(native, 'ensure_engine', return_value=engine))
        self.enterContext(patch.object(native, '_healthy', return_value=True))
        self.enterContext(patch.object(native, '_choose_port', return_value=42001))
        self.enterContext(patch.object(native.subprocess, 'Popen', return_value=process))
        store = self.enterContext(patch.object(native, 'store_api_key'))
        forget = self.enterContext(patch.object(native, 'forget_session_api_key'))
        profile, route = runner.profile(self.root, self.cancel, Mock())
        log = runner._session['log']
        self.assertEqual(route['model'], native.QWEN4_MODEL)
        self.assertEqual(store.call_args.args[0], profile)
        runner.stop_for_library(self.root / 'unrelated')
        process.terminate.assert_not_called()
        runner.stop_for_library(self.root)
        process.terminate.assert_called_once_with()
        self.assertTrue(log.closed)
        forget.assert_called_once_with(profile)
        self.assertIsNone(runner._session)

    def test_removal_while_preparing_runner_cancels_spawn(self):
        runner = self.runtime()
        waiting, release = threading.Event(), threading.Event()
        errors = []
        def prepare(*args, **kwargs):
            waiting.set()
            if not release.wait(5):
                raise AssertionError('Test did not release startup')
            return self.root / 'engine' / 'llama-server'
        def start():
            try:
                runner.profile(self.root, self.cancel, Mock())
            except Exception as error:
                errors.append(error)
        first = native._first_shard(library_root(self.root))
        with patch.object(native,'installed_weights',return_value=first), patch.object(native,'ensure_engine',side_effect=prepare), \
                patch.object(native.subprocess,'Popen') as spawn:
            thread = threading.Thread(target=start)
            thread.start()
            try:
                self.assertTrue(waiting.wait(5))
                runner.stop_for_library(self.root)
            finally:
                release.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            spawn.assert_not_called()
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], DownloadCancelled)

    def test_health_requires_expected_response_shapes_and_model_alias(self):
        for values in (([],), ({'status':'ok'}, []), ({'status':'ok'}, {'data':None}),
                       ({'status':'ok'}, {'data':[{'id':'other'}]})):
            with self.subTest(values=values), patch.object(native,'_request_local_json',side_effect=values):
                self.assertFalse(native._healthy(42001, 'test-key'))
        with patch.object(native,'_request_local_json',side_effect=({'status':'ok'}, {'data':[{'id':native.QWEN4_MODEL}]})):
            self.assertTrue(native._healthy(42001, 'test-key'))

    @unittest.skipUnless(os.name == 'nt', 'Checks Win32 long file paths')
    def test_windows_long_shard_path_keeps_native_prefix(self):
        folder = self.root.joinpath(*(['long-model-storage-location'] * 9))
        weights = native._first_shard(library_root(folder))
        self.assertTrue(str(weights).startswith('\\\\?\\'))

    def test_replacing_model_on_same_route_releases_qwen_without_a_qt_index_change(self):
        app = QApplication.instance() or QApplication([])
        picker = QComboBox()
        picker.addItems(studio.MODEL_ROUTES)
        picker.setCurrentIndex(studio.MODEL_ROUTES.index('local_large'))
        changed = Mock()
        picker.currentIndexChanged.connect(changed)
        ui = SimpleNamespace(config={'local_large_model':native.QWEN4_MODEL}, config_write_lock=threading.RLock(),
                             write_config=Mock(), refresh_route_labels=Mock(), route=picker, qwen4_runtime=Mock(),
                             _record_local_model=Mock(), status=Mock(), health=Mock())
        ui._qwen4_selected = lambda route: studio.Studio._qwen4_selected(ui, route)
        studio.Studio._select_downloaded_model(ui,QWEN_LOCAL_MODEL,'local_large')
        self.assertEqual(ui.config['local_large_model'],QWEN_LOCAL_MODEL)
        changed.assert_not_called()
        ui.qwen4_runtime.stop.assert_called_once_with()
        picker.deleteLater()
        app.processEvents()

    def test_person_release_on_hangup_and_hide_respects_chat_and_code_runtime(self):
        from ai_person import PersonPage
        app = QApplication.instance() or QApplication([])
        ui = SimpleNamespace(busy=False, config={'local_large_model':native.QWEN4_MODEL}, route=QComboBox(),
                             qwen4_runtime=Mock())
        ui._qwen4_selected = lambda route: studio.Studio._qwen4_selected(ui,route)
        ui.route.addItems(studio.MODEL_ROUTES)
        ui.route.setCurrentIndex(studio.MODEL_ROUTES.index('local'))
        provider = Mock(return_value=('native-profile',{}))
        page = PersonPage(self.root, motion=False, native_profile=provider,
                          native_release=lambda:studio.Studio._release_person_qwen4(ui))
        try:
            page.show()
            app.processEvents()
            page.leave()
            ui.qwen4_runtime.stop.assert_not_called()  # No native call engine was acquired.
            cancel, notify = threading.Event(), Mock()
            self.assertEqual(page._acquire_native(cancel, notify, native.QWEN4_RESEARCH_MODEL), ('native-profile',{}))
            provider.assert_called_once_with(cancel, notify, native.QWEN4_RESEARCH_MODEL)
            page.leave()
            ui.qwen4_runtime.stop.assert_called_once_with()
            ui.qwen4_runtime.stop.reset_mock()
            page._acquire_native(cancel, notify)  # A typed native conversation also owns a session.
            page.hide()
            ui.qwen4_runtime.stop.assert_called_once_with()
            ui.qwen4_runtime.stop.reset_mock()
            ui.busy = True
            page._acquire_native(cancel, notify)
            page.leave()
            ui.qwen4_runtime.stop.assert_not_called()
            ui.busy = False
            ui.route.setCurrentIndex(studio.MODEL_ROUTES.index('local_large'))
            page._acquire_native(cancel, notify)
            page.leave()
            ui.qwen4_runtime.stop.assert_called_once_with()
            ui.qwen4_runtime.stop.reset_mock()
            cancel.set()
            with self.assertRaises(InterruptedError):
                page._acquire_native(cancel, notify)
            page.leave()
            ui.qwen4_runtime.stop.assert_not_called()
        finally:
            page.close()
            page.deleteLater()
            ui.route.deleteLater()
            app.processEvents()

    def test_removing_either_shard_releases_before_unlink_and_updates_install_action(self):
        app = QApplication.instance() or QApplication([])
        for item in native.QWEN4_FILES:
            path = self.root / native.QWEN4_REPO / native.QWEN4_REVISION / item.name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'GGUFsmall')
        runner = Mock()
        dialog = model_ui.ModelLibraryDialog(None,self.root,Mock(),Mock(),Mock(),Mock(),Mock(),qwen4=runner)
        try:
            with patch.object(model_ui.threading,'Thread') as worker:
                dialog.tabs.setCurrentIndex(3)
                worker.call_args.kwargs['target']()
                self.assertEqual(dialog.exports.count(),2)
                for remaining in (2,1):
                    dialog.exports.setCurrentRow(0)
                    selected = dialog.exports.currentItem().data(model_ui.Qt.UserRole)
                    path = self.root / selected.relative
                    runner.stop_for_library.side_effect = lambda folder, model: self.assertTrue(path.is_file())
                    with patch.object(QMessageBox,'exec',return_value=QMessageBox.Cancel):
                        dialog.remove_saved.click()
                    runner.stop_for_library.assert_not_called()
                    with patch.object(QMessageBox,'exec',return_value=QMessageBox.Yes):
                        dialog.remove_saved.click()
                        worker.call_args.kwargs['target']()
                    runner.stop_for_library.assert_called_once_with(self.root, native.QWEN4_MODEL)
                    runner.reset_mock()
                    self.assertFalse(path.exists())
                    self.assertEqual(dialog.exports.count(), remaining-1)
                    self.assertEqual(dialog.qwen4_button.text(),'Install '+native.QWEN4_LABEL)
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()
