"""Re-check a PDF and the downloaded Hub evidence bundle offline, without inference."""

import argparse
import json
import zipfile
from pathlib import Path

from evolution.documents.library import MAX_PDF, MIB, inspect_pdf
from evolution.documents.quality import verify
from evolution.documents.worker import sha
from evolution.slots import require


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("bundle", type=Path)
    args = ap.parse_args()
    require(
        args.pdf.stat().st_size <= MAX_PDF and args.bundle.stat().st_size <= 256 * MIB,
        "文件超限",
    )
    with zipfile.ZipFile(args.bundle) as z:
        require(z.getinfo("receipt.json").file_size < 65536, "回执过大")
        mode = json.loads(z.read("receipt.json"))["mode"]
    require(mode in ("auto", "ocr"), "正文来源错误")
    row = dict(sha=sha(args.pdf), pages=inspect_pdf(args.pdf.read_bytes()), mode=mode)
    print(json.dumps(verify(args.bundle, row), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
