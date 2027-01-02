"""Sign a SleepGate update with the publisher's per-user Windows DPAPI key."""
import os
from pathlib import Path

import win32crypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY = Path(os.environ['LOCALAPPDATA']) / 'SleepGatePublisher' / 'update.key'
PUBLIC = Path(__file__).resolve().parents[1] / 'rust/src/update_key.rs'


def public_source(key):
    values = ', '.join(map(str, key.public_key().public_bytes_raw()))
    return f'pub const PUBLIC: [u8; 32] = [{values}];\n'


def initialize():
    if PUBLIC.exists() or KEY.exists():
        raise FileExistsError('Refusing to replace an existing signing key')
    key = Ed25519PrivateKey.generate()
    KEY.parent.mkdir(exist_ok=True)
    with KEY.open('xb') as out:
        out.write(win32crypt.CryptProtectData(key.private_bytes_raw(), 'SleepGate', None, None, None, 1))
    with PUBLIC.open('x', encoding='ascii', newline='\n') as out:
        out.write(public_source(key))


def signed_assets(folder, tag, data):
    key = Ed25519PrivateKey.from_private_bytes(win32crypt.CryptUnprotectData(KEY.read_bytes(), None, None, None, 1)[1])
    def normalize(source):
        return ''.join(source.split()).replace(',]', ']')
    if normalize(PUBLIC.read_text(encoding='ascii')) != normalize(public_source(key)):
        raise ValueError('Publisher key mismatch')
    msg = f'SleepGate-windows-x64\0{tag}\0'.encode() + data
    signature = key.sign(msg)
    key.public_key().verify(signature, msg)
    exe = folder / 'SleepGate-windows-x64.exe'
    sig = exe.with_suffix('.exe.sig')
    for path, content in ((exe, data), (sig, signature)):
        if not path.exists():
            with path.open('xb') as out:
                out.write(content)
        if path.read_bytes() != content:
            raise ValueError('Update file mismatch')
    return exe, sig
