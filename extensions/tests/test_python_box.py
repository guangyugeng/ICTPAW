"""Drive the pinned SDK over a simulated server, including cleanup and policy failures."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from evolution.store import Conflict
from extensions import python_chat
from extensions.python_box import OpenBox
from extensions.tests.test_python_sop import ASK, IMAGE, SOURCE


class SandboxProtocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        key = Path(temp.name) / "key"
        key.write_text("temporary-test")
        self.enterContext(
            patch.dict(
                os.environ,
                ICTPAW_OSB_KEY_FILE=str(key),
                ICTPAW_OSB_URL="http://127.0.0.1:19999",
                ICTPAW_OSB_IMAGE=IMAGE,
                ICTPAW_OSB_RUNTIME="docker",
            )
        )
        self.enterContext(
            patch(
                "extensions.python_box.AsyncHTTPTransport",
                return_value=httpx.MockTransport(self.handle),
            )
        )
        self.calls = []
        self.action = "deny"
        self.enforcement = "dns+nft"
        self.output = dict(ok=True, stdout="200\n", files={})

    async def handle(self, req):
        raw = await req.aread()
        path = req.url.path
        self.calls.append((req.method, path))
        if req.method == "DELETE":
            return httpx.Response(204)
        if path.endswith("/sandboxes"):
            self.config = json.loads(raw)
            return httpx.Response(
                202,
                json=dict(
                    id="test",
                    status={"state": "Running"},
                    createdAt="2026-12-30T02:31:00Z",
                    entrypoint=["tail", "-f", "/dev/null"],
                ),
            )
        if "/endpoints/" in path:
            return httpx.Response(200, json={"endpoint": "127.0.0.1:19999/exec"})
        if path.endswith("/ping"):
            return httpx.Response(200, json={})
        if path.endswith("/policy"):
            return httpx.Response(
                200,
                json={
                    "policy": {"defaultAction": self.action, "egress": []},
                    "mode": "deny_all",
                    "enforcementMode": self.enforcement,
                },
            )
        if path.endswith("/files/upload"):
            self.payload = raw
            return httpx.Response(200, json={})
        if path.endswith("/command"):
            self.command = json.loads(raw)
            return httpx.Response(
                200,
                text='data: {"type":"execution_complete","timestamp":1,"execution_time_in_millis":10}\n\n',
                headers={"content-type": "text/event-stream"},
            )
        if path.endswith("/files/download"):
            return httpx.Response(200, json=self.output)
        raise AssertionError(path)

    async def test_disposable_docker_box(self):
        result = await OpenBox().run(SOURCE, {}, {})
        self.assertEqual(result["stdout"], "200\n")
        self.assertEqual(self.config["networkPolicy"]["defaultAction"], "deny")
        self.assertFalse(self.config.get("secureAccess"))
        self.assertNotIn("volumes", self.config)
        self.assertIn(b"count = 25", self.payload)
        self.assertNotIn(b"temporary-test", self.payload)
        self.assertNotIn("count", self.command["command"])
        self.assertIn("/opt/sop/worker.py", self.command["command"])
        self.assertEqual(self.calls[-1], ("DELETE", "/v1/sandboxes/test"))

    async def test_refuse_weak_isolation_before_upload(self):
        with patch.dict(os.environ, ICTPAW_OSB_RUNTIME="kubernetes"):
            for mode, action in [("dns", "deny"), ("dns+nft", "allow"), (None, "deny")]:
                self.enforcement, self.action = mode, action
                with self.assertRaises(Conflict):
                    await OpenBox().run(SOURCE, {}, {})
                self.assertTrue(self.config["secureAccess"])
                self.assertFalse(hasattr(self, "payload"))
                self.assertEqual(self.calls[-1], ("DELETE", "/v1/sandboxes/test"))

    async def test_cleanup_after_worker_error(self):
        self.output = dict(ok=False, error="python")
        with self.assertRaises(Conflict):
            await OpenBox().run(SOURCE, {}, {})
        self.assertEqual(self.calls[-1], ("DELETE", "/v1/sandboxes/test"))


class Gateway(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        self.calls = []
        self.forwarded = []
        self.hit = True
        self.fail = False
        self.enterContext(
            patch.dict(os.environ, ICTPAW_PYTHON_CHAT="1", ICTPAW_PYTHON_CAPTURE="1")
        )
        self.enterContext(patch.object(python_chat, "internal", self.internal))

        @app.post("/api/{path:path}")
        async def post(request: Request):
            response, after = await python_chat.route_chat(request, self)
            if response is not None:
                return response
            self.forwarded.append(await request.json())
            return JSONResponse({"model": True}, background=after)

        self.client = self.enterContext(
            TestClient(app, headers={"Authorization": "Bearer test"})
        )
        self.data = {
            "input": [dict(role="user", content=ASK)],
            "session_id": "case",
            "stream": True,
        }

    def healthy(self, name):
        return name == "sop"

    async def internal(self, action, auth, data, timeout):
        self.calls.append(action)
        if action == "find":
            return dict(key="asset", rev=2) if self.hit else {}
        if self.fail:
            raise Conflict("test failure")
        return dict(stdout="200", id="result")

    def test_sse_instead_of_upstream(self):
        response = self.client.post("/api/agents/default/console/chat", json=self.data)
        self.assertEqual(response.headers["x-ictpaw-sop"], "python")
        packets = [
            json.loads(s[6:])
            for s in response.text.splitlines()
            if s.startswith("data: ")
        ]
        self.assertEqual(packets[-1]["status"], "completed")
        self.assertEqual(packets[-1]["session_id"], "case")
        self.assertIn("200", packets[-1]["output"][0]["content"][0]["text"])
        self.assertEqual(self.calls, ["find", "invoke"])
        self.assertFalse(self.forwarded)

    def test_failure_does_not_spend_model_tokens(self):
        self.fail = True
        r = self.client.post("/api/console/chat", json=self.data)
        self.assertIn("执行未完成", r.text)
        self.assertFalse(self.forwarded)

    def test_miss_preserves_body_then_scans(self):
        self.hit = False
        self.client.post("/api/console/chat", json=self.data)
        self.assertEqual(self.calls, ["find", "capture"])
        self.assertEqual(self.forwarded, [self.data])
        self.client.post(
            "/api/console/chat", json=self.data, headers={"x-ictpaw-skip-sop": "1"}
        )
        self.assertEqual(self.calls, ["find", "capture"])
        self.assertEqual(len(self.forwarded), 2)
