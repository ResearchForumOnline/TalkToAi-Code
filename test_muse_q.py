"""Regression tests for the Glimmer one-click path. All test transfers are offline."""
import hashlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
import model_library_dialog as ui
import qwen4_runtime as native
from model_library import DEFAULT_LOCAL_LARGE_MODEL, MUSE_Q_MODELS, ModelFile, SPECTRAMIND_Q_MODEL
from providers import ProviderProfile, configure_request


class MuseQTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cancel = threading.Event()

    def test_all_sizes_have_a_unique_pinned_download(self):
        self.assertEqual(DEFAULT_LOCAL_LARGE_MODEL, SPECTRAMIND_Q_MODEL)
        self.assertEqual(set(MUSE_Q_MODELS), {'muse-q-q4', 'muse-q-q3', 'muse-q-q5'})
        sizes = {}
        for key in MUSE_Q_MODELS:
            label, repo, revision, (file,) = native.edition(key)
            self.assertIn('Muse Q', label)
            self.assertEqual(repo, 'shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF')
            self.assertRegex(revision, '^[0-9a-f]{40}$')
            self.assertRegex(file.sha256, '^[0-9a-f]{64}$')
            self.assertTrue(file.name.endswith(key[-2:].upper() + '_K_M.gguf'))
            sizes[key] = file.size
            self.assertEqual(native.QWEN4_EXPORTS[f'{repo}/{revision}/{file.name}'], key)
            with patch.object(native, 'download_files', return_value=(None, [self.root / file.name])) as fetch:
                native.download_qwen4(self.root, self.cancel, Mock(), key)
                self.assertEqual(fetch.call_args.args[:3], (repo, revision, (file,)))
        self.assertLess(sizes['muse-q-q3'], sizes['muse-q-q4'])
        self.assertLess(sizes['muse-q-q4'], sizes['muse-q-q5'])

    def test_one_click_and_existing_file_target_only_the_requested_size(self):
        for key in MUSE_Q_MODELS:
            with self.subTest(key=key):
                selected = Mock()
                dialog = ui.ModelLibraryDialog(None, self.root, selected, Mock(), Mock(), Mock(), Mock())
                try:
                    path = self.root/'download.gguf'
                    selected.assert_not_called()
                    with patch.object(ui, 'prepare_qwen4', return_value=path) as prepare, patch('model_library_dialog.threading.Thread') as worker:
                        button = dialog.edition_buttons[key]
                        self.assertIn('Install Muse Q', button.text())
                        button.click()
                        worker.call_args.kwargs['target']()
                        self.assertEqual(prepare.call_args.args[3], key)
                        selected.assert_called_once_with(key, 'local_large')
                        self.assertIn('Use installed Muse Q', button.text())
                    with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(path), '')), patch.object(dialog, '_setup_qwen4') as setup:
                        dialog.muse_file_buttons[key].click()
                        setup.assert_called_once_with(model=key, source=path)
                finally:
                    dialog.close()
                    dialog.deleteLater()
                    self.app.processEvents()

    def test_hub_selection_matches_each_size_despite_a_shared_repository(self):
        dialog = ui.ModelLibraryDialog(None, self.root, Mock(), Mock(), Mock(), Mock(), Mock())
        try:
            unavailable = []
            for key in MUSE_Q_MODELS:
                _, repo, pin, files = native.edition(key)
                unavailable.extend(files)
                for commit in (pin, 'a'*40):
                    with patch.object(dialog, '_setup_qwen4') as setup:
                        dialog._save_files(repo, commit, files, '', True)
                        setup.assert_called_once_with(model=key, folder=self.root)
            with patch.object(dialog, '_setup_qwen4') as setup:
                dialog._save_files(repo, pin, unavailable, '', True)
                setup.assert_not_called()
        finally:
            dialog.close()
            dialog.deleteLater()
            self.app.processEvents()

    def test_hub_file_picker_allows_every_verified_size_and_rejects_mixed_files(self):
        dialog = ui.ModelLibraryDialog(None, self.root, Mock(), Mock(), Mock(), Mock(), Mock())
        try:
            files = [native.edition(key)[3][0] for key in MUSE_Q_MODELS]
            for key in MUSE_Q_MODELS:
                label, repo, pin, (file,) = native.edition(key)
                for commit in (pin, 'b' * 40):
                    dialog._finished(('files', repo, commit, files, file.name))
                    self.assertEqual(dialog._selection(), [file])
                    self.assertTrue(dialog.install.isEnabled(), key)
                    self.assertIn(label, dialog.install.text())
            dialog.files.selectAll()
            self.assertFalse(dialog.install.isEnabled())
            self.assertTrue(dialog.download.isEnabled())
            changed = ModelFile(file.name, file.size, 'f' * 64)
            dialog._finished(('files', repo, 'c' * 40, [changed], file.name))
            self.assertFalse(dialog.install.isEnabled())
        finally:
            dialog.close()
            dialog.deleteLater()
            self.app.processEvents()

    def test_installer_downloads_one_file_and_reuses_its_verified_receipt(self):
        for key in MUSE_Q_MODELS:
            label, repo, pin, (file,) = native.edition(key)
            data = b'GGUF' + key.encode()
            fixture = ModelFile(file.name, len(data), hashlib.sha256(data).hexdigest())
            with patch.dict(native.EDITIONS, {key:(label, repo, pin, (fixture,))}), \
                    patch.object(native, 'ensure_engine'), patch.object(native, '_check_version'), \
                    patch('model_library.urlopen') as fetch:
                response = io.BytesIO(data)
                response.status = 200
                fetch.return_value = response
                path = native.prepare_qwen4(self.root, self.cancel, Mock(), key)
                self.assertEqual(path.read_bytes(), data)
                self.assertTrue(path.samefile(native.installed_weights(self.root, key)))
                self.assertEqual(fetch.call_args.args[0].full_url,
                                 f'https://huggingface.co/{repo}/resolve/{pin}/{file.name}?download=true')
                self.assertTrue(path.samefile(native.prepare_qwen4(self.root, self.cancel, Mock(), key)))
                fetch.assert_called_once()

    def test_import_verifies_digest_and_does_not_select_a_sibling(self):
        key = 'muse-q-q4'
        label, repo, pin, (published,) = native.edition(key)
        data = b'GGUF-small-local-test'
        fixture = ModelFile(published.name, len(data), hashlib.sha256(data).hexdigest())
        path = self.root/'renamed.gguf'
        with patch.dict(native.EDITIONS, {key:(label, repo, pin, (fixture,))}):
            path.write_bytes(data[::-1])
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                native.import_edition(path, self.root, key, self.cancel, Mock())
            self.assertIsNone(native.installed_weights(self.root, key))
            path.write_bytes(data)
            result = native.import_edition(path, self.root, key, self.cancel, Mock())
            self.assertTrue(result.samefile(native.installed_weights(self.root, key)))
            self.assertIsNone(native.installed_weights(self.root, 'muse-q-q3'))
            with patch.object(native, 'ensure_engine'), patch.object(native, '_check_version'), patch.object(native, 'download_qwen4') as fetch:
                self.assertTrue(result.samefile(native.prepare_qwen4(self.root, self.cancel, Mock(), key)))
                fetch.assert_not_called()

    def test_native_template_effort_and_cpu_gpu_commands(self):
        def request(key, options):
            profile = ProviderProfile('Local', 'http://127.0.0.1:12345/v1', key, engine='llama.cpp',
                                      api_mode='chat_completions', cost_tier='self_hosted')
            return configure_request(profile, {'model':key,'messages':[]}, options)['chat_template_kwargs']
        for key in MUSE_Q_MODELS:
            for effort, expected in [('off','low'), ('minimal','low'), ('medium','medium'), ('high','high'), ('max','xhigh')]:
                self.assertEqual(request(key, {'reasoning_effort':effort}), {'reasoning_effort':expected})
            self.assertEqual(request(key, {}), {'reasoning_effort':'low'})
            self.assertEqual(request(key, {'reasoning_effort':'high','reasoning_ceiling':'off'}), {'reasoning_effort':'low'})
            for cpu in (True,False):
                cmd = native._command('llama-server', 'file.gguf', 12345, cpu, key)
                self.assertIn('--offline', cmd)
                self.assertIn('--jinja', cmd)
                self.assertEqual(cmd[cmd.index('--alias')+1], key)
                self.assertEqual(cmd[cmd.index('--reasoning-effort')+1], 'low')
                self.assertIn('--device' if cpu else '--fit', cmd)
        self.assertEqual(request(SPECTRAMIND_Q_MODEL, {'reasoning_effort':'off'}), {'reasoning_effort':'off','enable_thinking':False})
        self.assertEqual(request(SPECTRAMIND_Q_MODEL, {'reasoning_effort':'medium'}), {'reasoning_effort':'low'})
