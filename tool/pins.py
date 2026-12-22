"""Shared dependency checks. Reading declarations never provisions tools."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re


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


def local_paths(args, root):
    config = root / '.local/deps.json'
    paths = {}
    if config.is_symlink() or (config.exists() and not config.is_file()):
        raise ValueError('Expected an ordinary file: ' + str(config))
    if config.exists():
        paths = json.loads(config.read_text())
        if not isinstance(paths, dict):
            raise ValueError('Expected a name-to-path object in .local/deps.json')
    # Carry explicit choices across tool/dev reentry, including the fuzz driver.
    if os.environ.get('PROJECT_ROOT') == str(root) and 'ODIN_UI_LOCAL' in os.environ:
        inherited = json.loads(os.environ['ODIN_UI_LOCAL'])
        if not isinstance(inherited, dict):
            raise ValueError('Invalid inherited local dependency selection')
        paths.update(inherited)
    while args[:1] == ['--local']:
        name, _, value = args[1].partition('=') if len(args) > 1 else ('', '', '')
        if not name or not value:
            raise ValueError('Expected --local NAME=PATH before the command')
        paths[name] = str(Path(value).absolute())
        del args[:2]
    for name, value in paths.items():
        if name not in ('odin-lint', 'odin-fuzz') or not isinstance(value, str) or not value.strip():
            raise ValueError(f'Invalid local dependency: {name} (expected odin-lint or odin-fuzz and a path)')
        paths[name] = str(root / value)
    return paths


def require_published(paths):
    if paths:
        raise ValueError('Verification requires published pins. Remove local overrides and exit local shells.')


def read_locks(read):
    return tuple(json.loads(read(name)) for name in ('tool/native.lock.json', 'odin-lint.lock.json', 'odin-fuzz.lock.json'))


def formula_revision(value):
    if type(value) is not int or value < 0:
        raise ValueError('Expected a nonnegative integer Homebrew revision')
    return value


def verify(native, lint, fuzz, bootstrap):
    odin = native['odin']
    if hashlib.sha256(bootstrap).hexdigest() != odin['bootstrap_sha256']:
        raise ValueError('Missing or changed tool/odin-path')
    if not re.fullmatch(r'dev-[0-9]{4}-[0-9]{2}[a-z]?', odin['version']):
        raise ValueError('Invalid Odin release')
    if not re.fullmatch('[0-9a-f]{40}', odin['revision']) or odin['revision'].encode() not in bootstrap:
        raise ValueError('Odin revision does not match tool/odin-path')
    version = r'[0-9]+(?:\.[0-9]+){2}'
    for name in ('llvm', 'lld'):
        if not re.fullmatch(version, odin[name]) or odin[name].encode() not in bootstrap:
            raise ValueError(f'{name} version does not match tool/odin-path')
        if 'homebrew_revisions' in native:
            formula_revision(native['homebrew_revisions'][name])
    for name, lock in [('odin-lint', lint), ('odin-fuzz', fuzz)]:
        if lock['repository'] != 'IgneousRed/' + name:
            raise ValueError('Unexpected upstream for ' + name)
        if not re.fullmatch(version, lock['version']):
            raise ValueError('Invalid version for ' + name)
        if not re.fullmatch('[0-9a-f]{64}', archive(lock)['hash']):
            raise ValueError('Invalid archive SHA-256 for ' + name)

    def validate(value):
        if isinstance(value, dict):
            if 'url' in value or 'hash' in value:
                if not re.fullmatch(r'https://[^/\s]+/\S+', value['url']):
                    raise ValueError('Expected an HTTPS download URL')
                checksum(value)
            for item in value.values():
                validate(item)

    def artifact(pin, expected):
        if expected not in pin['url']:
            raise ValueError('Expected a versioned HTTPS URL for ' + expected)

    validate(native)
    artifact(odin['archives']['x86_64-linux'], '/' + odin['version'] + '/')
    node, sdk, browsers = native['node'], native['emscripten'], native['playwright']
    for name in ('node', 'emscripten', 'playwright', 'raylib'):
        pattern = r'[0-9]+(?:\.[0-9]+){1,2}' if name == 'raylib' else version
        if not re.fullmatch(pattern, native[name]['version']):
            raise ValueError('Invalid version for ' + name)
    for key in ('release', 'llvmRevision', 'binaryenRevision'):
        if not re.fullmatch('[0-9a-f]{40}', sdk[key]):
            raise ValueError('Expected full Emscripten ' + key)
    for host in ('aarch64-darwin', 'x86_64-linux'):
        artifact(node['archives'][host], 'v' + node['version'] + '/')
        artifact(sdk['archives'][host], sdk['release'])
    for name in ('llvm', 'binaryen'):
        artifact(sdk['licenses'][name], sdk[name + 'Revision'])
    artifact(native['raylib'], '/tar.gz/')
    if not re.fullmatch('[0-9a-f]{40}', native['raylib']['url'].rsplit('/', 1)[-1]):
        raise ValueError('Expected a full raylib revision')
    for name in ('playwright', 'core'):
        artifact(browsers['npm'][name], '-' + browsers['version'] + '.tgz')
    for key in ('chromiumRevision', 'webkitRevision', 'webkitDarwinRelease'):
        if not re.fullmatch('[0-9]+', browsers[key]):
            raise ValueError('Invalid browser pin: ' + key)
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', browsers['chromiumVersion']):
        raise ValueError('Invalid Chromium version')
    for name in ('chromium', 'headless'):
        artifact(browsers['archives'][name], '/' + browsers['chromiumVersion'] + '/')
    artifact(browsers['archives']['webkit'], f"/{browsers['webkitRevision']}/webkit-mac-{browsers['webkitDarwinRelease']}-")
    artifact(browsers['archives']['ffmpeg'], '/ffmpeg/')
