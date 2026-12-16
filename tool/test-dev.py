"""Offline checks for native provider selection and integrity."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import providers


class ProviderTests(unittest.TestCase):
    def test_pin_integrity_and_selection(self):
        providers.verify_pins()
        changed = dict(providers.LINT, revision='0' * 40)
        self.assertNotEqual(providers.NATIVE, providers.location(
            'native', providers.LOCK['odin'], changed))
        with patch.object(providers, 'BOOTSTRAP', Path('tool/dev')), self.assertRaisesRegex(ValueError, 'odin-path'):
            providers.verify_pins()
        with self.assertRaises(ValueError):
            providers.archive(dict(changed, revision='main'))
        with self.assertRaises(ValueError):
            providers.checksum({'hash': 'sha256-AA=='})

    def test_corrupt_download_cannot_reach_extraction_or_replace_an_install(self):
        def download(command, *args):
            self.assertEqual(command, 'curl')
            args[args.index('-o') + 1].write_bytes(b'truncated')

        with tempfile.TemporaryDirectory(dir='.work') as directory:
            root = Path(directory)
            saved = root / 'saved'
            saved.write_bytes(b'original')
            pin = dict(providers.archive(providers.LINT), hash=hashlib.sha256(b'complete').hexdigest())
            with patch.object(providers, 'VENDOR', root), patch.object(providers, 'run', download), \
                    patch.dict(os.environ, ODIN_UI_OFFLINE='0'), self.assertRaisesRegex(ValueError, 'Checksum'):
                providers.fetch(pin, saved, unpack=False)
            self.assertEqual(saved.read_bytes(), b'original')

    def test_offline_reuse_rechecks_bytes_and_never_fetches(self):
        with tempfile.TemporaryDirectory(dir='.work') as directory, \
                patch.object(providers, 'VENDOR', Path(directory)), \
                patch.dict(os.environ, ODIN_UI_OFFLINE='1'), patch.object(providers, 'run') as run:
            data = b'verified input'
            pin = dict(providers.archive(providers.LINT), hash=hashlib.sha256(data).hexdigest())
            path = Path(directory) / 'archive' / pin['hash']
            path.parent.mkdir()
            path.write_bytes(data)
            self.assertEqual(providers.download(pin), path)
            path.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'offline input'):
                providers.download(pin)
            run.assert_not_called()

    def test_inherited_tool_overrides_are_cleared(self):
        keys = ('ODIN_ROOT', 'EMCC', 'EM_CONFIG', 'NODE_PATH', 'ODIN_FUZZ_SCANNER', 'CHROMIUM_BIN')
        with patch.dict(os.environ, dict.fromkeys(keys, 'ambient')):
            providers.base_environment()
            self.assertFalse(set(keys).intersection(os.environ))

    def test_darwin_only_explicit_online_setup_can_fetch_odin(self):
        with patch.object(providers, 'SYSTEM', 'aarch64-darwin'), patch.dict(os.environ), \
                patch.object(providers.subprocess, 'check_output') as call:
            for setup, offline in [(False, '0'), (True, '1'), (True, '0')]:
                os.environ['ODIN_UI_OFFLINE'] = offline
                call.side_effect = [str(providers.BOOTSTRAP), 'odin version dev-2026-12:709b1cf']
                providers.compiler(setup=setup)
                args = call.call_args_list[-2].args[0]
                self.assertEqual('--offline' in args, not setup or offline == '1')
                self.assertEqual(os.environ['ODIN_ROOT'], str(providers.BOOTSTRAP.parent))


if __name__ == '__main__':
    unittest.main()
