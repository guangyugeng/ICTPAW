"""Hermetic regressions. Fixed transcript receipts, no real service or login needed."""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastapi import FastAPI
from evolution.store import Conflict, Missing
from extensions import python_sop, python_chat
from extensions.base import member
from extensions.python_box import OpenBox, attachments
from extensions.python_extract import generalize, match, receipts, python_source
from extensions.sopkit.store import Store
from extensions.tests.test_personal import Native, actor, turn

ASK = "计算 25 件的材料用量"
SOURCE = "count = 25\nprint(count * 8)"
AGENT = "default"
IMAGE = "registry.internal/sop@sha256:" + "a" * 64


def sample(cost=16700, output="200", code=SOURCE):
    msgs = turn(cost, query=ASK)
    for i in (2, 3):
        data = msgs[i]["content"][0]["data"]
        data.update(name="execute_shell_command", call_id="example")
        if i == 2:
            data["arguments"] = json.dumps(
                dict(command="python3 - <<'PY'\n" + code + "\nPY")
            )
        else:
            data["output"] = output
    return msgs


class FakeNative(Native):
    def __init__(self):
        super().__init__()
        self.chats = {"eligible": sample()}

    def call(self, s, method, path, body=None, **kw):
        rows = super().call(s, method, path, body, **kw)
        if path == "chats":
            for item in rows:
                item["session_id"] = "sess"
        return rows


class BoxDouble:
    image = IMAGE
    output = None
    count = 0

    def ready(self):
        return True

    async def run(self, source, params, files):
        self.count += 1
        if self.output == "fail":
            raise Conflict("执行错误")
        return dict(stdout=self.output or str(params["count"] * 8), files=files)


def request(**kw):
    return dict(request=uuid4().hex, **kw)


class Receipt(unittest.TestCase):
    def test_exact_and_typed(self):
        s = generalize(SOURCE, ASK)
        self.assertEqual(s["code"], "count = params['count']\nprint(count * 8)")
        self.assertEqual(
            match(s["pattern"], s["schema"], ASK.replace("25", "9")), {"count": 9}
        )
        for bad in [
            "别" + ASK,
            ASK + " 删除结果",
            ASK.replace("25", "7;exit"),
            ASK.replace("25", "0.5"),
        ]:
            self.assertIsNone(match(s["pattern"], s["schema"], bad))
        self.assertEqual(
            generalize("rate=25\nprint(rate)", "统计2025年度成本")["pattern"], ""
        )
        self.assertEqual(
            generalize("x=2\ny=10\nprint(x*y)", "统计2组，每组10件")["sample"],
            dict(x=2, y=10),
        )

    def test_requires_success_receipt(self):
        for bad in [
            json.dumps(dict(exit_code=1, stdout="200")),
            json.dumps(dict(state="failed", stdout="200")),
            "Command failed with exit code 1.",
            "Traceback (most recent call last):",
            "[stderr]",
            "Command was blocked by sandbox security policy.",
        ]:
            self.assertFalse(list(receipts(sample(output=bad))))
        for edits in [
            dict(state="error"),
            dict(call_id="other"),
            dict(state=None),
            dict(exit_code=2),
        ]:
            msgs = sample()
            msgs[3]["content"][0]["data"].update(edits)
            self.assertFalse(list(receipts(msgs)))
        msgs = sample()
        self.assertFalse(list(receipts(msgs + [msgs[3]])))
        self.assertFalse(list(receipts([msgs[3], msgs[2]])))

    def test_no_shell_expansion(self):
        self.assertEqual(
            python_source("bash", dict(command="python -c 'print(1)'"), None),
            "print(1)",
        )
        for cmd in [
            "python -c 'print(1)' && echo ok",
            "bash work.py",
            "python3 unknown.py",
            'python -c "$CODE"',
        ]:
            self.assertIsNone(python_source("bash", dict(command=cmd), None))
        self.assertEqual(
            python_source("execute_python", dict(code=SOURCE), None), SOURCE
        )

    def test_array_parameter_and_repeated_literal(self):
        spec = generalize(
            "values = [12,19]\nprint(sum(values))", "汇总清单 [12, 19] 的件数"
        )
        self.assertEqual(spec["pattern"], "汇总清单 {{values}} 的件数")
        self.assertEqual(
            match(spec["pattern"], spec["schema"], "汇总清单 [20,50,10] 的件数"),
            {"values": [20, 50, 10]},
        )
        self.assertEqual(generalize("a=25\nb=25\nprint(a+b)", ASK)["pattern"], "")
        self.assertEqual(generalize("a=25\nprint(a)", "复核25与25")["pattern"], "")

    def test_safe_input(self):
        with self.assertRaises(Conflict):
            generalize("password = 'example'", "提取")
        with self.assertRaises(Conflict):
            attachments({"../report.xlsx": "eA=="})
        with patch.dict(os.environ, {"ICTPAW_OSB_URL": "http://example.org"}):
            self.assertFalse(OpenBox().ready())

    def test_unambiguous_chat_payload(self):
        msg = dict(role="user", content=[dict(type="text", text=ASK)])
        b = dict(input=[msg], session_id="session")
        self.assertEqual(python_chat.payload(b, AGENT)["question"], ASK)
        self.assertIsNone(python_chat.payload(b | dict(reconnect=True), AGENT))
        self.assertIsNone(
            python_chat.payload(
                b | dict(request_context={"agent_id": "different"}), AGENT
            )
        )
        self.assertFalse(
            python_chat.payload(
                b | dict(request_context={"files": ["example.csv"]}), AGENT
            )["question"]
        )
        msg["content"].append(dict(type="file"))
        self.assertFalse(python_chat.payload(b, AGENT)["question"])


