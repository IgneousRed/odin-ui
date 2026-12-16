"""Prevent incomplete/ASan-only campaigns from satisfying the coverage gate."""
import copy
import importlib.util
import hashlib
import io
import tarfile
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('fuzz_driver', Path(__file__).with_name('run-odin-fuzz.py'))
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)


class LockedSetupTests(unittest.TestCase):
    def setUp(self):
        self.variables = {name: '/selected/' + name for name in (
            'ODIN_UI_TOOLS', 'ODIN_FUZZ_REVISION', 'ODIN_FUZZ_BIN', 'ODIN_FUZZ_SCANNER_CACHE',
            'ODIN_FUZZ_LLVM_BIN', 'ODIN_FUZZ_LLD_BIN', 'ODIN', 'ODIN_ROOT', 'SDKROOT', 'RAYLIB_LIB_DIR')}
        self.variables['PATH'] = '/selected/tools'
        self.environment = {**self.variables, 'PATH': '/ambient/tools'}

    def test_direct_driver_bootstraps_only_the_explicit_fuzz_profile(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(driver.sys, 'argv', ['run-odin-fuzz.py', '--budget', '5']), \
                patch.object(driver.os, 'execv', side_effect=RuntimeError('inert bootstrap')) as execute:
            with self.assertRaisesRegex(RuntimeError, 'inert bootstrap'):
                driver.main()
            self.assertEqual(execute.call_args.args[1],
                             [str(driver.ROOT / 'tool/dev'), '--profile', 'fuzz', 'python3', '-IB',
                              str(Path(driver.__file__).resolve()), '--budget', '5'])

    def test_selects_verified_tools_and_upstream_scanner_cache(self):
        clean = driver.locked_fuzz_environment(self.environment, self.variables)
        self.assertEqual(clean, self.variables)
        self.assertNotIn('ODIN_FUZZ_SCANNER', clean)
        self.assertNotIn('/ambient/tools', clean['PATH'])

    def test_refuses_stale_selection_and_ambient_tools(self):
        for key in (*self.variables, 'ODIN_FUZZ_SCANNER'):
            if key == 'PATH':
                continue
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                driver.locked_fuzz_environment({**self.environment, key: '/tmp/inert'}, self.variables)
        for value in ('', 'odin-fuzz', '/tmp/legacy/odin-fuzz'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'ODIN_FUZZ_BIN'):
                driver.locked_fuzz_environment({**self.environment, 'ODIN_FUZZ_BIN': value}, self.variables)

    def test_rejects_missing_or_changed_scanner_sources_offline(self):
        with tempfile.TemporaryDirectory(dir='.work') as directory:
            vendor = Path(directory)
            package = vendor / 'package'
            (package / 'src').mkdir(parents=True)
            archive = vendor / 'archive'
            archive.mkdir()
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w') as output:
                for name in ('odin-fuzz', 'src/main.odin'):
                    member = tarfile.TarInfo('release/' + name)
                    member.size = 4
                    output.addfile(member, io.BytesIO(b'test'))
                    (package / name).write_bytes(b'test')
            pin = {'hash': hashlib.sha256(data.getvalue()).hexdigest()}
            cached = archive / pin['hash']
            cached.write_bytes(data.getvalue())
            with patch.object(driver.providers, 'VENDOR', vendor):
                verify = driver.providers.verify_fuzz_source
                verify(package, pin)
                original = package / 'src/main.odin'
                original.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    verify(package, pin)
                original.unlink()
                with self.assertRaises(ValueError):
                    verify(package, pin)
                original.symlink_to('../odin-fuzz')
                with self.assertRaises(ValueError):
                    verify(package, pin)
                original.unlink()
                original.write_bytes(b'test')
                cached.write_bytes(b'truncated')
                with self.assertRaises(ValueError):
                    verify(package, pin)

    def test_main_rejects_substitution_before_running_driver(self):
        with patch.dict(os.environ, {**self.environment, 'PROJECT_ROOT': str(driver.ROOT),
                                     'ODIN_FUZZ_SCANNER': '/tmp/inert'}, clear=True), \
                patch.object(driver.sys, 'argv', ['run-odin-fuzz.py']), patch.object(driver.sys, 'platform', 'darwin'), \
                patch.object(driver.providers, 'compiler'), patch.object(driver.providers, 'activate'), \
                patch.object(driver.providers, 'fuzz_profile'), patch.object(driver.subprocess, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'ODIN_FUZZ_SCANNER'):
                driver.main()
            run.assert_not_called()


class CoverageGateTests(unittest.TestCase):
    def setUp(self):
        self.launches = [{'name': 'showcase', 'path': 'example/showcase'},
                         {'name': 'failure', 'path': 'example/failure_policy'}]
        self.report = {'status': 'ok', 'finding_count': 0, 'applications': [dict(app, status='explored', coverage_mode='llvm_sancov',
                                             executions=10, first_party_edges_hit=20) for app in self.launches]}

    def test_requires_each_application_and_real_feedback(self):
        driver.verify_coverage(self.report, self.launches)
        for field, value in [('status', 'unsupported'), ('coverage_mode', 'asan_only'),
                             ('executions', 0), ('first_party_edges_hit', 0)]:
            report = copy.deepcopy(self.report)
            report['applications'][1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                driver.verify_coverage(report, self.launches)

    def test_missing_duplicate_and_unexpected_launches_fail(self):
        for apps in [self.report['applications'][:1],
                     [self.report['applications'][0]] * 2,
                     [dict(self.report['applications'][0], name='other')]]:
            with self.subTest(apps=apps), self.assertRaises(ValueError):
                driver.verify_coverage(dict(self.report, applications=apps), self.launches)

    def test_findings_and_failed_summaries_cannot_pass(self):
        for changes in [dict(finding_count=1), dict(status='findings'), dict(status='error')]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                driver.verify_coverage(dict(self.report, **changes), self.launches)

    def test_source_archive_identity_needs_no_git_metadata_or_outputs(self):
        with tempfile.TemporaryDirectory(dir='.work') as directory:
            root = Path(directory).resolve()
            source = root / 'main.odin'
            source.write_text('package main\n')
            with patch.object(driver, 'ROOT', root):
                initial = driver.source_identity()
                self.assertIsNone(initial['head'])
                (root / 'AGENTS.md').write_text('synthetic private instructions')
                self.assertEqual(driver.source_identity(), initial)
                for name in ('.work', '.private', '.local', '.vendor'):
                    (root / name).mkdir()
                    (root / name / 'output').write_text('excluded')
                self.assertEqual(driver.source_identity(), initial)
                source.write_text('package changed\n')
                self.assertNotEqual(driver.source_identity()['sha256'], initial['sha256'])


if __name__ == '__main__':
    unittest.main()
