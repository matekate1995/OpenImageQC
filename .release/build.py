"""Reproduce the v3.0.0-beta.6 browser download with Python 3 and verified npm packages."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parent
EXPECTED = "99942b95c93c976f89fd7d071cea9cd923ad6b1fb3d6a6357ba455366e7fa6d0"

def read_package(name, version, digest, paths):
    filename = f"{name.split('/')[-1]}-{version}.tgz"
    archive = ROOT / filename
    if archive.exists():
        data = archive.read_bytes()
    else:
        with urllib.request.urlopen(f"https://registry.npmjs.org/{name}/-/{filename}", timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected npm package digest for {name}")
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as tar:
        return {p: tar.extractfile("package/" + p).read() for p in paths}

def b64(data):
    return base64.b64encode(data).decode('ascii')

def build():
    libs = read_package('@tensorflow/tfjs', '4.22.0',
        '56505c191e24116787477b3bb5bb1cc0cf1c2bdce8112b9c402a8a2d31cf2f00', ['dist/tf.min.js'])
    wasm = ['tfjs-backend-wasm.wasm', 'tfjs-backend-wasm-simd.wasm']
    libs.update(read_package('@tensorflow/tfjs-backend-wasm', '4.22.0',
        '5cd6f5e18657c12fb94f4ec3dcef485c8c1a9ca39f3ef1d261c1cb13c1a231c3',
        ['dist/tf-backend-wasm.min.js'] + ['dist/' + k for k in wasm]))
    names = ['blazeface', 'movenet-lightning', 'facemesh', 'iris']
    weights = read_package('@vladmandic/human', '3.3.6',
        '425e9c51dbbca0c8934362b170cb0d54c2529c11c654b3c03092b16e9d6ad3f7',
        ['models/' + k + suffix for k in names for suffix in ['.json', '.bin']])
    code = "var regeneratorRuntime;\n"
    for path in ['dist/tf.min.js', 'dist/tf-backend-wasm.min.js']:
        code += re.sub('//# sourceMappingURL=.*', '', libs[path].decode('utf-8')) + '\n;\n'
    binary = {k: b64(libs['dist/' + k]) for k in wasm}
    models = {k: [json.loads(weights['models/'+k+'.json']), b64(weights['models/'+k+'.bin'])] for k in names}
    code += 'const binary=' + json.dumps(binary) + ',packs=' + json.dumps(models, separators=(',', ':')) + ';\n'
    code += (ROOT / 'vision.js').read_text(encoding='utf-8')
    js = '<script id="embedded" type="text/plain">' + code + '</script>'
    result = (ROOT / 'template.html').read_text(encoding='utf-8').replace('<!--OFFLINE_WORKER-->', js).encode('utf-8')
    if hashlib.sha256(result).hexdigest() != EXPECTED:
        raise ValueError('Build does not match the tested offline app')
    Path('OpenImageQC.html').write_bytes(result)

if __name__ == '__main__':
    build()
