"""Offline packaging, verified GitHub delivery and conservative local retention.

Python standard library only. Runtime application code never imports this module.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = 'development/rust'
LICENSES = 'development/licenses'
EVIDENCE = ROOT / 'verification/version-management'
SHANGHAI = timezone(timedelta(hours=8))


def stamp():
    return datetime.now(SHANGHAI).isoformat(timespec='seconds')


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def run(args, cwd=ROOT, env=None, binary=False, timeout=180, input_data=None):
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=env, input=input_data,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if result.returncode:
        # Never echo credentials, environment or full command lines.
        error = result.stderr.decode('utf-8', errors='replace').strip()
        raise RuntimeError(f'{Path(str(args[0])).name} failed ({result.returncode}): {error}')
    return result.stdout if binary else result.stdout.decode('utf-8', errors='strict').strip()


def git(*args, cwd=ROOT, binary=False):
    return run(['git', *args], cwd=cwd, binary=binary)


def version_key(version):
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError(f'Invalid version: {version}')
    return tuple(int(part) for part in version.split('.'))


def catalog():
    return read_json(ROOT / 'docs/versions.json')['versions']


def entry_for(version):
    version_key(version)
    return next(e for e in catalog() if e['version'] == version)


def verify_source(entry, repo=ROOT):
    tag = f'v{entry["version"]}'
    commit = git('rev-parse', f'{tag}^{{commit}}', cwd=repo)
    if commit != entry['git_commit']:
        raise RuntimeError(f'Tag commit mismatch: {tag}')
    source_dir = entry.get('source_path', 'source')
    actual = set(git('ls-tree', '-r', '--name-only', tag, source_dir, cwd=repo).splitlines())
    expected = {source_dir + '/' + name for name in entry['source_sha256']}
    if actual != expected:
        raise RuntimeError(f'Source file set mismatch: {tag}')
    for name, expected_hash in entry['source_sha256'].items():
        contents = git('show', f'{tag}:{source_dir}/{name}', cwd=repo, binary=True)
        if hashlib.sha256(contents).hexdigest() != expected_hash:
            raise RuntimeError(f'Source hash mismatch: {tag}/{name}')
    return commit


def safe_child(path, boundary):
    """Reject traversal, reparse points and junctions before any recursive action."""
    path, boundary = Path(path).absolute(), Path(boundary).absolute()
    if path == boundary or boundary not in path.parents:
        raise ValueError(f'Path is outside allowed boundary: {path}')
    for part in (path, *path.parents):
        if part.exists() and (part.is_symlink() or getattr(part.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError(f'Reparse point is not allowed: {part}')
    if boundary.resolve() not in path.resolve().parents:
        raise ValueError(f'Resolved path escaped boundary: {path}')
    return path


def tree_hashes(path):
    path = Path(path)
    for current, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            safe_child(Path(current) / name, path)
    return {p.relative_to(path).as_posix(): sha(p) for p in sorted(path.rglob('*')) if p.is_file()}


def inspect_package(archive, entry):
    """Validate the entire ZIP payload, not just its outer digest."""
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        if len(set(names)) != len(names):
            raise RuntimeError('Duplicate archive members')
        for name in names:
            parts = name.split('/')
            if name.startswith('/') or '\\' in name or ':' in name or '..' in parts:
                raise RuntimeError('Unsafe archive member')
            if name.endswith('/'):
                raise RuntimeError('Unexpected directory entry')
            if parts[-1].lower() in {'config.json', 'state.json', 'error.log'} or name.startswith(('source/', 'development/', 'verification/')):
                raise RuntimeError('Private data or source snapshot in binary package')
        sums = {}
        for line in zf.read('SHA256SUMS.txt').decode('utf-8').splitlines():
            digest, name = line.split('  ', 1)
            if name in sums or not re.fullmatch('[0-9a-f]{64}', digest):
                raise RuntimeError('Invalid checksum manifest')
            sums[name] = digest
        if set(sums) != set(names) - {'SHA256SUMS.txt'}:
            raise RuntimeError('Package manifest file set mismatch')
        for name, digest in sums.items():
            if hashlib.sha256(zf.read(name)).hexdigest() != digest:
                raise RuntimeError(f'Package hash mismatch: {name}')
        manifest = json.loads(zf.read('release-manifest.json'))
        for key in ('version', 'git_commit', 'exe_sha256', 'source_sha256'):
            if manifest[key] != entry[key]:
                raise RuntimeError(f'Package metadata mismatch: {key}')
        if sums['SleepGate.exe'] != entry['exe_sha256']:
            raise RuntimeError('Original executable was replaced')
        for name in ('README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.txt'):
            if sums.get(name) != entry['source_sha256'][name]:
                raise RuntimeError(f'Original documentation was replaced: {name}')
        return manifest


def diagnose_package(archive, entry):
    inspect_package(archive, entry)
    with tempfile.TemporaryDirectory(prefix='sleepgate-diagnose-') as td:
        work = Path(td)
        with zipfile.ZipFile(archive) as zf:
            (work / 'SleepGate.exe').write_bytes(zf.read('SleepGate.exe'))
        report_path = work / 'isolated/diagnose.json'
        report_path.parent.mkdir()
        run([work / 'SleepGate.exe', '--diagnose', report_path], cwd=work, timeout=120)
        report = read_json(report_path)
        if not report['passed'] or report['version'] != entry['version']:
            raise RuntimeError('Isolated executable self-check failed')
        return {'passed': True, 'checks': len(report['checks']), 'version': report['version']}


def package(version, exe_path=None):
    entry = entry_for(version)
    verify_source(entry)
    destination = ROOT / 'releases' / f'v{version}'
    archive = destination / f'SleepGate-v{version}-windows.zip'
    if archive.exists() and exe_path is None:
        inspect_package(archive, entry)
        previous_path = EVIDENCE / 'packages' / f'v{version}.json'
        if previous_path.exists() and sha(archive) != read_json(previous_path)['zip_sha256']:
            raise RuntimeError('Existing archive differs from recorded package')
        sidecar = archive.with_suffix('.zip.sha256')
        if not sidecar.is_file() or sidecar.read_text(encoding='utf-8') != f'{sha(archive)}  {archive.name}\n':
            raise RuntimeError('Existing archive sidecar differs from package')
        diagnostic = diagnose_package(archive, entry)
        print(f'Existing v{version} verified: self-check {diagnostic["checks"]}/{diagnostic["checks"]}', flush=True)
        return archive
    if exe_path is None:
        exe_path = read_json(EVIDENCE / 'catalog-local.json')['versions'][version]['exe']
    exe_path = Path(exe_path)
    if sha(exe_path) != entry['exe_sha256']:
        raise RuntimeError('Executable differs from validated release')
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sleepgate-package-') as td:
        staging = Path(td)
        shutil.copyfile(exe_path, staging / 'SleepGate.exe')
        for name in ('README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.txt'):
            (staging / name).write_bytes(git('show', f"v{version}:{entry.get('source_path', 'source')}/{name}", binary=True))
        # Copy only committed license texts, never untracked files in a local directory.
        native = entry.get('source_path') == SOURCE
        license_dir = LICENSES + '/native' if native else LICENSES
        for name in git('ls-tree', '-r', '--name-only', 'HEAD', license_dir).splitlines():
            if not native and name.startswith(LICENSES + '/native/'):
                continue
            target = staging / 'licenses' / Path(name).relative_to(license_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git('show', 'HEAD:' + name, binary=True))
        if version_key(version) < (0, 3, 0):
            (staging / 'licenses/tkTimePicker-MIT.txt').unlink()
        notes = (f'# SleepGate {version}\n\n'
                 + ('Historical release imported from verified original backups.\n\n'
                    if entry.get('historical_import') else 'Validated release.\n\n')
                 + f'Original deployment (Asia/Shanghai): {entry.get("original_deployment_shanghai", "see deployment receipt")}\n\n'
                 + f'Source tag: v{version}\n\nSource commit: {entry["git_commit"]}\n\n'
                 + 'This package contains the original executable, documentation and licenses. '
                   'It contains no user profile or password data.\n')
        if version == '1.3.0':
            notes = ("# SleepGate 1.3.0\n\n"
                     "- 支持凌晨开始锁屏，例如 22:00 截止、次日 00:30 锁屏、08:00 结束。\n"
                     "- 设置新增「关于与更新」，可查看项目说明和更新日志，手动检查、下载并验证正式版。\n"
                     "- 更新前备份旧程序，启动失败自动恢复。计划锁定时不能安装。\n\n"
                     "首次升级请使用 MSI 或 ZIP，保留原安装位置。独立 EXE 和 .sig 用于应用内更新。\n")
        (staging / 'release-notes.md').write_text(notes, encoding='utf-8')
        write_json(staging / 'release-manifest.json', entry)
        sums = '\n'.join(f'{sha(p)}  {p.relative_to(staging).as_posix()}'
                         for p in sorted(staging.rglob('*')) if p.is_file()) + '\n'
        (staging / 'SHA256SUMS.txt').write_text(sums, encoding='utf-8')
        temporary = destination / (archive.name + '.tmp')
        with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(staging.rglob('*')):
                if path.is_file():
                    info = zipfile.ZipInfo(path.relative_to(staging).as_posix(), (2020, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o100644 << 16
                    zf.writestr(info, path.read_bytes())
        if archive.exists() and sha(archive) != sha(temporary):
            temporary.unlink()
            raise RuntimeError('Existing release archive has a conflicting hash')
        temporary.replace(archive)
    sidecar = archive.with_suffix('.zip.sha256')
    sidecar.write_bytes(f'{sha(archive)}  {archive.name}\n'.encode('utf-8'))
    diagnostic = diagnose_package(archive, entry)
    record = {'version': version, 'git_commit': entry['git_commit'], 'exe_sha256': entry['exe_sha256'],
              'zip_sha256': sha(archive), 'archive': archive.name, 'self_check': diagnostic,
              'timestamp_shanghai': stamp()}
    write_json(EVIDENCE / 'packages' / f'v{version}.json', record)
    print(f'Packaged v{version}: self-check {diagnostic["checks"]}/{diagnostic["checks"]}', flush=True)
    return archive


def gh_path():
    executable = shutil.which('gh')
    if executable:
        return executable
    matches = list((ROOT / '.tools').glob('**/gh.exe'))
    if not matches:
        raise RuntimeError('GitHub CLI unavailable; run bootstrap-gh first')
    return str(sorted(matches)[-1])


def gh_env():
    env = dict(os.environ)
    if env.get('GH_TOKEN') or env.get('GITHUB_TOKEN'):
        return env
    # Reuse the user's credential manager without displaying or persisting its token.
    credential_env = dict(env, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    result = subprocess.run(['git', 'credential', 'fill'], input=b'protocol=https\nhost=github.com\n\n',
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=credential_env,
                            cwd=ROOT, timeout=20)
    if result.returncode == 0:
        fields = dict(line.split('=', 1) for line in result.stdout.decode().splitlines() if '=' in line)
        if fields.get('password'):
            env['GH_TOKEN'] = fields['password']
    return env


def gh(*args, env=None):
    return run([gh_path(), *args], env=env if env is not None else gh_env(), timeout=600)


def bootstrap_gh():
    req = urllib.request.Request('https://api.github.com/repos/cli/cli/releases/latest',
                                 headers={'User-Agent': 'SleepGate-maintenance'})
    with urllib.request.urlopen(req, timeout=45) as response:
        release = json.load(response)
    asset = next(a for a in release['assets'] if a['name'].endswith('windows_amd64.zip'))
    checksums = next(a for a in release['assets'] if a['name'].endswith('_checksums.txt'))
    tools = ROOT / '.tools'
    tools.mkdir(exist_ok=True)
    archive = tools / asset['name']
    urllib.request.urlretrieve(asset['browser_download_url'], archive)
    with urllib.request.urlopen(checksums['browser_download_url'], timeout=45) as response:
        lines = response.read().decode().splitlines()
    expected = next(line.split()[0] for line in lines if line.split()[-1] == archive.name)
    if sha(archive) != expected:
        raise RuntimeError('GitHub CLI distribution checksum mismatch')
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            safe_child(tools / name, tools)
        zf.extractall(tools)
    print(gh('--version').splitlines()[0], flush=True)


PUBLIC_REPO = 'Layoomiety-why/sleepgate'


def check_publish_target(repo, details):
    # Public uploads are authorized only for the canonical project and origin.
    if details.get('private') is True:
        return
    url = f'https://github.com/{PUBLIC_REPO}.git'
    if (repo != PUBLIC_REPO or details.get('full_name') != PUBLIC_REPO
            or details.get('visibility') != 'public' or details.get('clone_url') != url
            or git('remote', 'get-url', 'origin') != url):
        raise RuntimeError('Unexpected public release target or origin')


def connect():
    env = gh_env()
    owner = gh('api', 'user', '--jq', '.login', env=env)
    if gh('api', 'user', '--jq', '.type', env=env) != 'User':
        raise RuntimeError('A personal GitHub account is required')
    repo = owner + '/sleepgate'
    result = subprocess.run([gh_path(), 'api', f'repos/{repo}'], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode == 0:
        existing = json.loads(result.stdout)
        # An interrupted run may safely reuse its own, registered repository.
        previous = read_json(EVIDENCE / 'repository.json') if (EVIDENCE / 'repository.json').exists() else {}
        if not existing['private']:
            check_publish_target(repo, existing)
        elif git('ls-remote', existing['clone_url']) and previous.get('repo') != repo:
            raise RuntimeError('Same-name nonempty or public repository exists; refusing to overwrite')
    elif b'404' in result.stderr or b'Not Found' in result.stderr:
        gh('repo', 'create', repo, '--private', '--disable-wiki', '--description',
           'SleepGate source history and verified Windows releases', env=env)
    else:
        raise RuntimeError('Could not inspect the repository; refusing creation on unknown state')
    details = json.loads(gh('api', f'repos/{repo}', env=env))
    check_publish_target(repo, details)
    if details['owner']['login'] != owner:
        raise RuntimeError('Repository owner or visibility mismatch')
    url = details['clone_url']
    remotes = git('remote').splitlines()
    if 'origin' in remotes:
        if git('remote', 'get-url', 'origin') != url:
            raise RuntimeError('Existing origin differs; refusing replacement')
    else:
        git('remote', 'add', 'origin', url)
    write_json(EVIDENCE / 'repository.json', {'repo': repo, 'url': details['html_url'],
                                            'private': details['private'], 'timestamp_shanghai': stamp()})
    print(f'Connected repository: {details["html_url"]}', flush=True)


def verify_remote():
    expected_head = git('rev-parse', 'HEAD')
    if git('status', '--porcelain'):
        raise RuntimeError('Commit changes before remote verification')
    remote_url = git('remote', 'get-url', 'origin')
    with tempfile.TemporaryDirectory(prefix='sleepgate-restore-') as td:
        clone = Path(td) / 'restored'
        git('clone', '--no-checkout', remote_url, clone)
        if git('rev-parse', 'origin/main', cwd=clone) != expected_head:
            raise RuntimeError('Remote main does not match local HEAD')
        results = []
        for entry in catalog():
            commit = verify_source(entry, repo=clone)
            results.append({'version': entry['version'], 'git_commit': commit, 'passed': True})
        audit = audit_history(repo=clone)
    record = {'passed': True, 'timestamp_shanghai': stamp(), 'main_commit': expected_head,
              'versions': results, 'history_audit': audit}
    write_json(EVIDENCE / 'remote-verification.json', record)
    print(f'Remote restore verified: {len(results)} tags and {audit["commits"]} commits', flush=True)


def audit_history(repo=ROOT):
    commits = git('rev-list', '--all', cwd=repo).splitlines()
    forbidden = re.compile(r'(^|/)(config\.json|state\.json|error\.log|source-before|backups|'
                           r'test-data|verification|releases|\.tools|\.venv|\.build-venv|dist|'
                           r'__pycache__)(/|$)|\.(exe|zip|pyc|pem|key|lnk)$', re.I)
    paths = set()
    for commit in commits:
        paths.update(git('ls-tree', '-r', '--name-only', commit, cwd=repo).splitlines())
    bad = sorted(p for p in paths if forbidden.search(p))
    if bad:
        raise RuntimeError('Forbidden files in Git history: ' + ', '.join(bad))
    return {'passed': True, 'commits': len(commits), 'distinct_paths': len(paths)}


def check_release_assets(remote_assets, expected_sizes, complete=False):
    names = {asset['name'] for asset in remote_assets}
    if names - expected_sizes.keys() or (complete and names != expected_sizes.keys()):
        raise RuntimeError('Release asset names do not match the local package')
    for asset in remote_assets:
        if asset.get('size') != expected_sizes[asset['name']]:
            raise RuntimeError(f'Release asset size mismatch: {asset["name"]}')
    return names


def installer_assets(version):
    manifest = ROOT / 'docs/installers.json'
    return read_json(manifest).get(version, {}) if manifest.exists() else {}


def publish(version, repo=None, verify_download=False, add_installer=False):
    entry = entry_for(version)
    verify_source(entry)
    if repo is None:
        repo = read_json(EVIDENCE / 'repository.json')['repo']
    env = gh_env()
    details = json.loads(gh('api', f'repos/{repo}', env=env))
    check_publish_target(repo, details)
    tag = 'v' + version
    remote_commit = git('ls-remote', details['clone_url'], f'refs/tags/{tag}^{{}}').split()
    if not remote_commit or remote_commit[0] != entry['git_commit']:
        raise RuntimeError('Push the exact annotated tag before publishing')
    folder = ROOT / 'releases' / tag
    archive = folder / f'SleepGate-{tag}-windows.zip'
    if not archive.exists():
        archive = package(version)
    inspect_package(archive, entry)
    sidecar = archive.with_suffix('.zip.sha256')
    expected_sidecar = f'{sha(archive)}  {archive.name}\n'.encode('utf-8')
    if not sidecar.exists() or sidecar.read_bytes() != expected_sidecar:
        raise RuntimeError('Archive sidecar hash mismatch')
    diagnostic = diagnose_package(archive, entry)
    assets = (archive, sidecar)
    if version_key(version) >= (1, 3, 0):
        from sign_update import signed_assets
        with zipfile.ZipFile(archive) as zf:
            assets += signed_assets(folder, tag, zf.read('SleepGate.exe'))
    expected_sizes = {asset.name: asset.stat().st_size for asset in assets}
    extras = installer_assets(version)
    if add_installer and not extras:
        raise RuntimeError('No verified installer registered for this release')
    for name, spec in extras.items():
        if name not in (f'SleepGate-{tag}-windows-x64.msi', f'SleepGate-{tag}-windows-x64.msi.sha256'):
            raise RuntimeError('Unexpected installer name')
        expected_sizes[name] = spec['size']
    view_args = ['release', 'view', tag, '--repo', repo, '--json', 'isDraft,assets,url']
    result = subprocess.run([gh_path(), *view_args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        if b'not found' not in result.stderr.lower() and b'404' not in result.stderr:
            raise RuntimeError('Release state is unknown; refusing duplicate creation')
        with tempfile.TemporaryDirectory(prefix='sleepgate-notes-') as td:
            notes = Path(td) / 'notes.md'
            with zipfile.ZipFile(archive) as zf:
                notes.write_bytes(zf.read('release-notes.md'))
            gh('release', 'create', tag, '--repo', repo, '--verify-tag', '--draft',
               '--title', f'SleepGate {version}', '--notes-file', notes, env=env)
        state = json.loads(gh(*view_args, env=env))
    else:
        state = json.loads(result.stdout)
    names = check_release_assets(state['assets'], expected_sizes)
    for asset in assets:
        if asset.name not in names:
            if not state['isDraft']:
                raise RuntimeError('Published release is incomplete; refusing asset replacement')
            gh('release', 'upload', tag, asset, '--repo', repo, env=env)
    missing = extras.keys() - names
    if missing:
        if not add_installer or state['isDraft'] or repo != PUBLIC_REPO:
            raise RuntimeError('Missing MSI assets require explicit publication to the canonical release')
        paths = [EVIDENCE / 'installers' / name for name in sorted(missing)]
        for path in paths:
            if path.stat().st_size != extras[path.name]['size'] or sha(path) != extras[path.name]['sha256']:
                raise RuntimeError('Installer checksum mismatch')
        gh('release', 'upload', tag, *paths, '--repo', repo, env=env)
    uploaded = json.loads(gh(*view_args, env=env))
    check_release_assets(uploaded['assets'], expected_sizes, complete=True)
    if version_key(version) >= (1, 3, 0):
        digests = {a['name']: a.get('digest') for a in uploaded['assets']}
        for path in assets:
            if digests[path.name] != 'sha256:' + sha(path):
                raise RuntimeError('Published file checksum mismatch')
    if verify_download:
        with tempfile.TemporaryDirectory(prefix='sleepgate-download-') as td:
            downloaded = Path(td)
            for asset in assets:
                gh('release', 'download', tag, '--repo', repo, '--pattern', asset.name,
                   '--dir', downloaded, env=env)
                if sha(downloaded / asset.name) != sha(asset):
                    raise RuntimeError(f'Uploaded asset download mismatch: {asset.name}')
            diagnostic = diagnose_package(downloaded / archive.name, entry)
    latest = version == max((e['version'] for e in catalog()), key=version_key)
    if state['isDraft']:
        gh('release', 'edit', tag, '--repo', repo, '--draft=false',
           '--latest=' + str(latest).lower(), env=env)
    final = json.loads(gh(*view_args, env=env))
    if final['isDraft']:
        raise RuntimeError('Release publication did not complete')
    check_release_assets(final['assets'], expected_sizes, complete=True)
    for asset in final['assets']:
        name = asset['name']
        if name in extras and asset.get('digest') != 'sha256:' + extras[name]['sha256']:
            raise RuntimeError('Published installer checksum mismatch')
    record = {'version': version, 'git_commit': entry['git_commit'], 'exe_sha256': entry['exe_sha256'],
              'zip_sha256': sha(archive), 'asset_names': sorted(expected_sizes), 'url': final['url'],
              'remote_assets_verified': True, 'remote_download_verified': verify_download,
              'published': True, 'self_check': diagnostic,
              'self_check_source': 'downloaded_package' if verify_download else 'local_package',
              'timestamp_shanghai': stamp()}
    write_json(EVIDENCE / 'published' / f'{tag}.json', record)
    print(f'Published; assets verified' + (' and download verified' if verify_download else '')
          + f': {final["url"]}', flush=True)


def release_receipts():
    return {p.stem[1:]: read_json(p) for p in (EVIDENCE / 'published').glob('v*.json')}


def accept_installation(deployment_path):
    """Bind an accepted deployment receipt to files currently on disk; never start the app."""
    deployment_path = Path(deployment_path).absolute()
    deployment = read_json(deployment_path)
    if not deployment.get('passed') or not deployment.get('deployed'):
        raise RuntimeError('A passed, deployed final-integrity receipt is required')
    entry = entry_for(deployment['version'])
    local_path = EVIDENCE / 'catalog-local.json'
    local = read_json(local_path)
    installation = Path(local['installation'])
    if sha(installation / 'SleepGate.exe') != entry['exe_sha256']:
        raise RuntimeError('Installed executable does not match accepted version')
    for name, digest in entry['source_sha256'].items():
        if sha(installation / 'source' / name) != digest:
            raise RuntimeError('Installed source does not match accepted version')
    write_json(EVIDENCE / 'installation-acceptance.json',
               {'passed': True, 'version': entry['version'], 'exe_sha256': entry['exe_sha256'],
                'source_files_verified': len(entry['source_sha256']),
                'deployment_receipt_sha256': sha(deployment_path), 'timestamp_shanghai': stamp()})
    registered = {item['path'] for item in local['cleanup_registry']}
    candidates = [('backup', p) for p in (installation / 'backups').iterdir() if p.is_dir()]
    candidates += [('source_snapshot', p) for p in (ROOT / 'verification').glob('*/source-before')]
    for kind, path in candidates:
        if str(path) in registered:
            continue
        boundary = installation / 'backups' if kind == 'backup' else ROOT / 'verification'
        safe_child(path, boundary)
        files = tree_hashes(path)
        for candidate in catalog():
            expected = candidate['source_sha256']
            if kind == 'source_snapshot':
                matched = files == expected
            else:
                allowed = {'SleepGate.exe', 'README.md', 'SHA256SUMS.txt', 'LICENSE',
                           'THIRD_PARTY_NOTICES.txt', 'licenses/tkTimePicker-MIT.txt',
                           '\u754c\u9762\u9884\u89c8.png', '\u9501\u5c4f\u9884\u89c8.png',
                           '\u5b89\u88c5\u4e0e\u66f4\u65b0\u8bf4\u660e.md', '\u5f00\u59cb\u4f7f\u7528.txt'}
                allowed.update('source/' + name for name in expected)
                matched = (set(files) <= allowed and files.get('SleepGate.exe') == candidate['exe_sha256']
                           and all(files.get('source/' + name) == digest for name, digest in expected.items()))
            if matched:
                local['cleanup_registry'].append({'kind': kind, 'path': str(path),
                                                  'version': candidate['version'], 'files': files})
                break
    write_json(local_path, local)
    print(f'Accepted installed {entry["version"]}; executable and source hashes verified', flush=True)


def check_gates(entries, receipts, remote, installed_hash, deployment):
    if not remote.get('passed'):
        raise RuntimeError('Remote restore verification is missing or failed')
    restored = {e['version']: e for e in remote.get('versions', [])}
    for entry in entries:
        version = entry['version']
        restored_entry = restored.get(version, {})
        record = receipts.get(version, {})
        if not restored_entry.get('passed') or restored_entry.get('git_commit') != entry['git_commit']:
            raise RuntimeError(f'Tag restore not verified: {version}')
        if not record.get('published') or not (record.get('remote_assets_verified') or record.get('remote_download_verified')):
            raise RuntimeError(f'Release publication not verified: {version}')
        for field in ('git_commit', 'exe_sha256'):
            if record.get(field) != entry[field]:
                raise RuntimeError(f'Release evidence mismatch: {version}/{field}')
        if not record.get('self_check', {}).get('passed'):
            raise RuntimeError(f'Package self-check missing: {version}')
    current = next((e for e in entries if e['exe_sha256'] == installed_hash), None)
    if current is None or deployment.get('version') != current['version'] or not deployment.get('passed'):
        raise RuntimeError('Installed version has no matching deployment acceptance')
    if deployment.get('exe_sha256') != installed_hash:
        raise RuntimeError('Installed executable changed after acceptance')
    return current['version']


def retention_plan(entries, registry, receipts, current, install, project, milestones=()):
    older = sorted((e['version'] for e in entries if version_key(e['version']) < version_key(current)),
                   key=version_key, reverse=True)
    rollback = older[:2]
    keep_packages = {current, *rollback, *milestones}
    keep_packages.update(e['version'] for e in entries if version_key(e['version'])[2] == 0)
    actions, preserved = [], []
    backup_boundary = Path(install) / 'backups'
    selected = set()
    # Prefer newest matching backup per retained old version, never directory name as version evidence.
    for item in sorted(registry, key=lambda r: r['path'], reverse=True):
        path = Path(item['path'])
        if not path.exists():
            continue
        kind, version = item['kind'], item['version']
        boundary = backup_boundary if kind == 'backup' else Path(project) / 'verification'
        safe_child(path, boundary)
        if kind not in {'backup', 'source_snapshot'} or version not in receipts:
            raise RuntimeError('Unregistered cleanup kind or version')
        if kind == 'backup' and path.parent != backup_boundary:
            raise ValueError('Backup must be a direct child of the backup directory')
        if kind == 'source_snapshot' and (path.name != 'source-before' or path.parent.parent != boundary):
            raise ValueError('Invalid source snapshot directory')
        actual = tree_hashes(path)
        if actual != item['files']:
            preserved.append({'path': str(path), 'reason': 'Contents changed or unknown files present'})
            continue
        if kind == 'backup' and version in rollback and version not in selected:
            selected.add(version)
            preserved.append({'path': str(path), 'version': version, 'reason': 'Recent rollback version'})
        else:
            actions.append({'path': str(path), 'version': version, 'kind': kind, 'files': actual})
    if set(rollback) != selected:
        raise RuntimeError('Two distinct, complete rollback versions must exist before cleanup')
    registered = {str(Path(item['path'])) for item in registry}
    if backup_boundary.exists():
        for path in sorted(backup_boundary.iterdir()):
            if str(path) not in registered:
                preserved.append({'path': str(path), 'reason': 'Unrecognized historical backup'})
    release_boundary = Path(project) / 'releases'
    if release_boundary.exists():
        for path in sorted(release_boundary.iterdir()):
            version = path.name[1:] if path.name.startswith('v') else ''
            if version not in receipts or version in keep_packages or not path.is_dir():
                preserved.append({'path': str(path), 'reason': 'Retained package or unknown local data'})
                continue
            safe_child(path, release_boundary)
            archive = path / f'SleepGate-v{version}-windows.zip'
            sidecar = archive.with_suffix('.zip.sha256')
            files = tree_hashes(path)
            if set(files) != {archive.name, sidecar.name} or sha(archive) != receipts[version]['zip_sha256']:
                preserved.append({'path': str(path), 'reason': 'Package contents changed or unknown files present'})
                continue
            if sidecar.read_text(encoding='utf-8') != f'{sha(archive)}  {archive.name}\n':
                preserved.append({'path': str(path), 'reason': 'Package checksum sidecar mismatch'})
                continue
            actions.append({'path': str(path), 'version': version, 'kind': 'package', 'files': files})
    return {'current_version': current, 'rollback_versions': rollback,
            'retained_package_versions': sorted(keep_packages, key=version_key),
            'delete': actions, 'preserve': preserved}


def apply_retention(plan, install, project):
    # Validate ALL candidates before the first deletion, then recheck each candidate immediately.
    boundaries = {'backup': Path(install) / 'backups', 'source_snapshot': Path(project) / 'verification',
                  'package': Path(project) / 'releases'}
    for item in plan['delete']:
        path = safe_child(item['path'], boundaries[item['kind']])
        if tree_hashes(path) != item['files']:
            raise RuntimeError('Cleanup candidate changed after preview')
    removed = []
    for item in plan['delete']:
        path = safe_child(item['path'], boundaries[item['kind']])
        if tree_hashes(path) != item['files']:
            raise RuntimeError('Cleanup candidate changed before deletion')
        shutil.rmtree(path)
        removed.append({'path': str(path), 'version': item['version'], 'kind': item['kind']})
        # Retain a receipt even if a later filesystem operation fails.
        write_json(Path(project) / 'verification/version-management/cleanup-progress.json',
                   {'timestamp_shanghai': stamp(), 'removed': removed})
    return removed


def retention(apply=False, milestones=()):
    local = read_json(EVIDENCE / 'catalog-local.json')
    install = Path(local['installation'])
    entries, receipts = catalog(), release_receipts()
    acceptance = read_json(EVIDENCE / 'installation-acceptance.json')
    current = check_gates(entries, receipts, read_json(EVIDENCE / 'remote-verification.json'),
                          sha(install / 'SleepGate.exe'), acceptance)
    for entry in entries:
        verify_source(entry)
    # The remote must still point at the validated tags, and main must be synchronized.
    remote_refs = dict(line.split()[::-1] for line in git('ls-remote', 'origin').splitlines())
    if remote_refs.get('refs/heads/main') != git('rev-parse', 'HEAD') or git('status', '--porcelain'):
        raise RuntimeError('Push a clean local main before cleanup')
    for entry in entries:
        if remote_refs.get(f'refs/tags/v{entry["version"]}^{{}}') != entry['git_commit']:
            raise RuntimeError('Remote release tag changed')
    milestone_path = EVIDENCE / 'milestones.json'
    saved = read_json(milestone_path)['versions'] if milestone_path.exists() else []
    milestones = sorted(set(saved) | set(milestones), key=version_key)
    if set(milestones) - {e['version'] for e in entries}:
        raise ValueError('Explicit milestones must be registered and verified versions')
    plan = retention_plan(entries, local['cleanup_registry'], receipts, current, install, ROOT, milestones)
    plan['timestamp_shanghai'] = stamp()
    write_json(EVIDENCE / 'retention-preview.json', plan)
    print(f'Current {current}; rollback {", ".join(plan["rollback_versions"])}; '
          f'{len(plan["delete"])} directories eligible for cleanup', flush=True)
    if apply:
        removed = apply_retention(plan, install, ROOT)
        write_json(milestone_path, {'versions': milestones})
        write_json(EVIDENCE / 'retention-applied.json', {'passed': True, 'timestamp_shanghai': stamp(),
                   'current_version': current, 'rollback_versions': plan['rollback_versions'],
                   'retained_package_versions': plan['retained_package_versions'],
                   'removed': removed, 'preserved': plan['preserve']})
        print(f'Cleaned {len(removed)} verified directories; unknown data preserved', flush=True)


def verify_build_inputs(source, embedded):
    inputs = {'Cargo.toml', 'Cargo.lock', 'build.rs', 'app.rc', 'app.manifest', 'icon.ico'}
    inputs.update(k for k in source if k.endswith('.rs'))
    digest = hashlib.sha256(''.join(f'{source[k]}  {k}\n' for k in sorted(inputs)).encode()).hexdigest()
    if digest != embedded:
        raise RuntimeError('Embedded Cargo input hash mismatch')


def build_manifest(exe_path, output):
    exe = Path(exe_path).resolve()
    if exe != ROOT / SOURCE / 'dist/SleepGate.exe':
        raise RuntimeError('Expected the native build output')
    before = sha(exe)
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / 'diagnose.json'
        run([exe, '--diagnose', path], timeout=90)
        report = read_json(path)
    if not report['passed'] or before != sha(exe):
        raise RuntimeError('Executable validation failed')
    files = {name: sha(ROOT / name) for name in git('ls-files', SOURCE).splitlines()}
    verify_build_inputs({k[len(SOURCE)+1:]: digest for k, digest in files.items()}, report['build_input_sha256'])
    files[SOURCE + '/dist/SleepGate.exe'] = before
    write_json(output, dict(report, sha256=files))
    print(f"Verified native build {report['version']}: {len(report['checks'])} checks")


def register(version, manifest_path, exe_path):
    """Register a future, already-built and validated release before tagging."""
    version_key(version)
    entries = catalog()
    if any(e['version'] == version for e in entries):
        raise RuntimeError('Version already registered; do not rewrite released versions')
    if git('status', '--porcelain'):
        raise RuntimeError('Commit application changes before registering a release')
    manifest = read_json(manifest_path)
    if manifest['version'] != version:
        raise RuntimeError('Build version mismatch')
    hashes = manifest['sha256']
    prefix = SOURCE + '/'
    source = {k[len(prefix):]: v for k, v in hashes.items()
              if k.startswith(prefix) and not k.startswith(prefix + 'dist/')}
    actual_names = {p[len(prefix):] for p in git('ls-tree', '-r', '--name-only', 'HEAD', SOURCE).splitlines()}
    if set(source) != actual_names:
        raise RuntimeError('Build manifest must include every tracked source file')
    for name, digest in source.items():
        if sha(ROOT / SOURCE / name) != digest:
            raise RuntimeError('Source changed since build validation')
        if hashlib.sha256(git('show', 'HEAD:' + prefix + name, binary=True)).hexdigest() != digest:
            raise RuntimeError('Commit source differs from validated source')
    if sha(exe_path) != hashes[prefix + 'dist/SleepGate.exe']:
        raise RuntimeError('Executable changed since build validation')
    if not manifest.get('passed') or not manifest.get('checks'):
        raise RuntimeError('Missing native self-check results')
    verify_build_inputs(source, manifest['build_input_sha256'])
    cargo = (ROOT / SOURCE / 'Cargo.toml').read_text(encoding='utf-8-sig')
    if not re.search(r'^version\s*=\s*"' + re.escape(version) + r'"$', cargo, re.M):
        raise RuntimeError('Cargo version mismatch')
    entry = {'version': version, 'git_commit': git('rev-parse', 'HEAD'), 'source_path': SOURCE, 'source_sha256': source,
             'exe_sha256': sha(exe_path), 'historical_import': False}
    entries.append(entry)
    write_json(ROOT / 'docs/versions.json', {'schema_version': 1, 'versions': entries})
    local = read_json(EVIDENCE / 'catalog-local.json')
    local['versions'][version] = {'source': str(ROOT / SOURCE), 'exe': str(Path(exe_path).absolute())}
    write_json(EVIDENCE / 'catalog-local.json', local)
    git('tag', '-a', 'v' + version, entry['git_commit'], '-m', 'SleepGate ' + version)
    print('Registered source commit and annotated tag; commit docs/versions.json, test, then push.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('bootstrap-gh')
    sub.add_parser('connect')
    sub.add_parser('verify-remote')
    sub.add_parser('audit')
    acceptance = sub.add_parser('accept-installation')
    acceptance.add_argument('--deployment', required=True)
    release = sub.add_parser('release')
    release.add_argument('--version', required=True)
    release.add_argument('--exe')
    release.add_argument('--publish', action='store_true')
    release.add_argument('--verify-download', action='store_true', help='Explicitly download and recheck release assets')
    release.add_argument('--repo')
    release.add_argument('--add-installer', action='store_true')
    retention_parser = sub.add_parser('retention')
    retention_parser.add_argument('--apply', action='store_true')
    retention_parser.add_argument('--milestone', action='append', default=[])
    build = sub.add_parser('build-manifest')
    build.add_argument('--exe', required=True)
    build.add_argument('--output', required=True)
    registration = sub.add_parser('register')
    registration.add_argument('--version', required=True)
    registration.add_argument('--manifest', required=True)
    registration.add_argument('--exe', required=True)
    args = parser.parse_args()
    if args.command == 'bootstrap-gh':
        bootstrap_gh()
    elif args.command == 'connect':
        connect()
    elif args.command == 'verify-remote':
        verify_remote()
    elif args.command == 'audit':
        print(json.dumps(audit_history()))
    elif args.command == 'accept-installation':
        accept_installation(args.deployment)
    elif args.command == 'build-manifest':
        build_manifest(args.exe, args.output)
    elif args.command == 'register':
        register(args.version, args.manifest, args.exe)
    elif args.command == 'release':
        if args.publish:
            publish(args.version, args.repo, verify_download=args.verify_download, add_installer=args.add_installer)
        else:
            package(args.version, args.exe)
    elif args.command == 'retention':
        retention(args.apply, args.milestone)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
