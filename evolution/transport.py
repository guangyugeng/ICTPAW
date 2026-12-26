"""Worker-private line protocol, version 1. Launched under an isolated interpreter."""

import asyncio
import contextlib
import importlib.metadata as metadata
import json
import os
import re
import runpy
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 262144


def deny_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Offline worker")


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def inspect_slot():
    config = json.loads((HERE / "slot.json").read_text())
    role, name, version, python = config["spec"]
    expected = {}
    for line in (HERE / "lock.txt").read_text().splitlines():
        key, pin = line.split("==")
        expected[normalize(key)] = pin
    pairs = {(normalize(d.name), d.version) for d in metadata.distributions()}
    installed = dict(pairs)
    if pairs != set(expected.items()) or installed.get(name) != version:
        raise RuntimeError("Installed versions differ from slot lock")
    if f"{sys.version_info.major}.{sys.version_info.minor}" != python:
        raise RuntimeError("Unexpected interpreter")
    return dict(
        role=role,
        version=version,
        python=sys.version.split()[0],
        distribution=name,
        packages=len(installed),
        agentscope=installed.get("agentscope"),
    )


async def serve():
    # Capture Python library chatter on stderr, keep the wire distinct.
    stream = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        ident = inspect_slot()
        impl = runpy.run_path(str(HERE / "adapter.py"))
        if ident["role"] != impl["ROLE"]:
            raise ValueError("Role mismatch")
        for raw in sys.stdin.buffer:
            call_id = None
            try:
                if len(raw) > LIMIT:
                    raise ValueError("Frame too large")
                msg = json.loads(raw)
                call_id = msg["id"]
                if (
                    set(msg) != {"id", "api", "role", "op", "data"}
                    or msg["api"] != "bridge/1"
                    or msg["role"] != ident["role"]
                    or not isinstance(msg["data"], dict)
                ):
                    raise ValueError("Invalid envelope")
                if msg["op"] == "hello":
                    result = {**ident, "methods": sorted(impl["METHODS"])}
                else:
                    method = impl["METHODS"][msg["op"]]
                    result = await method(**msg["data"])
                reply = {"result": result}
            except Exception as exc:
                if os.environ.get("BRIDGE_DEBUG") == "1":
                    traceback.print_exc()
                reply = {"error": type(exc).__name__}
            reply.update({"api": "bridge/1", "id": call_id, "role": ident["role"]})
            wire = (
                json.dumps(reply, ensure_ascii=False, allow_nan=False).encode() + b"\n"
            )
            if len(wire) > LIMIT:
                raise ValueError("Oversize response")
            stream.buffer.write(wire)
            stream.flush()


if __name__ == "__main__":
    sys.addaudithook(deny_network)
    asyncio.run(serve())
