"""Verify packaged files without a network request or third-party packages."""
from pathlib import Path
import hashlib
base=Path(__file__).resolve().parent
for row in (base/'SHA256SUMS').read_text(encoding='utf8').splitlines():
    h,name=row.split('  ',1)
    f=(base/name).resolve()
    if base not in f.parents or hashlib.sha256(f.read_bytes()).hexdigest()!=h:
        raise ValueError('校验失败 '+name)
print('交付文件摘要校验通过')
