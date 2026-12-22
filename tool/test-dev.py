"""Offline checks for native provider selection and integrity."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import providers


class ProviderTests(unittest.TestCase):
    def test_offline_audit_needs_no_tools_and_checks_the_index_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in ('tool/check-deps', 'tool/providers.py', 'tool/pins.py', 'tool/odin-path',
                         'tool/native.lock.json', 'odin-lint.lock.json', 'odin-fuzz.lock.json',
                         'example/showcase/asset/AtkinsonHyperlegibleNext-SemiBold.ttf',
                         'example/showcase/asset/VENDORING.md'):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(providers.ROOT / name, root / name)
            env = {'PATH': os.environ['PATH'], 'HOME': tmp, 'GIT_CONFIG_NOSYSTEM': '1'}

            def audit(*args, success=True):
                # No Git, curl, compiler or setup on PATH for an ordinary offline check.
                path = env['PATH'] if '--staged' in args else ''
                result = subprocess.run([sys.executable, '-IB', root / 'tool/check-deps', *args, '--offline'],
                                        cwd=root, env=dict(env, PATH=path), text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                return result.stdout

            notice = root / 'example/showcase/asset/VENDORING.md'
            original = notice.read_text()
            rev = providers.LOCK['showcase_font']['revision']
            notice.write_text('https://raw.githubusercontent.com/googlefonts/atkinson-hyperlegible-next/'
                              f'{rev}/fonts/ttf/AtkinsonHyperlegibleNext-SemiBold.ttf')
            audit()
            notice.write_text('no source')
            audit(success=False)
            notice.write_text(original)
            self.assertFalse((root / '.local').exists())
            for command in (['init', '-q', '--template='], ['add', '.']):
                subprocess.run(['git', *command], cwd=root, env=env, check=True)
            config = root / '.local/deps.json'
            config.parent.mkdir()
            config.write_text('invalid')
            with patch.dict(env, PROJECT_ROOT=str(root), ODIN_UI_LOCAL='invalid'):
                audit('--staged')
                audit('--local', 'odin-lint=fixture', '--staged', success=False)
            config.write_text('{}')
            lock = root / 'odin-lint.lock.json'
            good = lock.read_bytes()
            lock.write_text('invalid')
            audit(success=False)
            audit('--staged')
            subprocess.run(['git', 'add', lock.name], cwd=root, env=env, check=True)
            lock.write_bytes(good)
            audit('--staged', success=False)

            providers.materialize(root / 'fixture', {'VERSION': b'1.2.3', 'LICENSE': b'license',
                'src/main.odin': b'src', 'src/effects/cli.odin': b'cli'})
            config.write_text('{"odin-lint":"missing"}')
            audit(success=False)
            args = ['--local', 'odin-lint=fixture']
            first = audit(*args)
            self.assertTrue(first.startswith('odin-lint local checkout 1.2.3'))
            (root / 'fixture/src/main.odin').write_text('edited')
            self.assertNotEqual(first, audit(*args))
            self.assertFalse((root / '.local/vendor').exists())

    def test_homebrew_rebuilds_and_failed_lookups_are_distinct(self):
        updates = runpy.run_path('tool/check-deps')['updates']
        native = providers.LOCK
        odin = native['odin']
        revisions = native['homebrew_revisions']
        formulae = {name: {'versions': {'stable': odin[name]}, 'revision': revisions[name]}
                    for name in ('llvm', 'lld')}

        def curl(url):
            if url.endswith('playwright/latest'):
                return json.dumps({'version': native['playwright']['version']})
            name = Path(url).stem
            self.assertEqual(url, f'https://formulae.brew.sh/api/formula/{name}.json')
            return json.dumps(formulae[name])

        def report(expected):
            output, errors = io.StringIO(), io.StringIO()
            with patch.dict(updates.__globals__, curl=curl, tags=lambda repo: {},
                            release=lambda repo: ('1.0.0', 'a' * 40), node=lambda: ('1.0.0', None),
                            emscripten=lambda: ('1.0.0', 'b' * 40)), redirect_stdout(output), redirect_stderr(errors):
                self.assertEqual(updates(native, {}, 'fixture'), expected, errors.getvalue())
            return output.getvalue(), errors.getvalue()

        formulae['lld']['revision'] += 1
        output, _ = report(0)
        self.assertIn(f"llvm {odin['llvm']} (revision {revisions['llvm']}) matches Homebrew stable", output)
        self.assertIn('lld pinned', output)
        self.assertIn('held pending coordinated Odin rebuild', output)
        formulae['llvm']['revision'] = False
        del formulae['lld']['revision']
        _, errors = report(2)
        for name in formulae:
            self.assertIn(name + ' stable lookup failed', errors)

    def test_pin_integrity_and_selection(self):
        providers.verify_pins()
        changed = dict(providers.LINT, revision='0' * 40)
        self.assertNotEqual(providers.location('native', providers.LOCK['odin'], providers.LINT), providers.location(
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

    def test_local_archive_must_match_even_with_a_warm_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(providers, 'VENDOR', Path(tmp)), \
                patch.dict(os.environ, ODIN_UI_OFFLINE='1'), patch.object(providers, 'run') as run:
            source = Path(tmp) / 'source.tar.gz'
            source.write_bytes(b'published')
            pin = dict(providers.archive(providers.LINT), hash=hashlib.sha256(source.read_bytes()).hexdigest())
            cached = providers.download(pin, local=source)
            source.write_bytes(b'unpublished')
            self.assertEqual(providers.download(pin).read_bytes(), b'published')
            with self.assertRaisesRegex(ValueError, 'published pin'):
                providers.download(pin, local=source)
            run.assert_not_called()

    def test_local_precedence_reentry_and_verification(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(providers, 'ROOT', Path(tmp)), \
                patch.dict(os.environ, PROJECT_ROOT=tmp, clear=True):
            config = Path(tmp) / '.local/deps.json'
            config.parent.mkdir()
            config.write_text('{"odin-lint":"absent","odin-fuzz":"scanner"}')
            args = ['--local', 'odin-lint=first', '--local', 'odin-lint=new tree', 'check', '--local']
            paths = providers.local_paths(args)
            self.assertEqual(args, ['check', '--local'])
            self.assertEqual(paths, {'odin-lint': str(Path.cwd() / 'new tree'), 'odin-fuzz': str(Path(tmp) / 'scanner')})
            with self.assertRaises(FileNotFoundError):
                providers.select_inputs(paths)
            os.environ['ODIN_UI_LOCAL'] = json.dumps(paths)
            config.unlink()
            self.assertEqual(providers.local_paths([]), paths)
            with patch.object(providers.sys, 'argv', ['dev', '--verify']), self.assertRaisesRegex(ValueError, 'published'):
                providers.main()
            for args in (['--local'], ['--local', 'other=src'], ['--local', 'odin-lint=']):
                with self.assertRaises(ValueError):
                    providers.local_paths(args)

    def test_local_sources_are_content_keyed_and_scanner_is_rechecked(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(providers, 'ROOT', Path(tmp)), \
                patch.object(providers, 'VENDOR', Path(tmp) / 'vendor'), patch.dict(os.environ), \
                patch.object(providers, 'SYSTEM', 'aarch64-darwin'):
            root = Path(tmp).resolve()
            chain = {'odin': {'commit': providers.LOCK['odin']['revision']}}
            providers.materialize(root, {'VERSION': b'1.0.0', 'LICENSE': b'license', 'src/main.odin': b'src',
                'src/effects/cli.odin': b'cli', 'odin-fuzz': b'driver', 'tool/odin_fuzz.py': b'fuzz',
                'toolchain.lock.json': json.dumps(chain).encode(), 'src/.hidden/ignored.odin': b'private'})
            lint, files = providers.checkout('odin-lint', root)
            self.assertEqual(set(files), {'VERSION', 'LICENSE', 'src/main.odin', 'src/effects/cli.odin'})
            inputs = {'odin-fuzz': providers.checkout('odin-fuzz', root)}
            providers.fuzz_profile(inputs)
            cache = os.environ['ODIN_FUZZ_SCANNER_CACHE']
            installed = Path(os.environ['ODIN_FUZZ_BIN']).parent
            source = root / 'src/new.odin'
            source.write_bytes(b'new')
            self.assertNotEqual(providers.checkout('odin-lint', root)[0], lint)
            self.assertFalse((installed / 'src/new.odin').exists())
            providers.fuzz_profile({'odin-fuzz': providers.checkout('odin-fuzz', root)})
            self.assertNotEqual(os.environ['ODIN_FUZZ_SCANNER_CACHE'], cache)
            (installed / 'src/main.odin').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                providers.fuzz_profile(inputs)
            source.unlink()
            source.symlink_to(root / 'LICENSE')
            with self.assertRaisesRegex(ValueError, 'ordinary'):
                providers.checkout('odin-lint', root)
            source.unlink()
            (root / 'toolchain.lock.json').write_text('{"odin":{"commit":"other"}}')
            with self.assertRaisesRegex(ValueError, 'compiler'):
                providers.checkout('odin-fuzz', root)

    def test_inherited_tool_overrides_are_cleared(self):
        keys = ('ODIN_ROOT', 'EMCC', 'EM_CONFIG', 'NODE_PATH', 'ODIN_FUZZ_SCANNER', 'CHROMIUM_BIN')
        with patch.dict(os.environ, dict.fromkeys(keys, 'ambient')):
            providers.base_environment()
            self.assertFalse(set(keys).intersection(os.environ))

    def test_browser_runner_is_private_and_rejects_redirected_tools(self):
        with tempfile.TemporaryDirectory(dir='.work') as tmp, \
                patch.object(providers, 'SYSTEM', 'aarch64-darwin'), \
                patch.dict(os.environ, {}, clear=True), \
                patch.object(providers, 'run') as run:
            tools = Path(tmp).resolve()
            shell = tools / 'chrome-headless-shell-mac-arm64/chrome-headless-shell'
            shell.parent.mkdir()
            (tools / 'node').touch(mode=0o700)
            shell.symlink_to(tools / 'node')
            files = {'index.html', 'odin.js', 'showcase.js', 'showcase.wasm'}
            for name in files:
                (tools / name).write_text(name)
            with patch.object(providers, 'browser_root', return_value=tools):
                with self.assertRaisesRegex(ValueError, 'setup --web --browser'):
                    providers.web_smoke(tools)
                run.assert_not_called()
                shell.unlink()
                shell.touch(mode=0o700)

                def inspect(node, script, *, cwd, env):
                    self.assertEqual(node, tools / 'node')
                    self.assertEqual(script, 'check-web.mjs')
                    self.assertEqual(cwd.parent, Path('/tmp').resolve())
                    self.assertEqual(cwd.stat().st_mode & 0o077, 0)
                    self.assertEqual({file.name for file in cwd.iterdir()}, files | {script})
                    self.assertEqual(env, {'HOME': str(cwd), 'TMPDIR': str(cwd), 'PATH': '/usr/bin:/bin'})

                run.side_effect = inspect
                providers.web_smoke(tools)
                run.assert_called_once()
                self.assertFalse(run.call_args.kwargs['cwd'].exists())

    def test_browser_override_requires_explicit_verified_executable(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(providers.pwd, 'getpwuid') as account, \
                patch.dict(os.environ, HOME=tmp + '/sandbox', clear=True), patch.object(providers, 'run') as run, \
                patch.object(providers, 'SYSTEM', 'aarch64-darwin'):
            home = Path(tmp).resolve()
            account.return_value.pw_dir = str(home)
            root = providers.browser_root()
            original = root / 'chrome-headless-shell-mac-arm64/chrome-headless-shell'
            original.parent.mkdir(parents=True)
            original.touch(mode=0o700)
            (root / 'node').touch(mode=0o700)
            for name in ('index.html', 'odin.js', 'showcase.js', 'showcase.wasm'):
                (root / name).touch()
            lane = home / 'signed tools'
            lane.mkdir()
            shell = lane / 'chrome-headless-shell'
            shell.write_bytes(b'signed')
            shell.chmod(0o700)
            receipt = lane / 'receipt.json'
            data = dict(version='999.0.1.2', sourceSha256=hashlib.sha256(b'original').hexdigest(),
                        archiveSha256=hashlib.sha256(b'another archive').hexdigest(),
                        signedSha256=hashlib.sha256(b'signed').hexdigest())

            def check(*flags):
                providers.web_smoke(root)
                self.assertEqual(run.call_args.args, (root / 'node', 'check-web.mjs', *flags))

            def reject():
                run.reset_mock()
                with self.assertRaisesRegex(ValueError, 'PROJECT_CHROME_HEADLESS_SHELL'):
                    providers.web_smoke(root)
                run.assert_not_called()

            receipt.write_text(json.dumps(data))
            check()
            os.environ['PROJECT_CHROME_HEADLESS_SHELL'] = shell.name
            reject()
            os.environ['PROJECT_CHROME_HEADLESS_SHELL'] = str(shell)
            receipt.write_text('{')
            reject()
            for change in (dict(version='other'), dict(archiveSha256='invalid'),
                           dict(sourceSha256=None), dict(signedSha256='0' * 64)):
                with self.subTest(change=change):
                    receipt.write_text(json.dumps({**data, **change}))
                    reject()
            receipt.write_text(json.dumps(data))
            check('--signed-shell', str(shell))
            original.unlink()
            check('--signed-shell', str(shell))
            original.touch(mode=0o700)
            saved = receipt.rename(lane / 'saved')
            receipt.symlink_to(saved)
            reject()
            receipt.unlink()
            saved.rename(receipt)
            shell.write_bytes(b'changed')
            reject()
            original.write_bytes(b'signed')
            shell.unlink()
            shell.symlink_to(original)
            reject()
            with patch.object(providers, 'SYSTEM', 'x86_64-linux'), \
                    patch.object(providers, 'signed_browser_available') as select:
                providers.web_smoke(root)
                select.assert_not_called()
                self.assertEqual(run.call_args.args, (providers.NODE, 'check-web.mjs'))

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
