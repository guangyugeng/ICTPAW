"""Optional online source intake, or offline validation of two existing checkouts."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent / "upstream"
UPSTREAM = {
    "agent-insight": "openeuler-mirror/agent-insight",
    "teamEvolver": "leoriczhang/teamEvolver",
}


def verify(destination, clone=False):
    pins = json.loads((ROOT / "sources.json").read_text())
    if set(pins) != set(UPSTREAM):
        raise ValueError("Unknown upstream")
    if clone:
        destination.mkdir(parents=True, exist_ok=False)
    for name, repo in UPSTREAM.items():
        spec = pins[name]
        if spec["repository"] != repo:
            raise ValueError("Unexpected repo")
        tree = destination / name

        def git(*args):
            return subprocess.check_output(["git", "-C", str(tree), *args])

        if clone:
            tree.mkdir()
            git("init", "-q")
            git("remote", "add", "origin", "https://github.com/" + repo + ".git")
            git("fetch", "--depth=1", "--no-tags", "origin", spec["commit"])
            git("checkout", "--detach", "FETCH_HEAD")
        if git("rev-parse", "HEAD").decode().strip() != spec["commit"]:
            raise ValueError("Wrong revision")
        for f, row in spec["files"].items():
            original = git("show", "HEAD:" + f)
            if (
                hashlib.sha256(original).hexdigest() != row["sha256"]
                or (ROOT / name / f).read_bytes() != original
            ):
                raise ValueError("Source mismatch: " + f)
        print(name, spec["commit"], len(spec["files"]), "original files verified")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    cli.add_argument(
        "--clone", action="store_true", help="Fetch both commits online into a new directory"
    )
    args = cli.parse_args()
    verify(args.destination, args.clone)