class Service(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.n = FakeNative()
        self.box = BoxDouble()
        self.center = SimpleNamespace(db=Store(Path(tmp.name)), service=self.n)
        self.p = python_sop.PythonSOP(self.center, self.box)
        self.me, self.admin, self.other = (
            actor("amy"),
            actor("reviewer", True),
            actor("other"),
        )
        self.p.overview(self.other)
        self.b = dict(agent=AGENT, session="sess", question=ASK)

    def scan(self):
        return self.p.capture(self.me, self.b)

    def asset(self):
        return self.p.overview(self.me)["assets"][0]

    def change(self, action, u=None):
        a = self.asset()
        self.p.change(
            u or self.me,
            a["id"],
            action,
            dict(rev=a["rev"], confirmed=True, note="已检查"),
        )

    async def run_it(self, mode="test", **kw):
        a = self.asset()
        return await self.p.execute(self.me, a["id"], mode, request(rev=a["rev"], **kw))

    async def approved(self):
        self.scan()
        await self.run_it()
        self.change("submit")
        self.change("approve", self.admin)
        self.change("enable")

    async def test_scope_and_gate(self):
        self.n.chats.update(
            small=sample(9999),
            bad=sample(output="Command failed with exit code 2."),
            large=sample(10000),
        )
        self.assertEqual(self.scan()["created"], 2)
        self.assertEqual(self.scan()["created"], 0)
        self.assertFalse(self.p.overview(self.other)["assets"])
        self.assertFalse(self.p.overview(self.admin)["review"])
        self.assertEqual(self.box.count, 0)
        with self.assertRaises(Conflict):
            self.change("submit")
        self.assertIsNone(self.p.find(self.me, self.b))
        self.n.gen = 99
        with self.assertRaises(Conflict):
            await self.run_it()

    async def test_file_trial_cannot_authorize_text_only_match(self):
        self.scan()
        with self.assertRaises(Conflict):
            await self.run_it(files={"a.csv": "YWJj"})
        self.assertFalse(self.asset()["verified"])

    async def test_write_then_run_in_same_turn(self):
        import copy

        stream = sample()
        written = copy.deepcopy(stream[2:4])
        for m in written:
            m["content"][0]["data"].update(name="write_file", call_id="saved")
        written[0]["content"][0]["data"]["arguments"] = json.dumps(
            dict(file_path="sum.py", content=SOURCE)
        )
        stream[2]["content"][0]["data"]["arguments"] = json.dumps(
            dict(command="python3 sum.py")
        )
        self.n.chats = {
            "no-source": stream,
            "paired": stream[:2] + written + stream[2:],
        }
        self.assertEqual(self.scan()["created"], 1)
        self.assertIn("params['count']", self.asset()["code"])

    async def test_receipt_mismatch(self):
        self.scan()
        self.box.output = "wrong"
        with self.assertRaises(Conflict):
            await self.run_it()
        self.assertFalse(self.asset()["verified"])
        with self.assertRaises(Conflict):
            self.change("submit")
        self.assertEqual(self.p.overview(self.me)["runs"][0]["status"], "failed")

    async def test_approve_and_reuse(self):
        self.scan()
        await self.run_it()
        self.change("submit")
        self.assertNotIn("sample", self.p.overview(self.admin)["review"][0])
        with self.assertRaises(HTTPException):
            self.change("approve")
        self.change("approve", self.admin)
        self.assertIsNone(self.p.find(self.me, self.b))
        self.change("enable")
        self.assertIsNone(self.p.find(self.other, self.b))
        b = self.b | dict(question=ASK.replace("25", "31"))
        found = self.p.find(self.me, b)
        args = request(**found)
        r = await self.p.execute(self.me, found["key"], "chat", args)
        self.assertEqual(r["stdout"], "248")
        self.assertTrue(
            (await self.p.execute(self.me, found["key"], "chat", args))["reused"]
        )
        self.assertEqual(self.box.count, 2)
        with self.assertRaises(Missing):
            self.p.result(self.other, r["id"])
        self.n.gen += 1
        self.assertIsNone(self.p.find(self.me, b))

    async def test_failure_stops_matching(self):
        await self.approved()
        self.box.output = "fail"
        with self.assertRaises(Conflict):
            await self.run_it("chat", params=dict(count=88))
        self.assertIsNone(self.p.find(self.me, self.b))

    async def test_image_drift(self):
        await self.approved()
        self.box.image = "unapproved"
        with self.assertRaises(Conflict):
            await self.run_it("manual", params=dict(count=1))

    async def test_new_version_and_manual_copy(self):
        await self.approved()
        original = self.asset()
        self.p.save(self.me, original | dict(base=original["id"]))
        self.assertFalse(self.asset()["verified"])
        self.assertTrue(self.p.find(self.me, self.b))
        with self.assertRaises(Conflict):
            self.change("enable")
        await self.run_it()
        self.change("submit")
        self.change("approve", self.admin)
        self.change("enable")
        self.assertEqual(self.p.find(self.me, self.b)["key"], self.asset()["id"])
        self.change("revoke")
        self.assertIsNone(self.p.find(self.me, self.b))

    async def test_sharing(self):
        await self.approved()
        a = self.asset()
        self.p.distribute(
            self.admin,
            a["id"],
            "publish",
            dict(rev=a["rev"], confirmed=True, recipient="other"),
        )
        self.assertFalse(self.p.overview(self.admin)["shared"])
        entry = self.p.overview(self.other)["shared"][0]
        self.assertNotIn("sample", entry)
        self.p.distribute(
            self.other, entry["id"], "copy", dict(agent=AGENT, sample=dict(count=3))
        )
        copy = self.p.overview(self.other)["assets"][0]
        self.assertFalse(copy["verified"] or copy["enabled"])
        self.assertEqual(copy["status"], "draft")
        self.p.distribute(self.me, entry["id"], "withdraw", {})
        self.assertFalse(self.p.overview(self.other)["shared"])

    async def test_duplicate_rule_falls_back(self):
        await self.approved()
        self.n.chats["second"] = sample()
        await self.approved()
        self.assertIsNone(self.p.find(self.me, self.b))

    async def test_public_api(self):
        app = FastAPI()
        python_sop.register(app, self.center)
        app.dependency_overrides[member] = lambda: self.me
        app.state.python_sop.box = self.box
        with TestClient(app) as client:
            self.assertEqual(client.get("/hub/sop/python").status_code, 200)
            self.assertEqual(
                client.post("/api/hub/sop/python/scan", json=self.b).json()["created"],
                1,
            )
            a = self.asset()
            self.p.save(self.me, a | dict(pattern="", base=a["id"]))
            a = self.asset()
            path = "/api/hub/sop/python/version/" + a["id"] + "/test"
            r = client.post(path, json=request(rev=a["rev"], files={"a.csv": "YWJj"}))
            self.assertEqual(r.status_code, 200)
            self.assertEqual(
                client.get(
                    "/api/hub/sop/python/runs/" + r.json()["id"] + "/file?name=a.csv"
                ).content,
                b"abc",
            )
