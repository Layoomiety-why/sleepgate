"""Build a per-user MSI from the original, verified native ZIP. No installation."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

import versioning as v


def build(version, tools, output):
    entry = v.entry_for(version)
    v.verify_source(entry)
    archive = v.ROOT / 'releases' / f'v{version}' / f'SleepGate-v{version}-windows.zip'
    v.inspect_package(archive, entry)
    receipt = v.release_receipts()[version]
    if not receipt['published'] or v.sha(archive) != receipt['zip_sha256']:
        raise RuntimeError('ZIP must match the verified release')
    dest = output / f'SleepGate-v{version}-windows-x64.msi'
    if dest.exists():
        raise FileExistsError(dest)
    with tempfile.TemporaryDirectory(prefix='sleepgate-msi-') as td:
        work = Path(td)
        with zipfile.ZipFile(archive) as z:
            z.extractall(work)
            names = z.namelist()
        (work / 'icon.ico').write_bytes(v.git('show', f'v{version}:{entry["source_path"]}/icon.ico', binary=True))
        license_text = (work / 'LICENSE').read_text(encoding='utf-8').strip()
        license_text = license_text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')
        rtf = r'{\rtf1\ansi\deff0{\fonttbl{\f0 Segoe UI;}}\f0\fs18 ' + license_text.replace('\n', r'\par ') + '}'
        (work / 'license.rtf').write_bytes(rtf.encode('ascii'))
        def wix(tool, *args):
            subprocess.run([tools / (tool + '.exe'), '-nologo', *args], cwd=work, check=True)
        wix('candle', '-arch', 'x64', '-dVersion=' + version, Path(__file__).with_name('SleepGate.wxs').resolve())
        wix('light', '-ext', 'WixUIExtension', '-cultures:zh-cn', '-out', dest.name, 'SleepGate.wixobj')
        wix('dark', '-x', 'extract', dest.name, '-o', 'check.wxs')
        files = {p.name: p for p in (work / 'extract/File').iterdir()}
        ids = {'Program': 'SleepGate.exe', 'Guide': 'README.md', 'LicenseText': 'LICENSE',
               'Notices': 'THIRD_PARTY_NOTICES.txt', 'ReleaseInfo': 'release-manifest.json',
               'ReleaseNotes': 'release-notes.md', 'FileHashes': 'SHA256SUMS.txt',
               'RustLicense': 'licenses/rust-library.html'}
        if (set(files) != set(ids) or set(names) != set(ids.values()) or
                any(v.sha(files[key]) != v.sha(work / name) for key, name in ids.items())):
            raise RuntimeError('MSI contents do not match the original ZIP')
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / dest.name, dest)
        print(dest.name, dest.stat().st_size, v.sha(dest))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('version')
    parser.add_argument('--tools', type=Path, default=v.ROOT / '.tools/wix314')
    parser.add_argument('--output', type=Path, default=v.EVIDENCE / 'installers')
    args = parser.parse_args()
    build(args.version, args.tools.resolve(), args.output.resolve())
