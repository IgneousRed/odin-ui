"""Project-local tools. Only explicit setup downloads or builds dependencies."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / '.local/vendor'
SYSTEM = {('Darwin', 'arm64'): 'aarch64-darwin',
          ('Linux', 'x86_64'): 'x86_64-linux'}.get((platform.system(), platform.machine()))
LOCK = json.loads((ROOT / 'tool/native.lock.json').read_text())
LINT = json.loads((ROOT / 'odin-lint.lock.json').read_text())
FUZZ = json.loads((ROOT / 'odin-fuzz.lock.json').read_text())
VET = ('-vet -vet-tabs -vet-using-param -vet-nil-deref -vet-uninitialized '
       '-vet-atomic-access -strict-style -warnings-as-errors').split()


def location(name, *inputs):
    key = hashlib.sha256(json.dumps([SYSTEM, *inputs], sort_keys=True).encode()).hexdigest()
    return VENDOR / (name + '-' + key[:24])


BOOTSTRAP = ROOT / 'tool/odin-path'
NATIVE = location('native', LOCK['odin'], LINT)
NODE_ROOT = location('node', LOCK['node'])
WEB = location('web', LOCK['emscripten'], LOCK['raylib'], LOCK['node'])
BROWSER = location('browser', LOCK['playwright'])
NODE = NODE_ROOT / 'bin/node'
LINTER = NATIVE / 'odin-lint'
FUZZ_ROOT = location('odin-fuzz', FUZZ)
LLVM_BIN = '/opt/homebrew/opt/llvm/bin'
LLD_BIN = '/opt/homebrew/opt/lld/bin'


def archive(lock):
    if not re.fullmatch('[0-9a-f]{40}', lock['revision']):
        raise ValueError('Expected a full source revision')
    return {'url': 'https://codeload.github.com/{repository}/tar.gz/{revision}'.format(**lock),
            'hash': lock['archive_sha256']}


def checksum(pin):
    value = pin['hash']
    if re.fullmatch('[0-9a-f]{64}', value):
        return 'sha256', bytes.fromhex(value)
    alg, encoded = value.split('-', 1)
    raw = base64.b64decode(encoded, validate=True)
    if alg not in ('sha256', 'sha512') or len(raw) != hashlib.new(alg).digest_size:
        raise ValueError('Invalid archive checksum')
    return alg, raw


def verify_pins():
    odin = LOCK['odin']
    if not verified_file(BOOTSTRAP, 'sha256', bytes.fromhex(odin['bootstrap_sha256'])) or not os.access(BOOTSTRAP, os.X_OK):
        raise ValueError('Missing or changed tool/odin-path')
    if not re.fullmatch('[0-9a-f]{40}', odin['revision']) or odin['revision'] not in BOOTSTRAP.read_text():
        raise ValueError('Odin revision does not match tool/odin-path')
    for name, lock in [('odin-lint', LINT), ('odin-fuzz', FUZZ)]:
        if lock['repository'] != 'IgneousRed/' + name:
            raise ValueError('Unexpected upstream for ' + name)
        checksum(archive(lock))
    def validate(value):
        if isinstance(value, dict):
            if 'url' in value:
                if not value['url'].startswith('https://'):
                    raise ValueError('Expected HTTPS')
                checksum(value)
            for item in value.values():
                validate(item)
    validate(LOCK)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def verified_file(path, alg, expected):
    if not path.is_file() or path.is_symlink():
        return False
    h = hashlib.new(alg)
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.digest() == expected


def download(pin):
    # Cache only verified bytes. A failed setup can reuse every completed download.
    alg, expected = checksum(pin)
    target = VENDOR / 'archive' / expected.hex()
    if verified_file(target, alg, expected):
        return target
    if os.environ.get('ODIN_UI_OFFLINE') == '1':
        raise ValueError('Missing or corrupt offline input: ' + pin['url'])
    target.parent.mkdir(parents=True, exist_ok=True)
    print('Fetching', pin['url'], flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT / '.work') as tmp:
        path = Path(tmp) / 'download'
        run('curl', '-q', '-fLsS', '--proto', '=https', '--retry', '2', '-o', path, pin['url'])
        if not verified_file(path, alg, expected):
            raise ValueError('Checksum mismatch: ' + pin['url'])
        path.replace(target)
    return target


def fetch(pin, destination, *, unpack=True):
    path = download(pin)
    if not unpack:
        shutil.copyfile(path, destination)
        return
    destination.mkdir(parents=True, exist_ok=True)
    if pin['url'].endswith('.zip'):
        run('unzip', '-q', path, '-d', destination)
    else:
        run('tar', '-xf', path, '--strip-components=1', '-C', destination)


def install(target, builder, *args):
    if target.is_dir():
        return
    VENDOR.mkdir(parents=True, exist_ok=True)
    (ROOT / '.work').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / '.work') as tmp:
        stage = Path(tmp) / 'stage'
        stage.mkdir()
        builder(stage, *args)
        stage.rename(target)


def compiler(setup=False):
    pin = LOCK['odin']
    if SYSTEM == 'aarch64-darwin':
        args = [BOOTSTRAP]
        if not setup or os.environ.get('ODIN_UI_OFFLINE') == '1':
            args.append('--offline')
        odin = Path(subprocess.check_output(args, text=True).strip())
        clt = '/Library/Developer/CommandLineTools'
        os.environ.update(DEVELOPER_DIR=clt, SDKROOT=clt + '/SDKs/MacOSX27.2.sdk',
                          PATH=os.pathsep.join((LLVM_BIN, LLD_BIN, os.environ['PATH'])))
    else:
        root = location('odin', pin['archives'][SYSTEM])
        if setup:
            install(root, lambda stage: fetch(pin['archives'][SYSTEM], stage))
        odin = root / 'odin'
    if not odin.is_absolute() or not odin.is_file():
        raise ValueError('Run ./tool/dev setup to provision Odin')
    os.environ['ODIN'] = str(odin)
    os.environ['ODIN_ROOT'] = str(odin.parent)
    os.environ['PATH'] = str(odin.parent) + os.pathsep + os.environ['PATH']
    version = subprocess.check_output([odin, 'version'], text=True).strip()
    revision = version.rsplit(':', 1)[-1]
    if len(revision) < 7 or not pin['revision'].startswith(revision):
        raise ValueError('Unexpected Odin compiler: ' + version)
    return odin


def native(stage, odin, threads):
    src = stage.parent / 'lint'
    fetch(archive(LINT), src)
    packages = 'src,effects,functions,state,test'
    run(odin, 'check', 'src', *threads, *VET, '-vet-packages:' + packages,
        '-strict-style-packages:' + packages, cwd=src)
    run(odin, 'check', 'src', *threads, *VET, '-vet-unused-procedures',
        '-vet-packages:src,effects,state', cwd=src)
    binary = stage / 'odin-lint'
    linker = ['-linker:default'] if SYSTEM == 'aarch64-darwin' else []
    run(odin, 'build', 'src', '-debug', '-o:speed', *threads, *linker,
        '-define:ODIN_LINT_REVISION=' + LINT['revision'], '-out:' + str(binary), cwd=src)
    shutil.copyfile(src / 'LICENSE', stage / 'odin-lint-LICENSE')
    check_version(binary)


def check_version(binary):
    identity = subprocess.check_output([binary, '--version'], text=True)
    if LINT['revision'] not in identity or LINT['version'] not in identity:
        raise ValueError('Unexpected linter version: ' + identity)


def base_environment():
    for key in list(os.environ):
        if key == 'ODIN_UI_OFFLINE':
            continue
        if key.startswith(('EM_', 'EMSDK', 'EMCC_', 'ODIN_', 'PLAYWRIGHT_', 'DYLD_')) or key in (
                'EMCC', 'EMSCRIPTEN_ROOT', 'NODE_PATH', 'NODE_OPTIONS', 'PYTHONPATH', 'PYTHONHOME',
                'CHROMIUM_BIN', 'WEBKIT_BIN', 'LIBRARY_PATH', 'LD_LIBRARY_PATH', 'RAYLIB_WEB_LIB'):
            del os.environ[key]
    os.environ['PATH'] = os.pathsep.join([str(Path(sys.executable).parent), '/usr/bin', '/bin',
                                          '/usr/sbin', '/sbin', '/opt/homebrew/bin', '/usr/local/bin'])


def activate(odin):
    if not all(p.is_file() for p in (NODE, LINTER)):
        raise ValueError('Run ./tool/dev setup first (also after changing tool pins)')
    lib = odin.parent / 'vendor/raylib' / ('macos' if sys.platform == 'darwin' else 'linux')
    os.environ.update(PROJECT_ROOT=str(ROOT), ODIN_UI_TOOLS=str(NATIVE),
                      NODE=str(NODE), ODIN_LINT_BIN=str(LINTER),
                      RAYLIB_LIB_DIR=str(lib), LIBRARY_PATH=str(lib),
                      PATH=os.pathsep.join(map(str, (NODE.parent, NATIVE, ROOT / 'tool', os.environ['PATH']))))
    if WEB.is_dir():
        web_environment(WEB, frozen=True)
    if BROWSER.is_dir():
        browser_environment()


def verify_fuzz_source(root, pin):
    # Check the CLI and scanner sources against the original verified archive.
    alg, expected = checksum(pin)
    cached = VENDOR / 'archive' / expected.hex()
    if not root.is_dir() or root.is_symlink() or not verified_file(cached, alg, expected):
        raise ValueError('Missing or invalid odin-fuzz input; run ./tool/dev setup --fuzz')
    files = set()
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected link in odin-fuzz source')
        if not path.is_dir():
            files.add(path)
    with tarfile.open(cached) as source:
        for member in source:
            if member.isdir():
                continue
            path = root / member.name.split('/', 1)[1]
            if not member.isfile() or path not in files or not path.is_file() or path.read_bytes() != source.extractfile(member).read():
                raise ValueError('Missing or changed odin-fuzz source; move the damaged copy aside and rerun setup --fuzz')
            files.remove(path)
    if files:
        raise ValueError('Unexpected file in odin-fuzz source')


def fuzz_profile(setup=False):
    if SYSTEM != 'aarch64-darwin':
        raise ValueError('The optional fuzz profile requires Apple Silicon macOS')
    pin = archive(FUZZ)
    if setup:
        install(FUZZ_ROOT, lambda stage: fetch(pin, stage))
    verify_fuzz_source(FUZZ_ROOT, pin)
    os.environ.update(ODIN_FUZZ_BIN=str(FUZZ_ROOT / 'odin-fuzz'), ODIN_FUZZ_REVISION=FUZZ['revision'],
                      ODIN_FUZZ_LLVM_BIN=LLVM_BIN, ODIN_FUZZ_LLD_BIN=LLD_BIN,
                      ODIN_FUZZ_SCANNER_CACHE=str(location('scanner', FUZZ, LOCK['odin'])),
                      PATH=os.pathsep.join((LLVM_BIN, LLD_BIN, os.environ['PATH'])))


def web_environment(root, frozen):
    sdk = root / 'sdk'
    em = sdk / 'emscripten'
    os.environ.update(EM_CONFIG=str(root / 'config'), EM_CACHE=str(em / 'cache'),
                      EM_FROZEN_CACHE='1' if frozen else '0', EMSDK_PYTHON=sys.executable,
                      EMCC=str(em / 'emcc'), RAYLIB_WEB_LIB=str(root / 'libraylib.web.a'),
                      RAYLIB_WEB_LICENSE=str(root / 'raylib-LICENSE'),
                      PATH=str(em) + os.pathsep + os.environ['PATH'])


def web(stage):
    sdk = LOCK['emscripten']
    fetch(sdk['archives'][SYSTEM], stage / 'sdk')
    for name, license in sdk['licenses'].items():
        fetch(license, stage / (name + '-LICENSE'), unpack=False)
    raylib = stage.parent / 'raylib'
    fetch(LOCK['raylib'], raylib)
    # Derive paths from the selected SDK at invocation, including after staging.
    (stage / 'config').write_text(
        "import os\n"
        "sdk = os.path.join(os.path.dirname(os.environ['EM_CONFIG']), 'sdk')\n"
        "LLVM_ROOT = os.path.join(sdk, 'bin')\n"
        "BINARYEN_ROOT = sdk\n"
        "EMSCRIPTEN_ROOT = os.path.join(sdk, 'emscripten')\n"
        "NODE_JS = os.environ['NODE']\nJS_ENGINES = [NODE_JS]\nFROZEN_CACHE = True\n")
    web_environment(stage, frozen=False)
    run('make', '-C', raylib / 'src', '-j2', 'PLATFORM=PLATFORM_WEB',
        'RAYLIB_LIBTYPE=STATIC', 'GRAPHICS=GRAPHICS_API_OPENGL_ES2')
    shutil.copyfile(raylib / 'src/libraylib.web.a', stage / 'libraylib.web.a')
    shutil.copyfile(raylib / 'LICENSE', stage / 'raylib-LICENSE')
    smoke = stage.parent / 'smoke.c'
    smoke.write_text('#include "raylib.h"\nint main(void) { return GetRandomValue(1, 1) != 1; }\n')
    js = smoke.with_suffix('.js')
    base = ['emcc', smoke, '-I' + str(raylib / 'src'), stage / 'libraylib.web.a', '-sUSE_GLFW=3']
    run(*base, '-sENVIRONMENT=node', '-sEXIT_RUNTIME=1', '-o', js)
    run(NODE, js)
    for level in ('-O0', '-O1', '-O2'):
        run(*base, level, '-g', '-sSTACK_SIZE=2097152', '-sINITIAL_MEMORY=33554432',
            '-sALLOW_MEMORY_GROWTH=1', '-sASSERTIONS=1', '-sENVIRONMENT=web', '-o', js)


def browser(stage):
    pins = LOCK['playwright']
    if SYSTEM != 'aarch64-darwin':
        raise ValueError('Install Chromium from your Linux package manager')
    for name, pin in pins['npm'].items():
        fetch(pin, stage / 'node_modules' / ('playwright-core' if name == 'core' else name))
    revision = pins['chromiumRevision']
    for name, folder in [('chromium', 'chromium-' + revision),
                         ('headless', 'chromium_headless_shell-' + revision),
                         ('webkit', 'webkit-' + pins['webkitRevision']), ('ffmpeg', 'ffmpeg-1013')]:
        fetch(pins['archives'][name], stage / folder)
    (stage / 'bin').mkdir()
    (stage / 'bin/playwright').symlink_to('../node_modules/playwright/cli.js')


def browser_environment():
    pins = LOCK['playwright']
    chrome = BROWSER / ('chromium-' + pins['chromiumRevision']) / 'chrome-mac-arm64'
    webkit = BROWSER / ('webkit-' + pins['webkitRevision'])
    modules = BROWSER / 'node_modules'
    os.environ.update(PLAYWRIGHT_PACKAGE=str(modules / 'playwright'),
                      PLAYWRIGHT_NODE_MODULES=str(modules), PLAYWRIGHT_MODULE=str(modules / 'playwright/index.mjs'),
                      PLAYWRIGHT_BROWSERS_PATH=str(BROWSER), PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD='1',
                      CHROMIUM_BIN=str(chrome / 'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing'),
                      WEBKIT_BIN=str(webkit / 'pw_run.sh'), PATH=str(BROWSER / 'bin') + os.pathsep + os.environ['PATH'])


def main():
    verify_pins()
    args = sys.argv[1:]
    if args == ['--verify']:
        return
    if not SYSTEM:
        raise ValueError('Supported hosts: Apple Silicon macOS and x86-64 Linux')
    lint_threads = os.environ.get('ODIN_LINT_THREAD_COUNT')
    base_environment()
    if args[:1] == ['setup']:
        parser = argparse.ArgumentParser(prog='tool/dev setup')
        parser.add_argument('--thread-count', type=int)
        parser.add_argument('--offline', action='store_true')
        parser.add_argument('--web', action='store_true')
        parser.add_argument('--browser', action='store_true')
        parser.add_argument('--fuzz', action='store_true')
        options = parser.parse_args(args[1:])
        if options.thread_count is not None and options.thread_count < 1:
            parser.error('expected a positive thread count')
        if lint_threads is not None and not re.fullmatch('[1-9][0-9]*', lint_threads):
            parser.error('ODIN_LINT_THREAD_COUNT must be a positive integer')
        count = options.thread_count or lint_threads
        threads = [f'-thread-count:{count}'] if count else []
        if options.offline:
            os.environ['ODIN_UI_OFFLINE'] = '1'
        odin = compiler(setup=True)
        install(NODE_ROOT, lambda stage: fetch(LOCK['node']['archives'][SYSTEM], stage))
        install(NATIVE, native, odin, threads)
        activate(odin)
        check_version(LINTER)
        if options.web:
            install(WEB, web)
        if options.browser:
            install(BROWSER, browser)
        if options.fuzz:
            fuzz_profile(setup=True)
        return
    activate(compiler())
    if args[:2] == ['--profile', 'fuzz']:
        fuzz_profile()
        args = args[2:]
    if not args:
        args = [os.environ.get('SHELL') or '/bin/sh']
    os.execvpe(args[0], args, os.environ)


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit('Odin UI setup: ' + str(error))
