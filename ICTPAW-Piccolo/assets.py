"""Prepare pinned files on a connected Linux x86_64 host. Serve with no downloads."""
from pathlib import Path
import hashlib
import sys
import json
import tempfile
import subprocess
import os
import shutil
import tarfile
import re
import urllib.request
import argparse

BASE = Path(__file__).resolve().parent
ENGINE = 'llama-piccolo-v1-bin-ubuntu-x64.tar.gz'
ENGINE_URL = 'https://download.qwenpaw.agentscope.io/files/models/llama_cpp/piccolo-v1/' + ENGINE
ENGINE_SHA = '2afe70a6b0ec848db3d5a1f54f6d905e00fd796a01a8ec1e75108e4823d3a474'
MODELS = {
    'Piccolo-4B-Q8_0': ('e2d8c27820222576a97d12612301420f47a8a142',
                        '1372d7521f1b570a0d9284115f7aca989b0ae15cc6dd62d7d125716fd860b69c'),
    'Piccolo-4B-Q4_K_M': ('f59bb3818035bf8d5ec812c7a7022d9b03985f12',
                           'e49d15041cf7d23b4ec269600afca36d92447e62a9c2f4465bed4cecefcaca2a'),
}
DEFAULT = 'Piccolo-4B-Q4_K_M'


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def files(folder, model):
    rev, sha = MODELS[model]
    yield folder / ENGINE, ENGINE_SHA, ENGINE_URL
    name = model + '.gguf'
    url = f'https://huggingface.co/agentscope-ai/{model}/resolve/{rev}/{name}'
    yield folder / name, sha, url


def verify(folder, model):
    for path, expected, _ in files(folder, model):
        need(not path.is_symlink() and digest(path) == expected, f'校验失败 {path.name}')


def prepare(folder, model, with_wheels):
    folder.mkdir(parents=True, exist_ok=True)
    for path, expected, url in files(folder, model):
        if path.exists():
            need(not path.is_symlink() and digest(path) == expected, f'{path.name} 与版本不符，未覆盖')
            continue
        print('下载', path.name, flush=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            part = Path(tmp) / 'data'
            with urllib.request.urlopen(url, timeout=240) as response, part.open('xb') as f:
                need(response.url.startswith('https://'), '下载地址必须为 HTTPS')
                shutil.copyfileobj(response, f, 4 * 1024 * 1024)
            need(digest(part) == expected, f'校验失败 {path.name}')
            part.rename(path)
    if with_wheels:
        dest = folder / 'wheels'
        need(not dest.exists(), '已有 wheels 目录，请核对或使用新目录')
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp) / 'wheels'
            subprocess.run([sys.executable, '-m', 'pip', 'download', '--only-binary=:all:',
                            '-r', str(BASE / 'requirements.txt'), '-d', str(stage)], check=True)
            stage.rename(dest)
        manifest = {p.name: digest(p) for p in sorted(dest.glob('*.whl'))}
        (folder / 'wheels.json').write_text(json.dumps(manifest, indent=2))
        print('单独保存 wheels.json 的 SHA-256', digest(folder / 'wheels.json'))


def verify_wheels(folder):
    manifest = json.loads((folder / 'wheels.json').read_bytes())
    paths = list((folder / 'wheels').iterdir())
    need(manifest and set(manifest) == {p.name for p in paths}, '依赖目录与清单不一致')
    for p in paths:
        need(not p.is_symlink() and p.suffix == '.whl' and digest(p) == manifest[p.name], '依赖校验失败')


def extract(folder, dest):
    dest.mkdir(mode=0o700)
    with tarfile.open(folder / ENGINE, 'r:gz') as tar:
        for item in tar:
            need(item.isfile() and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*', item.name), '归档路径异常')
            p = dest / item.name
            with tar.extractfile(item) as src, p.open('xb') as out:
                shutil.copyfileobj(src, out)
            p.chmod(0o700 if item.mode & 0o111 else 0o600)
    meta = json.loads((dest / 'qwenpaw-runtime.json').read_bytes())
    need(meta['release'] == 'piccolo-v1' and meta['target'] == 'ubuntu-x64'
         and 'piccolo' in meta['capabilities'] and os.access(dest / 'llama-server', os.X_OK),
         '运行时不支持 Piccolo')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['prepare', 'verify'])
    p.add_argument('--assets', type=Path, default=BASE / 'assets')
    p.add_argument('--model', choices=MODELS, default=DEFAULT)
    p.add_argument('--skip-wheels', action='store_true', help='使用预装的网关依赖')
    a = p.parse_args()
    if a.action == 'prepare':
        prepare(a.assets, a.model, not a.skip_wheels)
    else:
        verify(a.assets, a.model)
        if not a.skip_wheels:
            verify_wheels(a.assets)
    print(a.model, '校验通过')
