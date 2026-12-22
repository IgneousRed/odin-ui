#!/usr/bin/env python3
"""Check Odin UI, then explore its disposable replay examples on macOS."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
# Isolated Python omits the script directory from its import path.
sys.path.insert(0, str(ROOT / 'tool'))
import providers


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def locked_fuzz_environment(environment, selected):
    if environment.get('ODIN_FUZZ_SCANNER'):
        raise ValueError('ODIN_FUZZ_SCANNER overrides are not allowed')
    for name in ('ODIN_UI_TOOLS', 'ODIN_FUZZ_REVISION', 'ODIN_FUZZ_BIN', 'ODIN_FUZZ_SCANNER_CACHE',
                 'ODIN_FUZZ_LLVM_BIN', 'ODIN_FUZZ_LLD_BIN', 'ODIN', 'ODIN_ROOT', 'SDKROOT', 'RAYLIB_LIB_DIR'):
        if not selected.get(name) or environment.get(name) != selected[name]:
            raise ValueError(name + ' differs from the locked environment; reenter through tool/dev --profile fuzz')
    return selected


def source_identity(environment=None):
    git = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=ROOT, env=environment, text=True, capture_output=True)
    head = None
    if git.returncode == 0 and Path(git.stdout.strip()).resolve() == ROOT:
        paths = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=ROOT, env=environment)
        names = set(paths.split(b'\0')) - {b''}
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, env=environment, text=True).strip()
    else:
        # Source archives have no Git metadata; hash the same ordinary source tree.
        names = set()
        for directory, children, files in os.walk(ROOT):
            children[:] = [name for name in children if name not in ('.git', '.private', '.local', '.work', '.vendor', 'binaries', '__pycache__')
                           and not (Path(directory) / name).is_symlink()]
            names.update(os.fsencode(str((Path(directory) / name).relative_to(ROOT)))
                         for name in files if name != 'AGENTS.md')
    identity = hashlib.sha256()
    for name in sorted(names):
        path = ROOT / os.fsdecode(name)
        identity.update(name + b'\0')
        identity.update(path.read_bytes() if path.is_file() else b'<deleted>')
        identity.update(b'\0')
    return {'head': head, 'sha256': identity.hexdigest()}


def verify_coverage(report, launches):
    if report['status'] != 'ok' or report['finding_count'] != 0:
        raise ValueError('only a clean summary can satisfy the coverage gate')
    expected = {(app['name'], app['path']) for app in launches}
    seen = set()
    for app in report['applications']:
        key = (app['name'], app['path'])
        if key in seen or key not in expected:
            raise ValueError('unexpected or duplicate application in fuzz report')
        seen.add(key)
        if (app['status'] != 'explored' or app['coverage_mode'] != 'llvm_sancov'
                or app['executions'] <= 0 or app['first_party_edges_hit'] <= 0):
            raise ValueError(f'{app["name"]}: require explored LLVM coverage with actual executions and edges')
    if seen != expected:
        raise ValueError('fuzz report is missing configured applications')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--budget', type=int, default=30, help='total exploration seconds (default: 30)')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--thread-count', type=int, help='compiler threads for prerequisite checks and exploration')
    parser.add_argument('--skip-checks', action='store_true', help='reuse prerequisite check.sh already passed on this tree and toolchain')
    options = parser.parse_args()
    if os.environ.get('PROJECT_ROOT') != str(ROOT) or not os.environ.get('ODIN_FUZZ_REVISION'):
        os.execv(ROOT / 'tool/dev', [str(ROOT / 'tool/dev'), '--profile', 'fuzz', 'python3', '-IB', str(Path(__file__).resolve()), *sys.argv[1:]])
    if sys.platform != 'darwin':
        raise ValueError('odin-fuzz requires macOS; the portable check suite remains available')
    if options.budget <= 0:
        raise ValueError('--budget must be positive')
    if options.thread_count is not None and options.thread_count <= 0:
        raise ValueError('--thread-count must be positive')
    # Recreate the locked environment offline, even in an edited or stale shell.
    inherited = os.environ.copy()
    providers.verify_pins()
    paths = providers.local_paths([])
    providers.base_environment()
    inputs = providers.select_inputs(paths)
    providers.activate(providers.compiler(), inputs)
    fuzz = providers.fuzz_profile(inputs)
    environment = locked_fuzz_environment(inherited, os.environ.copy())
    odin = environment['ODIN']
    report = subprocess.check_output([odin, 'report'], env=environment, text=True)
    version = providers.LOCK['odin']['llvm']
    if not re.search(r'Backend:\s*LLVM\s+' + re.escape(version) + r'\b', report):
        raise ValueError('Expected Odin backend LLVM ' + version)
    llvm_tools = {}
    for tool in ('clang', 'clang++', 'llvm-symbolizer', 'dsymutil', 'llvm-nm', 'ld64.lld'):
        directory = environment['ODIN_FUZZ_LLD_BIN' if tool == 'ld64.lld' else 'ODIN_FUZZ_LLVM_BIN']
        executable = str(Path(directory) / tool)
        identity = subprocess.check_output([executable, '--version'], env=environment, text=True)
        llvm_tools[tool] = {'path': executable, 'version': identity.strip()}
        if not re.search(r'Homebrew .*?\b' + re.escape(version) + r'\b', identity):
            raise ValueError(f'{tool} must match LLVM {version} from odin report')
    libraries = environment['RAYLIB_LIB_DIR']
    if not (Path(libraries) / 'libraylib.620.dylib').is_file():
        raise ValueError('native replay requires the locked raylib 6.2 library')
    if not options.skip_checks:
        thread_flags = [] if options.thread_count is None else [f'-thread-count:{options.thread_count}']
        subprocess.run([str(ROOT / 'tool/check.sh'), *thread_flags], cwd=ROOT, env=environment, check=True)
    base = ROOT / '.local/fuzz'
    if 'odin-fuzz' in inputs:
        base /= fuzz['revision']
    base.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='campaign-', dir=base))
    metadata = {
        'tool': fuzz, 'lint': inputs.get('odin-lint', (providers.LINT, None))[0],
        'odin_report': report, 'compiler_sha256': digest(odin), 'llvm_tools': llvm_tools, 'native_library_directory': libraries,
        'source': source_identity(environment), 'configuration_sha256': digest(ROOT / 'odin-fuzz.json'),
        'seed': options.seed, 'budget': options.budget, 'thread_count': options.thread_count,
        'prerequisites': 'caller-verified' if options.skip_checks else 'passed',
    }
    metadata.update(stage='bootstrap', verified=False, compiler=odin, sdk=environment['SDKROOT'],
                    scanner_cache=environment['ODIN_FUZZ_SCANNER_CACHE'], native_pins=providers.LOCK['odin'])
    print('Fuzz reports and replay artifacts: ' + str(run), flush=True)
    try:
        command = [sys.executable, '-IB', environment['ODIN_FUZZ_BIN']]
        thread_arguments = [] if options.thread_count is None else ['--thread-count', str(options.thread_count)]
        metadata['stage'] = 'doctor'
        with (run / 'doctor.log').open('w') as log:
            subprocess.run(command + ['doctor'], cwd=ROOT, env=environment, check=True, stdout=log, stderr=subprocess.STDOUT)
        metadata['stage'] = 'discovery'
        with (run / 'scan.log').open('w') as log:
            subprocess.run(command + ['scan', str(ROOT), '--work-dir', str(run), *thread_arguments], cwd=ROOT, env=environment, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        metadata['stage'] = 'exploration'
        with (run / 'explore.log').open('w') as log:
            result = subprocess.run(command + ['explore', str(ROOT), '--work-dir', str(run),
                                    '--corpus-dir', str(base / 'corpus'), '--budget', str(options.budget),
                                    '--seed', str(options.seed), *thread_arguments],
                                    cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT)
        metadata['explore_exit'] = result.returncode
        if result.returncode not in (0, 1):
            print('Exploration setup failed; inspect setup diagnostics and safe summary metadata.', file=sys.stderr)
            return 2
        metadata['stage'] = 'coverage'
        summaries = list(run.glob('runs/*/summary.json'))
        if len(summaries) != 1:
            raise ValueError('expected one safe summary.json; preserve the run for infrastructure review')
        summary = json.loads(summaries[0].read_text())
        metadata['finding_count'] = summary['finding_count']
        if result.returncode == 1 or summary['finding_count'] > 0:
            metadata['stage'] = 'triage-required'
            print('Findings require restricted triage. Keep this run local. Do not open detailed reports or bundles.', file=sys.stderr)
            return 1
        launches = json.loads((ROOT / 'odin-fuzz.json').read_text())['applications']
        verify_coverage(summary, launches)
        metadata['applications'] = [{key: app[key] for key in ('name', 'executions', 'first_party_edges_hit', 'corpus_loaded', 'corpus_saved')}
                                    for app in summary['applications']]
        metadata['stage'] = 'complete'
        metadata['verified'] = True
        print('Every configured replay has LLVM coverage feedback; no confirmed findings.')
        return 0
    finally:
        (run / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print('Fuzz verification failed: ' + str(error), file=sys.stderr)
        sys.exit(2)
