"""Rebuild Beta 7 from the verified Beta 6 offline libraries, model weights and notices."""
from pathlib import Path
from hashlib import sha256

root = Path(__file__).resolve().parent
app = Path('OpenImageQC.html')
base = app.read_bytes()
if sha256(base).hexdigest() != '99942b95c93c976f89fd7d071cea9cd923ad6b1fb3d6a6357ba455366e7fa6d0':
    raise ValueError('Expected the original Beta 6 HTML file')
start = base.index(b'<template id="third-party-notices">')
end = base.index(b'const models = {};\nfunction unpack(s)', start)
embedded = base[start:end] + (root / 'vision.js').read_bytes() + b'</script>'
result = (root / 'shell.html').read_bytes().replace(b'<!--WORKER-->', embedded)
if sha256(result).hexdigest() != 'd95cbdeab19ee3c1f6deb854b23dd61b22e6778225f61c0fc9dce3eab6976040':
    raise ValueError('Rebuilt HTML differs from the tested Beta 7 download')
app.write_bytes(result)
