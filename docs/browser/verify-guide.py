"""Check embedded screenshots and trace links offline with Python 3.11."""
import base64
import hashlib
import json
from html.parser import HTMLParser
from restore import original
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent


class Guide(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = {}
        self.current = None
        self.links = set()

    def handle_starttag(self, tag, attrs):
        args = dict(attrs)
        if tag == "section":
            self.current = args["id"]
        elif tag == "a" and args.get("href", "").startswith("#"):
            self.links.add(args["href"][1:])
        elif tag == "img" and self.current:
            kind, _, data = args["src"].partition(",")
            if self.current in self.images or kind != "data:image/png;base64":
                raise ValueError("Duplicate or external image")
            buf = base64.b64decode(data, validate=True)
            if buf[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", buf[16:24]) != (1440, 958):
                raise ValueError(f"Invalid screenshot at {self.current}")
            self.images[self.current] = hashlib.sha256(buf).hexdigest()

    def handle_endtag(self, tag):
        if tag == "section":
            self.current = None


def main():
    report = json.loads((HERE / "browser-receipts.json").read_text(encoding="utf-8"))
    guide = Guide()
    body = original("html").decode("utf-8")
    original("pdf")
    guide.feed(body)
    guide.close()
    frames = report["screenshots"]
    if not frames or len(guide.images) != len(frames):
        raise ValueError("Screenshot count mismatch")
    if len(set(guide.images.values())) != len(frames):
        raise ValueError("A screenshot was reused")
    for i, (digest, row) in enumerate(zip(guide.images.values(), frames), 1):
        if (digest, i, i + 1) != (row["png_sha256"], row["step"], row["page"]):
            raise ValueError(f"Check step {i}")
    for row in report["trace_checks"]:
        path = "/chat/" + row["chat"]
        if not any(s["path"] == path for s in frames) or row["chat"] not in body:
            raise ValueError(f"Missing chat {path}")
    if not {"review", "liveCard", "withdrawnCard", "finalRows"} <= guide.links:
        raise ValueError("Missing verification links")
    print("Verified", len(frames), "PNG files and", len(report["trace_checks"]), "chat IDs")


if __name__ == "__main__":
    main()
