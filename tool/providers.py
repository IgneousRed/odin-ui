"""Project-local tools. Only explicit setup downloads dependencies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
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
sys.path.insert(0, str(ROOT / 'tool'))
import pins
from pins import archive, checksum

LOCK, LINT, FUZZ = pins.read_locks(lambda name: (ROOT / name).read_bytes())
VET = ('-vet -vet-tabs -vet-using-param -vet-nil-deref -vet-uninitialized '
       '-vet-atomic-access -strict-style -warnings-as-errors').split()


def location(name, *inputs):
    key = hashlib.sha256(json.dumps([SYSTEM, *inputs], sort_keys=True).encode()).hexdigest()
    return VENDOR / (name + '-' + key[:24])


BOOTSTRAP = ROOT / 'tool/odin-path'
NODE_ROOT = location('node', LOCK['node'])
WEB = location('web', LOCK['emscripten'], LOCK['raylib'], LOCK['node'])
NODE = NODE_ROOT / 'bin/node'
LLVM_BIN = '/opt/homebrew/opt/llvm/bin'
LLD_BIN = '/opt/homebrew/opt/lld/bin'


def verify_pins():
    if BOOTSTRAP.is_symlink() or not BOOTSTRAP.is_file() or not os.access(BOOTSTRAP, os.X_OK):
        raise ValueError('Missing or changed tool/odin-path')
    pins.verify(LOCK, LINT, FUZZ, BOOTSTRAP.read_bytes())


def local_paths(args):
    return pins.local_paths(args, ROOT)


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


def checkout(name, root):
    required = ['LICENSE', 'VERSION', 'src/main.odin']
    if name == 'odin-fuzz':
        required += ['odin-fuzz', 'tool/odin_fuzz.py', 'toolchain.lock.json']
    else:
        required.append('src/effects/cli.odin')
    files = {}
    # Only the build/CLI payload, including new uncommitted scanner sources.
    pending = [root / 'src']
    while pending:
        directory = pending.pop()
        if directory.is_symlink():
            raise ValueError('Unexpected local source link: ' + str(directory))
        for path in directory.iterdir():
            if path.name.startswith('.'):
                continue
            if path.is_dir():
                pending.append(path)
            elif path.suffix == '.odin':
                required.append(path.relative_to(root).as_posix())
    for key in sorted(set(required)):
        path = root / key
        if path.resolve() != path or not path.is_file():
            raise ValueError('Expected ordinary local source: ' + str(path))
        files[key] = path.read_bytes()
    version = files['VERSION'].decode().strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError(f'Invalid {name} VERSION')
    if name == 'odin-fuzz':
        chain = json.loads(files['toolchain.lock.json'])
        if (not isinstance(chain, dict) or not isinstance(chain.get('odin'), dict)
                or chain['odin'].get('commit') != LOCK['odin']['revision']):
            raise ValueError('Local odin-fuzz requires a different Odin compiler')
    digest = hashlib.sha256()
    for key, data in files.items():
        digest.update(key.encode() + b'\0' + hashlib.sha256(data).digest())
    return {'version': version, 'revision': 'local-' + digest.hexdigest()}, files


def select_inputs(paths):
    inputs = {}
    for name, value in paths.items():
        path = Path(value).resolve(strict=True)
        if path.is_dir():
            identity, files = checkout(name, path)
            inputs[name] = identity, files
        else:
            identity = LINT if name == 'odin-lint' else FUZZ
            download(archive(identity), local=path)
        print(f"{name} local {identity['version']} {identity['revision']} {path}", file=sys.stderr)
    if paths:
        os.environ['ODIN_UI_LOCAL'] = json.dumps(paths)
    return inputs


def materialize(root, files):
    for key, data in files.items():
        path = root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if key == 'odin-fuzz':
            path.chmod(0o755)


def download(pin, local=None):
    # Cache only verified bytes. A failed setup can reuse every completed download.
    alg, expected = checksum(pin)
    target = VENDOR / 'archive' / expected.hex()
    if local and not verified_file(local, alg, expected):
        raise ValueError('Local archive does not match the published pin: ' + str(local))
    if verified_file(target, alg, expected):
        return target
    if not local and os.environ.get('ODIN_UI_OFFLINE') == '1':
        raise ValueError('Missing or corrupt offline input: ' + pin['url'])
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / 'download'
        if local:
            shutil.copyfile(local, path)
        else:
            print('Fetching', pin['url'], flush=True)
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


def native(stage, odin, threads, lint, files):
    src = stage.parent / 'lint'
    if files:
        materialize(src, files)
    else:
        fetch(archive(lint), src)
    packages = 'src,effects,functions,state,test'
    run(odin, 'check', 'src', *threads, *VET, '-vet-packages:' + packages,
        '-strict-style-packages:' + packages, cwd=src)
    run(odin, 'check', 'src', *threads, *VET, '-vet-unused-procedures',
        '-vet-packages:src,effects,state', cwd=src)
    binary = stage / 'odin-lint'
    linker = ['-linker:default'] if SYSTEM == 'aarch64-darwin' else []
    run(odin, 'build', 'src', '-debug', '-o:speed', *threads, *linker,
        '-define:ODIN_LINT_REVISION=' + lint['revision'], '-out:' + str(binary), cwd=src)
    shutil.copyfile(src / 'LICENSE', stage / 'odin-lint-LICENSE')
    check_version(binary, lint)


def check_version(binary, lint):
    identity = subprocess.check_output([binary, '--version'], text=True)
    if identity.strip() != f"odin-lint {lint['version']} ({lint['revision']})":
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


def activate(odin, inputs, threads=(), setup=False):
    lint, files = inputs.get('odin-lint', (LINT, None))
    tools = location('native', LOCK['odin'], lint)
    linter = tools / 'odin-lint'
    if setup or files:
        install(tools, native, odin, threads, lint, files)
        check_version(linter, lint)
    if not all(p.is_file() for p in (NODE, linter)):
        raise ValueError('Run ./tool/dev setup first (also after changing tool pins)')
    lib = odin.parent / 'vendor/raylib' / ('macos' if sys.platform == 'darwin' else 'linux')
    os.environ.update(PROJECT_ROOT=str(ROOT), ODIN_UI_TOOLS=str(tools),
                      NODE=str(NODE), ODIN_LINT_BIN=str(linter),
                      RAYLIB_LIB_DIR=str(lib), LIBRARY_PATH=str(lib),
                      PATH=os.pathsep.join(map(str, (NODE.parent, tools, ROOT / 'tool', os.environ['PATH']))))
    if WEB.is_dir():
        web_environment(WEB, frozen=True)


def verify_fuzz_source(root, pin, snapshot=None):
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Missing or invalid odin-fuzz input; run ./tool/dev setup --fuzz')
    files = set()
    for path in root.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected link in odin-fuzz source')
        if not path.is_dir():
            files.add(path)
    if snapshot:
        if files != {root / key for key in snapshot} or any(
                not (root / key).is_file() or (root / key).read_bytes() != data for key, data in snapshot.items()):
            raise ValueError('Missing or changed local odin-fuzz snapshot')
        return
    alg, expected = checksum(pin)
    cached = VENDOR / 'archive' / expected.hex()
    if not verified_file(cached, alg, expected):
        raise ValueError('Missing or invalid odin-fuzz archive; run ./tool/dev setup --fuzz')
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


def fuzz_profile(inputs, setup=False):
    if SYSTEM != 'aarch64-darwin':
        raise ValueError('The optional fuzz profile requires Apple Silicon macOS')
    fuzz, files = inputs.get('odin-fuzz', (FUZZ, None))
    root = location('odin-fuzz', fuzz)
    pin = None if files else archive(fuzz)
    if files:
        install(root, materialize, files)
    elif setup:
        install(root, lambda stage: fetch(pin, stage))
    verify_fuzz_source(root, pin, files)
    os.environ.update(ODIN_FUZZ_BIN=str(root / 'odin-fuzz'), ODIN_FUZZ_REVISION=fuzz['revision'],
                      ODIN_FUZZ_LLVM_BIN=LLVM_BIN, ODIN_FUZZ_LLD_BIN=LLD_BIN,
                      ODIN_FUZZ_SCANNER_CACHE=str(location('scanner', fuzz, LOCK['odin'])),
                      PATH=os.pathsep.join((LLVM_BIN, LLD_BIN, os.environ['PATH'])))
    return fuzz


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


def browser_root():
    if SYSTEM != 'aarch64-darwin':
        raise ValueError('Install Chromium from your Linux package manager')
    # Do not follow a redirected HOME or symlinks back into a protected folder.
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    key = location('web-smoke', LOCK['playwright']['archives']['headless'], LOCK['node'])
    root = home / 'Library/Application Support/odin-ui' / key.name
    if root.resolve() != root:
        raise ValueError('Expected a non-symlinked browser installation: ' + str(root))
    return root


def setup_browser():
    root = browser_root()
    if root.is_dir():
        return
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        stage = Path(tmp) / 'stage'
        fetch(LOCK['playwright']['archives']['headless'], stage)
        shutil.copy2(NODE, stage / 'node')
        stage.rename(root)


def signed_browser_available(shell):
    if not shell.is_absolute() or shell.name != 'chrome-headless-shell':
        return False
    receipt = shell.with_name('receipt.json')
    try:
        for path in (receipt, shell):
            if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
                return False
        if not os.access(shell, os.X_OK):
            return False
        data = json.loads(receipt.read_text(encoding='utf-8'))
        return (isinstance(data, dict) and isinstance(data.get('version'), str) and
                re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', data['version']) is not None and
                all(isinstance(data.get(key), str) and re.fullmatch('[0-9a-f]{64}', data[key])
                    for key in ('archiveSha256', 'sourceSha256', 'signedSha256')) and
                verified_file(shell, 'sha256', bytes.fromhex(data['signedSha256'])))
    except (OSError, ValueError, RuntimeError):
        return False


def web_smoke(web):
    args = []
    if SYSTEM == 'aarch64-darwin':
        root = browser_root()
        node = root / 'node'
        tools = [node]
        override = os.environ.get('PROJECT_CHROME_HEADLESS_SHELL')
        if override is not None:
            shell = Path(override)
            if not signed_browser_available(shell):
                raise ValueError('PROJECT_CHROME_HEADLESS_SHELL requires an absolute path to a verified '
                                 'chrome-headless-shell with an adjacent receipt.json')
            args = ['--signed-shell', str(shell)]
        else:
            tools.append(root / 'chrome-headless-shell-mac-arm64/chrome-headless-shell')
        for tool in tools:
            if tool.resolve() != tool or not tool.is_file() or not os.access(tool, os.X_OK):
                raise ValueError('Run ./tool/dev setup --web --browser first')
    else:
        node = NODE
    # Neither the runner nor its child needs access to the checkout, user
    # profile, desktop session, or any inherited browser/Node configuration.
    with tempfile.TemporaryDirectory(prefix='odin-ui-web-', dir='/tmp') as tmp:
        work = Path(tmp).resolve()
        shutil.copyfile(ROOT / 'script/check-web.mjs', work / 'check-web.mjs')
        for name in ('index.html', 'odin.js', 'showcase.js', 'showcase.wasm'):
            shutil.copyfile(web / name, work / name)
        run(node, 'check-web.mjs', *args, cwd=work,
            env={'HOME': str(work), 'TMPDIR': str(work), 'PATH': '/usr/bin:/bin'})


def main():
    verify_pins()
    args = sys.argv[1:]
    paths = local_paths(args)
    if args == ['--verify']:
        pins.require_published(paths)
        return
    if not SYSTEM:
        raise ValueError('Supported hosts: Apple Silicon macOS and x86-64 Linux')
    lint_threads = os.environ.get('ODIN_LINT_THREAD_COUNT')
    base_environment()
    inputs = select_inputs(paths)
    if len(args) == 2 and args[0] == '--web-smoke':
        web_smoke(Path(args[1]))
        return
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
        lint_threads = options.thread_count or lint_threads
        if options.offline:
            os.environ['ODIN_UI_OFFLINE'] = '1'
    else:
        options = None
    if lint_threads is not None and not re.fullmatch('[1-9][0-9]*', str(lint_threads)):
        raise ValueError('ODIN_LINT_THREAD_COUNT must be a positive integer')
    threads = [f'-thread-count:{lint_threads}'] if lint_threads else []
    odin = compiler(setup=options is not None)
    if options:
        install(NODE_ROOT, lambda stage: fetch(LOCK['node']['archives'][SYSTEM], stage))
    activate(odin, inputs, threads, setup=options is not None)
    if options:
        if options.web:
            install(WEB, web)
        if options.browser:
            setup_browser()
        if options.fuzz:
            fuzz_profile(inputs, setup=True)
        return
    if args[:2] == ['--profile', 'fuzz']:
        fuzz_profile(inputs)
        args = args[2:]
    if not args:
        args = [os.environ.get('SHELL') or '/bin/sh']
    os.execvpe(args[0], args, os.environ)


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit('Odin UI setup: ' + str(error))
