"""Offline checks for all archived runs, using only the standard library."""
import hashlib
import subprocess
import sys
from pathlib import Path


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    root = Path(__file__).resolve().parent
    names = set()
    for row in (root / "SHA256SUMS").read_text().splitlines():
        digest, name = row.split("  ", 1)
        path = (root / name).resolve(strict=True)
        assert root in path.parents and path not in names
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
        names.add(path)
    print("PASS", len(names), "file hashes", flush=True)
    for script in ("short/verify.py", "bid/verify-package.py", "field/src/verify.py",
                   "deepseek/verify.py", "deepseek/test_reconciliation.py", "workshop/verify.py"):
        subprocess.run([sys.executable, "-B", str(root / script)], cwd=root, check=True)


if __name__ == "__main__":
    main()
