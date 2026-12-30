"""Verify and reconstruct the single-file manuals from local data, without running JavaScript."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "QwenPaw-Hub-Complete-Guide-20261230"


def original(ext):
    info = json.loads((HERE / "originals.json").read_text("utf-8"))[ext]
    if info["name"] != f"{NAME}.{ext}":
        raise ValueError("Unexpected guide name")
    chunks = []
    prefix = f"guide.{ext}.push("
    for i in range(1, info["parts"] + 1):
        path = HERE / "assets" / f"{ext}-{i}.js"
        raw = path.read_text(encoding="utf-8")
        if not raw.startswith(prefix) or not raw.endswith(");\n"):
            raise ValueError(f"Invalid format in {path.name}")
        part = json.loads(raw[len(prefix):-3])
        if not isinstance(part, str):
            raise ValueError(f"Invalid data in {path.name}")
        chunks.append(part.encode() if ext == "html" else base64.b64decode(part, validate=True))
    data = b"".join(chunks)
    if len(data) != info["bytes"] or hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError(f"Checksum mismatch for {ext}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination folder for the two original files")
    folder = parser.parse_args().output
    originals = {ext: original(ext) for ext in ("pdf", "html")}
    folder.mkdir(parents=True, exist_ok=True)
    for ext, data in originals.items():
        target = folder / f"{NAME}.{ext}"
        if target.exists():
            if target.read_bytes() != data:
                raise FileExistsError(f"Refusing to replace a different file: {target}")
        else:
            with target.open("xb") as output:
                output.write(data)
        print("Verified", target, len(data))


if __name__ == "__main__":
    main()
