"""Restore both byte-identical single-file guides, offline and without executing JS."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "QwenPaw-Hub-Browser-Guide"


def original(ext):
    info = json.loads((ROOT / "originals.json").read_text(encoding="utf-8"))[ext]
    items = []
    prefix = f"guide.{ext}.push("
    for i in (1, 2, 3):
        path = ROOT / "assets" / f"{ext}-{i}.js"
        data = path.read_text(encoding="utf-8")
        if not data.startswith(prefix) or not data.endswith(");\n"):
            raise ValueError(f"Unexpected format in {path.name}")
        items.append(json.loads(data[len(prefix):-3]))
    joined = "".join(items)
    buf = joined.encode("utf-8") if ext == "html" else base64.b64decode(joined, validate=True)
    if len(buf) != info["bytes"] or hashlib.sha256(buf).hexdigest() != info["sha256"]:
        raise ValueError(f"Failed validation for {ext}")
    return buf


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination folder for both original files")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for suffix in ("html", "pdf"):
        output = args.output / (NAME + "." + suffix)
        contents = original(suffix)
        if output.exists():
            if output.read_bytes() != contents:
                raise FileExistsError(output)
        else:
            with output.open("xb") as f:
                f.write(contents)
        print("Verified", output.name, len(contents))
