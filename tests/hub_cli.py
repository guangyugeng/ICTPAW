"""Start the installed Hub on a disposable loopback port and verify HTTP routes."""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen(
        [
            str(Path(sys.executable).parent / "qwenpaw"),
            "hub",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=dict(
            os.environ,
            PATH=str(Path(sys.executable).parent) + ":" + os.environ["PATH"],
            QWENPAW_WORKING_DIR=temp + "/work",
            QWENPAW_HUB_DIR=temp + "/hub",
            QWENPAW_TELEMETRY_DISABLED="true",
            QWENPAW_SECRET_DIR=temp + "/secret",
        ),
    )
    base = "http://127.0.0.1:" + str(port)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for i in range(180):
            if p.poll() is not None:
                raise RuntimeError("exited")
            try:
                resp = client.open(base + "/hub/sop", timeout=1)
                assert "SOP 工作流" in resp.read().decode()
                break
            except urllib.error.URLError:
                time.sleep(0.25)
        else:
            raise RuntimeError("timeout")
        assert b"/hub/sop/entry.js" in client.open(base + "/").read()
        try:
            client.open(base + "/api/hub/sop")
        except urllib.error.HTTPError as e:
            assert e.code == 401
        else:
            raise RuntimeError("no auth")
        print("Hub CLI PASS")
    finally:
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=20)
