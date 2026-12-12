#!/usr/bin/env python3
"""Offline vendored-launcher drift and consumer-owned capture contracts.

Common launcher behavior is tested by nix-project-dev at the locked revision.
These checks need only this checkout or source archive, not its owner repository.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FILES = ('tool/dev', 'tool/environment-exec.py')


def check_launcher(root):
    lock_path = root / 'nix-project-dev.lock.json'
    if lock_path.is_symlink() or not lock_path.is_file():
        raise ValueError('launcher lock must be a regular file')
    lock = json.loads(lock_path.read_text())
    if (not isinstance(lock, dict) or set(lock) != {'source', 'version', 'revision', 'sha256'}
            or lock['source'] != 'nix-project-dev'
            or not isinstance(lock['version'], str) or not lock['version']
            or not isinstance(lock['revision'], str)
            or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', lock['revision'])
            or not isinstance(lock['sha256'], dict) or set(lock['sha256']) != set(FILES)):
        raise ValueError('invalid launcher lock')
    if (root / 'tool').is_symlink():
        raise ValueError('tool must be a real directory')
    for name in FILES:
        path = root / name
        expected = lock['sha256'][name]
        if (not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected)
                or path.is_symlink() or not path.is_file()
                or stat.S_IMODE(path.stat().st_mode) != 0o755
                or hashlib.sha256(path.read_bytes()).hexdigest() != expected):
            raise ValueError('vendored launcher bytes/mode drift: ' + name)


class ConsumerLauncherTests(unittest.TestCase):
    def test_vendored_bytes_and_modes_match_tracked_lock(self):
        check_launcher(ROOT)

    def test_byte_and_mode_drift_are_rejected_offline(self):
        with tempfile.TemporaryDirectory(prefix='launcher-contract-') as temporary:
            root = Path(temporary)
            (root / 'tool').mkdir()
            shutil.copy2(ROOT / 'nix-project-dev.lock.json', root)
            for name in FILES:
                shutil.copy2(ROOT / name, root / name)
            check_launcher(root)
            for name in FILES:
                path = root / name
                data = path.read_bytes()
                with self.subTest(name=name, drift='bytes'):
                    path.write_bytes(data + b'\n# synthetic drift\n')
                    with self.assertRaisesRegex(ValueError, 'drift'):
                        check_launcher(root)
                    path.write_bytes(data)
                with self.subTest(name=name, drift='mode'):
                    path.chmod(0o644)
                    with self.assertRaisesRegex(ValueError, 'drift'):
                        check_launcher(root)
                    path.chmod(0o755)
            check_launcher(root)

    def test_new_capture_registers_indirect_root_without_replacing_existing_root(self):
        with tempfile.TemporaryDirectory(prefix='capture-root-contract-') as temporary:
            directory = Path(temporary).resolve()
            environment = directory / 'immutable environment'
            (environment / 'share').mkdir(parents=True)
            (environment / 'share/project-environment.json').write_text('{}\n')
            tools = directory / 'tools'
            tools.mkdir()
            arguments = directory / 'arguments'
            store = tools / 'nix-store'
            store.write_text('''#!/bin/sh
set -eu
printf '%s\\n' "$@" > "$TEST_ROOT_ARGUMENTS"
ln -s "$5" "$2"
''')
            store.chmod(0o755)
            capture = directory / 'new capture'
            capture.mkdir()
            link = capture / 'nix-environment'
            command = [str(ROOT / 'tool/retain-nix-environment'), str(link)]
            exported = os.environ | {
                'HOME': str(directory),
                'PATH': str(tools) + os.pathsep + os.defpath,
                'PROJECT_NIX_ENVIRONMENT': str(environment),
                'TEST_ROOT_ARGUMENTS': str(arguments),
            }
            result = subprocess.run(command, env=exported, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(link.resolve(), environment)
            self.assertEqual(arguments.read_text().splitlines(),
                             ['--add-root', str(link), '--indirect', '--realise', str(environment)])
            result = subprocess.run(command, env=exported, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(link.resolve(), environment)


if __name__ == '__main__':
    unittest.main()
