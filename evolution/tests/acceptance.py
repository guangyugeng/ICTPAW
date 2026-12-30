"""On-premise acceptance check. JSON to stdout, test output to stderr.

Run from a verified source checkout with the Hub interpreter. This command uses
temporary Hub data and the installed slots. It does not call a live LLM, change
the running Hub, or install software.
"""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

from ..registry import defaults, resolve
from ..slots import ROOT, require

CHECKOUT = Path(__file__).resolve().parents[2]


def verify_files():
    manifest = (CHECKOUT / "SHA256SUMS").read_bytes()
    names = set()
    for line in manifest.decode().splitlines():
        expected, name = line.split("  ", 1)
        path = (CHECKOUT / name).resolve(strict=True)
        require(path.is_relative_to(CHECKOUT), "Path outside release")
        require(path not in names, "Duplicate in release manifest")
        names.add(path)
        with path.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                f"Checksum mismatch for {name}",
            )
    require(Path(__file__).resolve() in names, "Missing verifier in manifest")
    return {"file_count": len(names), "sha256": hashlib.sha256(manifest).hexdigest()}


def environment(folder):
    # Do not point the temporary Hub or its synthetic HTTP tests at a live service.
    env = {
        k: os.environ[k]
        for k in ("PATH", "EVO_SLOTS", "EVO_START_TIMEOUT", "EVO_SKILL_TIMEOUT")
        if k in os.environ
    }
    env.update(
        HOME=folder,
        LANG="C.UTF-8",
        BRIDGE_SLOTS=str(ROOT),
        TMPDIR=folder,
        QWENPAW_HUB_DIR=folder + "/hub",
        QWENPAW_WORKING_DIR=folder + "/work",
        QWENPAW_SECRET_DIR=folder + "/secret",
        QWENPAW_DEPENDENCY_STATE_DIR=folder + "/deps",
        QWENPAW_TELEMETRY_DISABLED="true",
        PIP_NO_INDEX="1",
        UV_OFFLINE="1",
        HF_HUB_OFFLINE="1",
    )
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Also check recovery, cancellation and the daily timer",
    )
    args = parser.parse_args()
    os.umask(0o077)
    checks = [
        ("transactions", ["unittest", "evolution.tests.test_store"]),
        ("daily", ["unittest", "evolution.tests.test_daily"]),
        ("documents", ["unittest", "evolution.tests.test_documents"]),
        ("retest", ["unittest", "evolution.tests.test_retest"]),
        ("self-call", ["unittest", "evolution.tests.test_guard"]),
        ("upstream", ["unittest", "evolution.tests.test_partners"]),
        ("hub", ["evolution.tests.integration"]),
    ]
    if args.extended:
        checks.extend(
            (name, ["evolution.tests." + name])
            for name in ("recovery", "cancel", "clock")
        )
    report = dict(
        schema="hub.acceptance/1",
        started=datetime.now(timezone.utc).isoformat(),
        kernel=platform.release(),
        machine=platform.machine(),
        python=platform.python_version(),
        checks=[],
        passed=False,
    )
    try:
        report["source"] = verify_files()
        report["hub"] = version("qwenpaw")
        report["components"] = resolve(defaults())
        for name, modules in checks:
            print("Running", name, file=sys.stderr, flush=True)
            start = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="hub-check-") as tmp:
                result = subprocess.run(
                    [sys.executable, "-E", "-s", "-B", "-u", "-m", *modules],
                    cwd=CHECKOUT,
                    env=environment(tmp),
                    stdin=subprocess.DEVNULL,
                    stdout=sys.stderr,
                    check=False,
                )
            report["checks"].append(
                dict(
                    name=name,
                    seconds=round(time.monotonic() - start, 3),
                    exit_code=result.returncode,
                )
            )
            result.check_returncode()
        report["passed"] = True
    finally:
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
