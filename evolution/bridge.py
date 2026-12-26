"""Offline control plane for isolated local adapters. Standard library only."""

import json
import os
import select
import signal
import subprocess
import tempfile
import time
from uuid import uuid4

from .slots import digest, directory, encode, inspect_slot, require

METHODS = {"sop": "move", "paw": "invoke", "judge": "grade", "etch": "mine"}
LIMIT = 262144


def labels(pins):
    return {role: p["slot"] for role, p in pins.items()}


class Worker:
    """One outstanding request per worker. A timeout invalidates the process."""

    def __init__(self, ref, role, check):
        self.check = check
        self.role = role
        self.ref = ref
        folder = directory(ref["slot"])
        self.tmp = tempfile.TemporaryDirectory(prefix="bridge-")
        work = self.tmp.name
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": work,
            "LANG": "C.UTF-8",
            "TMPDIR": work,
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "EVO_SKILL_TIMEOUT": os.getenv("EVO_SKILL_TIMEOUT", "180"),
            "QWENPAW_TELEMETRY_DISABLED": "true",
            "QWENPAW_DEPENDENCY_STATE_DIR": work + "/deps",
            "QWENPAW_WORKING_DIR": work + "/work",
            "QWENPAW_HUB_DIR": work + "/hub",
            "QWENPAW_SECRET_DIR": work + "/secret",
        }
        debug = os.getenv("BRIDGE_DEBUG") == "1"
        if debug:
            env["BRIDGE_DEBUG"] = "1"
        self.p = subprocess.Popen(
            [str(folder / "venv/bin/python"), "-I", "-B", str(folder / "transport.py")],
            env=env,
            cwd=work,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None if debug else subprocess.DEVNULL,
            bufsize=0,
            start_new_session=True,
        )
        try:
            self.ident = self.rpc(
                "hello", {}, int(os.getenv("EVO_START_TIMEOUT", "180"))
            )
            expected = inspect_slot(ref["slot"])["spec"]
            info = self.ident
            require(
                [
                    info["role"],
                    info["distribution"],
                    info["version"],
                    info["python"].rsplit(".", 1)[0],
                ]
                == expected
                and METHODS[role] in info["methods"],
                "Handshake failed",
            )
        except BaseException:
            self.close()
            raise

    def rpc(self, op, data, timeout=90):
        request_id = uuid4().hex
        wire = (
            encode(
                dict(api="bridge/1", role=self.role, id=request_id, op=op, data=data)
            ).encode()
            + b"\n"
        )
        require(len(wire) <= LIMIT, "Request too large")
        remaining = memoryview(wire)
        deadline = time.monotonic() + timeout

        def wait_ready(read, write):
            while True:
                seconds = deadline - time.monotonic()
                if seconds <= 0:
                    raise TimeoutError(self.role)
                readable, writable, _ = select.select(
                    read, write, [], min(0.5, seconds)
                )
                if readable or writable:
                    return
                self.check()

        while remaining:
            wait_ready([], [self.p.stdin])
            remaining = remaining[os.write(self.p.stdin.fileno(), remaining[:4096]) :]
        response = bytearray()
        while not response.endswith(b"\n"):
            wait_ready([self.p.stdout], [])
            chunk = os.read(self.p.stdout.fileno(), 8192)
            if not chunk:
                raise RuntimeError(
                    f"{self.role} stopped during {op}, check slot and interpreter"
                )
            response.extend(chunk)
            require(len(response) <= LIMIT, "Reply too large")
        reply = json.loads(response)
        require(
            (reply["id"], reply["api"], reply["role"])
            == (request_id, "bridge/1", self.role),
            "Reply identity or protocol mismatch",
        )
        if "error" in reply:
            raise ValueError(f"{self.role}/{op} rejected request ({reply['error']})")
        require(isinstance(reply["result"], dict), "Invalid result")
        return reply["result"]

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.p.wait()
        self.p.stdout.close()
        self.tmp.cleanup()


class Pool:
    def __init__(self):
        self.workers = {}
        self.check = lambda: None

    def get(self, role, ref):
        slot = ref["slot"]
        spec = inspect_slot(slot)
        require(
            role == spec["spec"][0] and digest(spec) == ref["digest"], "Slot mismatch"
        )
        if slot in self.workers and self.workers[slot].p.poll() is not None:
            self.workers.pop(slot).close()
        if slot not in self.workers:
            self.workers[slot] = Worker(ref, role, lambda: self.check())
        w = self.workers[slot]
        require(w.ref == ref and w.role == role, "Worker changed")
        return w

    def call(self, pins, role, **data):
        return self.invoke(pins, role, METHODS[role], data)

    def invoke(self, pins, role, method, data, timeout=90):
        ref = pins[role]
        w = self.get(role, ref)
        try:
            require(
                method in w.ident["methods"],
                "Adapter does not implement requested operation",
            )
            return w.rpc(method, data, timeout)
        except BaseException:
            self.workers.pop(ref["slot"]).close()
            raise

    def close(self):
        for worker in self.workers.values():
            worker.close()
        self.workers.clear()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
