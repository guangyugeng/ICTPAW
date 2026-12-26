"""Supervise one pinned ARSI process, without forwarding credentials or user text."""

import json
import os
import select
import subprocess
import tempfile
import time
from pathlib import Path

from .registry import inspect_arsi
from .slots import digest, directory, encode, require


def search(ref, baseline, rounds, operation, check=lambda: None):
    slot = ref["slot"]
    spec = inspect_arsi(slot)
    require(digest(spec) == ref["digest"], "ARSI slot mismatch")
    with tempfile.TemporaryDirectory(prefix="evo-arsi-") as work:
        env = {
            "HOME": work,
            "TMPDIR": work,
            "LANG": "C.UTF-8",
            "PATH": "/usr/bin:/bin",
            "NO_COLOR": "1",
        }
        cmd = [
            spec["node"],
            str(directory(slot) / "driver.mjs"),
            str(Path(spec["root"]) / "dist/src/index.js"),
        ]
        with subprocess.Popen(
            cmd,
            cwd=work,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None if os.getenv("BRIDGE_DEBUG") == "1" else subprocess.DEVNULL,
            bufsize=0,
        ) as proc:

            def send(message):
                raw = (encode(message) + "\n").encode()
                require(len(raw) <= 4096, "ARSI receipt too large")
                if proc.stdin.write(raw) != len(raw):
                    raise RuntimeError("Incomplete ARSI receipt")

            def read():
                buf = bytearray()
                deadline = time.monotonic() + int(os.getenv("EVO_START_TIMEOUT", "180"))
                while not buf.endswith(b"\n"):
                    check()
                    if time.monotonic() > deadline:
                        raise TimeoutError("ARSI timed out")
                    if not select.select([proc.stdout], [], [], 0.5)[0]:
                        continue
                    data = os.read(proc.stdout.fileno(), 4096)
                    if not data:
                        raise RuntimeError("ARSI stopped before completing the policy")
                    buf.extend(data)
                    require(len(buf) <= 16384, "ARSI reply too large")
                return json.loads(buf)

            try:
                send(dict(baseline=digest(baseline), rounds=rounds))
                expected = (
                    ["measure"] + ["propose", "measure", "select"] * rounds + ["verify"]
                )
                for n, op in enumerate(expected, 1):
                    req = read()
                    require(
                        req["n"] == n and req["op"] == op,
                        "Unexpected policy transition",
                    )
                    result = operation(op, req["data"])
                    send(dict(n=n, result=result))
                output = read()
                require(
                    output["done"] == result
                    and output["operations"] == len(expected) + 1,
                    "Policy result mismatch",
                )
                proc.stdin.close()
                require(proc.wait(timeout=30) == 0, "ARSI cleanup failed")
                return output
            finally:
                if proc.poll() is None:
                    proc.kill()
