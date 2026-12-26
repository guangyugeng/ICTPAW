"""Append-only adapter installations. Use a fresh slot ID for every build."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("BRIDGE_SLOTS", HERE / "local" / "slots")).resolve()
CATALOG = json.loads((HERE / "catalog.json").read_text())
ROLES = {
    "sop": "agentscope",
    "paw": "qwenpaw",
    "judge": "py-openjudge",
    "etch": "etchplan",
}
FILES = ("adapter.py", "transport.py", "lock.txt")


def require(flag, message):
    if not flag:
        raise ValueError(message)


def encode(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def directory(name):
    require(
        isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name),
        "Illegal slot ID",
    )
    return ROOT / name


def files(folder):
    return {f: hashlib.sha256((folder / f).read_bytes()).hexdigest() for f in FILES}


def inspect_slot(name):
    folder = directory(name)
    spec = json.loads((folder / "slot.json").read_text())
    require(spec["id"] == name and spec["api"] == "bridge/1", "Bad slot metadata")
    require(spec["hashes"] == files(folder), "Lock or adapter has changed")
    require((folder / "venv/bin/python").is_file(), "Missing slot interpreter")
    require(ROLES[spec["spec"][0]] == spec["spec"][1], "Wrong distribution for role")
    return spec


def pin(name):
    return {"slot": name, "digest": digest(inspect_slot(name))}


def stage(name, args):
    folder = directory(name)
    source = Path(args.catalog).resolve() if args.catalog else HERE
    spec = json.loads((source / "catalog.json").read_text())[name]
    role, package, version, py = spec
    require(ROLES[role] == package, "Invalid catalog")
    require(
        not (folder / "slot.json").exists(),
        "Sealed slot already exists, choose a new ID",
    )
    lock = source / "locks" / (name + ".txt")
    lines = lock.read_text().splitlines()
    require(
        all(re.fullmatch(r"[a-zA-Z0-9_.-]+==[a-zA-Z0-9_.+!-]+", x) for x in lines)
        and f"{package}=={version}" in lines,
        "Bad lock file",
    )
    exe = folder / "venv/bin/python"
    if not args.prepared:
        require(not folder.exists(), "Use an empty new directory")
        interpreter = args.python or {
            "3.11": args.python311,
            "3.12": args.python312,
        }.get(py)
        require(interpreter, "Pass --python for this interpreter version")
        folder.mkdir(parents=True, mode=0o700)
        subprocess.run(
            [
                "uv",
                "venv",
                "--offline",
                "--no-python-downloads",
                "--python",
                interpreter,
                str(folder / "venv"),
            ],
            check=True,
        )
        flags = (
            []
            if args.cached
            else [
                "--no-index",
                "--only-binary",
                ":all:",
                "--find-links",
                str(Path(args.wheels).resolve()),
            ]
        )
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--offline",
                "--no-python-downloads",
                "--link-mode=copy",
                "--python",
                str(exe),
                *flags,
                "-r",
                str(lock),
            ],
            check=True,
        )
    subprocess.run(
        ["uv", "pip", "check", "--offline", "--python", str(exe)], check=True
    )
    actual = subprocess.check_output(
        [
            str(exe),
            "-I",
            "-c",
            "import sys;print('.'.join(map(str,sys.version_info[:2])))",
        ],
        text=True,
    ).strip()
    require(actual == py, "Interpreter mismatch")
    # Reject undeclared packages at seal time as well as at worker startup.
    inventory = subprocess.check_output(
        [
            str(exe),
            "-I",
            "-c",
            "from importlib.metadata import distributions;import json;"
            "print(json.dumps([d.name+'=='+d.version for d in distributions()]))",
        ],
        text=True,
    )

    def normalized(row):
        dist, version = row.split("==")
        return re.sub("[-_.]+", "-", dist.lower()), version

    # On openEuler lib and lib64 can expose the same dist-info twice.
    # Compare complete (name, version) pairs so a conflicting version still fails.
    require(
        set(map(normalized, json.loads(inventory))) == set(map(normalized, lines)),
        "Installed versions differ from the lock",
    )
    shutil.copyfile(HERE / "adapters" / (role + ".py"), folder / "adapter.py")
    shutil.copyfile(HERE / "transport.py", folder / "transport.py")
    shutil.copyfile(lock, folder / "lock.txt")
    description = {"api": "bridge/1", "id": name, "spec": spec, "hashes": files(folder)}
    with (folder / "slot.json").open("x") as f:
        f.write(encode(description) + "\n")
    print(encode(pin(name)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="+", help="Fresh slot IDs from the catalog")
    parser.add_argument(
        "--catalog", help="Trusted directory with catalog.json and locks/*.txt"
    )
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--wheels", help="Local directory of vetted wheel files")
    src.add_argument(
        "--cached", action="store_true", help="Use existing uv offline cache"
    )
    src.add_argument(
        "--prepared", action="store_true", help="Seal preinstalled venv directories"
    )
    parser.add_argument(
        "--python", help="Explicit interpreter for this single-version batch"
    )
    parser.add_argument("--python311", default="/usr/bin/python3.11")
    parser.add_argument("--python312", default="/opt/py/bin/python3.12")
    args = parser.parse_args()
    for name in args.ids:
        stage(name, args)
