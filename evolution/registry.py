"""Operator-only registration and integrity checks for the ARSI Node distribution."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .slots import HERE, ROOT, digest, directory, encode, inspect_slot, pin, require

ROLES = ("paw", "sop", "judge", "etch", "arsi")


def arsi_hashes(root, node, driver):
    files = [root / "pnpm-lock.yaml", root / "package.json"]
    files += sorted((root / "dist/src").rglob("*.js"))
    require((root / "dist/src/index.js") in files, "Missing ARSI build")
    manifest = {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in files
    }
    with node.open("rb") as src:
        binary = hashlib.file_digest(src, "sha256").hexdigest()
    return dict(
        build=digest(manifest),
        node=binary,
        driver=hashlib.sha256(driver.read_bytes()).hexdigest(),
    )


def register(name, source, revision, runtime):
    require(re.fullmatch("[a-f0-9]{40}", revision), "Specify the full upstream commit")
    folder = directory(name)
    root = Path(source).resolve(strict=True)
    node = Path(runtime).resolve(strict=True)
    version = subprocess.check_output(
        [str(node), "-p", "process.versions.node"], text=True
    ).strip()
    require(
        (24, 22, 1) <= tuple(map(int, version.split("."))) < (25,),
        "Expected Node >=24.22.1 <25",
    )
    require(
        json.loads((root / "package.json").read_text())["name"] == "arsi",
        "Unexpected package",
    )
    folder.mkdir(mode=0o700, parents=True)
    shutil.copyfile(HERE / "arsi/driver.mjs", folder / "driver.mjs")
    spec = dict(
        api="arsi/1",
        id=name,
        spec=["arsi", "arsi", revision, version],
        root=str(root),
        node=str(node),
        hashes=arsi_hashes(root, node, folder / "driver.mjs"),
    )
    (folder / "slot.json").write_text(encode(spec))


def inspect_arsi(name):
    folder = directory(name)
    data = json.loads((folder / "slot.json").read_text())
    require(
        data["id"] == name and data["api"] == "arsi/1" and data["spec"][0] == "arsi",
        "Bad ARSI slot",
    )
    require(
        arsi_hashes(Path(data["root"]), Path(data["node"]), folder / "driver.mjs")
        == data["hashes"],
        "ARSI build, driver or Node changed",
    )
    return data


def resolve(names):
    require(set(names) == set(ROLES), "Select exactly five components")
    result = {}
    for role, name in names.items():
        if role == "arsi":
            spec = inspect_arsi(name)
            result[role] = {"slot": name, "digest": digest(spec)}
        else:
            require(inspect_slot(name)["spec"][0] == role, "Incorrect component role")
            result[role] = pin(name)
    return result


def available():
    slots = []
    for path in sorted(ROOT.glob("*/slot.json")):
        name = path.parent.name
        try:
            spec = json.loads(path.read_text())["spec"]
            if spec[0] == "arsi":
                inspect_arsi(name)
            else:
                inspect_slot(name)
            slots.append(
                dict(
                    id=name,
                    role=spec[0],
                    package=spec[1],
                    version=spec[2],
                    runtime=spec[3],
                )
            )
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            slots.append(dict(id=name, role="invalid"))
    return slots


def defaults():
    return dict(
        zip(ROLES, os.getenv("EVO_SLOTS", "q2,s2,j2,e2,a1").split(","), strict=True)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--source", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--node", default=shutil.which("node"))
    args = parser.parse_args()
    register(args.name, args.source, args.revision, args.node)
    print(encode(inspect_arsi(args.name)))
