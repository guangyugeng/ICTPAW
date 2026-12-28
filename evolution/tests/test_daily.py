"""Daily queue invariants. Synthetic native events, a temporary DB, no network."""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from evolution.daily import Daily
from evolution.native import LOCAL, Runtime, clean, segment, turns, uid
from evolution.store import Conflict, Store


def messages(when, n=1, status="completed", query="决议进度", answer="会议通过"):
    stamp = when.isoformat()
    end = (when + timedelta(seconds=2)).isoformat()
    pos = {"qwenpaw_transcript_position": {"turn_id": str(n), "turn_seq": n}}

    def msg(role, kind, part, **meta):
        return dict(
            role=role, type=kind, content=[part], metadata=dict(pos, timestamp=stamp, **meta)
        )

    user = msg(
        "user", "message", dict(type="text", text=query), qwenpaw_turn_state={"status": status}
    )
    if status == "failed":
        user["metadata"]["qwenpaw_turn_state"].update(
            finished_at=end, error=dict(code="MODEL_EXECUTION_ERROR", message="private")
        )
        return [user]
    return [
        user,
        msg("assistant", "reasoning", dict(type="text", text="hidden")),
        msg(
            "assistant",
            "plugin_call",
            dict(data=dict(name="get_current_time", arguments="private")),
            name="assistant",
        ),
        msg(
            "tool",
            "plugin_call_output",
            dict(data=dict(name="get_current_time", output="private", state="success")),
        ),
        msg(
            "assistant",
            "message",
            dict(type="text", text=answer),
            finished_at=end,
            usage=dict(total_tokens=900),
            qwenpaw_turn_usage=dict(
                usage=dict(prompt_tokens=12000, completion_tokens=1, total_tokens=12001)
            ),
        ),
    ]


class Parsing(unittest.TestCase):
    def test_only_finished_turns_and_correct_day(self):
        before = datetime(2026, 12, 27, 15, 59, 59, tzinfo=timezone.utc)
        rows = list(
            turns(
                "s",
                {"id": "c"},
                [None, {"metadata": 42}]
                + messages(before)
                + messages(before, 2, "running")
                + messages(before, 3, "failed"),
            )
        )
        self.assertEqual(len(rows), 2)
        row, failed = rows
        self.assertEqual(
            (row["day"], row["seq"], row["tokens"], row["calls"]), ("2026-12-28", 1, 12001, 1)
        )
        self.assertEqual(row["tools"][0]["name"], "get_current_time")
        self.assertIn("用量较高", row["labels"])
        self.assertIsNone(failed["tokens"])
        self.assertIn("运行异常", failed["labels"])
        self.assertIn("无文本答复", failed["labels"])
        self.assertNotRegex(json.dumps(rows), "private|hidden|arguments")
        self.assertEqual(failed["error"], "MODEL_EXECUTION_ERROR")

    def test_mask(self):
        for raw in [
            "Authorization: Bearer fictionalvalue",
            "Authorization: Basic c2FtcGxl",
            "token=example",
            "邮箱 demo@example.org",
            "13900000000",
            "https://example.test/?x=sensitive",
            "密码：示例",
        ]:
            self.assertIn("[已隐藏]", clean(raw))
            self.assertNotRegex(
                clean(raw), "fictionalvalue|c2FtcGxl|example|13900000000|sensitive|示例"
            )
        for value in ["../a", "x/y", "%2f", ".", "url?args", ""]:
            with self.assertRaises(ValueError):
                segment(value)

    def test_private_model_targets(self):
        native = Runtime.__new__(Runtime)
        native.catalog = Mock()
        native.catalog.member_catalog.return_value = {
            "revision": 1,
            "models": [
                {"id": i, "name": i}
                for i in ["10.1.1.1", "127.0.0.1", "example.org", "169.254.169.254", "8.8.8.8"]
            ],
        }
        native.catalog.resolve.side_effect = lambda user, mid: (
            None,
            None,
            {"base_url": "http://" + mid},
        )
        self.assertEqual([x["id"] for x in native.models("a")], ["10.1.1.1", "127.0.0.1"])


class Feed:
    def __init__(self):
        self.when = datetime.now(LOCAL) - timedelta(minutes=6)
        self.chats = {"a": messages(self.when)}
        self.deployed = {}
        self.fail = False

    def context(self, rid, agent):
        return dict(
            runtime=rid, agent=agent, id=uid(rid, agent), owner="member", tenant="default"
        )

    def agents(self, rid):
        return [dict(id="default", name="示例")]

    def username(self, owner):
        return owner

    def history(self, s, chat):
        return self.chats[chat["id"]]

    def models(self, user):
        return [dict(id="internal", revision=1)]

    async def infer(self, *args):
        return dict(text="待核", tokens=9)

    def call(self, s, method, path, body=None, **opts):
        if path == "chats":
            return [
                dict(id=k, updated_at=(self.when + timedelta(seconds=len(v))).isoformat())
                for k, v in self.chats.items()
            ]
        if path == "skills":
            self.deployed[body["name"]] = dict(
                name=body["name"], content=body["content"], enabled=False, preload=False
            )
            return dict(created=True, name=body["name"])
        name = path.split("/")[1]
        val = self.deployed.get(name)
        if method == "GET":
            return val
        if method == "PUT":
            val.update(body)
        elif path.endswith("/enable"):
            val["enabled"] = True
            if self.fail:
                raise Conflict("unconfirmed")
        else:
            val["enabled"] = False
        return val


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.feed = Feed()
        self.daily = Daily(
            SimpleNamespace(db=Store(tmp.name), authorized=lambda u: u != "disabled"), self.feed
        )
        self.sid = self.daily.watch("a", dict(runtime="personal", agent="default"))["id"]
        self.daily.sync()
        self.key = self.queue()[0]["id"]

    def queue(self, **kwargs):
        return self.daily.inbox("a", day="all", **kwargs)["items"]

    def candidate(self, base_ok=False):
        body = dict(
            title="会议",
            rule="核对材料",
            probe="验收通过了吗",
            must="待核",
            expected="待核",
            version=1,
            model=self.feed.models("a")[0],
        )

        def judge(rows):
            for row in rows:
                row["candidate"]["ok"] = True
                row["base"]["ok"] = base_ok
            return dict(slot="test")

        with patch.object(self.daily, "judge", judge):
            result = asyncio.run(self.daily.evaluate("a", self.key, body))
        return result["changes"][0]["id"]

    def test_no_gain_does_not_publish(self):
        rid = self.candidate(base_ok=True)
        row = self.daily.detail(self.key)
        self.assertEqual(row["state"], "blocked")
        self.assertIn("基线", row["changes"][0]["result"]["reason"])
        with self.assertRaises(Conflict):
            self.daily.decide("b", rid, dict(action="publish", note="不能通过"))
        self.assertFalse(self.feed.deployed)

    def test_bounded_sync_and_revocation(self):
        self.feed.chats.update({str(i): messages(self.feed.when) for i in range(103)})
        first = self.daily.sync()
        self.assertEqual(first["added"], 100)
        self.assertTrue(first["warnings"])
        self.assertEqual(self.daily.sync()["added"], 3)
        self.assertEqual(len(self.queue(offset=80)), 24)
        self.assertEqual(self.daily.sync()["added"], 0)
        self.daily.center.authorized = lambda _: False
        self.feed.chats["new"] = messages(self.feed.when)
        stopped = self.daily.sync()
        self.assertTrue(stopped["warnings"])
        self.assertEqual(stopped["added"], 0)

    def test_delayed_release_guards(self):
        rid = self.candidate()
        approval = dict(action="publish", note="复核")
        self.daily.watch("a", dict(id=self.sid, enabled=False))
        with self.assertRaises(Conflict):
            self.daily.decide("b", rid, approval)
        self.daily.watch("a", dict(id=self.sid, enabled=True))
        with patch.object(self.feed, "models", return_value=[dict(id="internal", revision=2)]):
            with self.assertRaises(Conflict):
                self.daily.decide("b", rid, approval)
        self.daily.decide("b", rid, dict(action="reject", note="模型已变更"))
        self.assertEqual(self.daily.detail(self.key)["state"], "rejected")
        self.assertFalse(self.feed.deployed)

    def test_deferred_sync_and_multiturn(self):
        self.assertEqual(self.daily.sync()["added"], 0)
        self.daily.watch("a", dict(id=self.sid, enabled=False))
        self.feed.chats["a"] += messages(
            self.feed.when + timedelta(seconds=10), 2, query="错了，请重新做"
        )
        self.assertEqual(self.daily.sync()["added"], 0)
        self.daily.watch("a", dict(id=self.sid, enabled=True))
        with patch.object(self.daily.stop, "wait", side_effect=[False, True]) as tick:
            self.daily.loop()
            tick.assert_called_with(60)
        self.assertEqual(len(self.queue(flag="用户纠正")), 1)
        self.assertEqual(len(self.daily.detail(self.key)["thread"]), 2)
        self.assertEqual(len(self.queue(source="others")), 0)
        self.assertEqual(self.daily.sync()["added"], 0)

    def test_after_release_verification_scope(self):
        rid = self.candidate()
        req = dict(action="publish", note="人工核对")
        with self.assertRaises(Conflict):
            self.daily.decide("a", rid, req)
        self.daily.decide("b", rid, req)
        result = dict(action="verify", note="评审", ok=True)
        self.feed.chats.update(
            previous=messages(self.feed.when),
            second=messages(datetime.now(LOCAL), 2),
            failed=messages(datetime.now(LOCAL), 1, "failed"),
        )
        self.daily.watch("a", dict(runtime="other", agent="default"))
        self.daily.sync()
        for r in self.queue():
            with self.assertRaises(Conflict):
                self.daily.decide("b", rid, dict(result, followup=r["id"]))
        self.feed.chats["later"] = messages(datetime.now(LOCAL))
        self.daily.sync()
        rev = self.daily.detail(self.key)["changes"][0]
        follow = next(r for r in rev["next"] if self.daily.detail(r["id"])["chat"] == "later")
        self.daily.decide("b", rid, dict(result, followup=follow["id"]))
        row = self.daily.detail(self.key)
        self.assertIsNone(row["feedback"])
        self.assertEqual(row["changes"][0]["checks"][0]["feedback"]["value"], "like")

    def test_recover_and_protect_manual_changes(self):
        rid = self.candidate()
        self.feed.fail = True
        with self.assertRaises(Conflict):
            self.daily.decide("b", rid, dict(action="publish", note="复核"))
        self.assertEqual(self.daily.detail(self.key)["changes"][0]["state"], "attention")
        deployed = next(iter(self.feed.deployed.values()))
        prior = deployed["content"]
        deployed["content"] = "other"
        req = dict(action="recover", note="恢复")
        with self.assertRaises(Conflict):
            self.daily.decide("b", rid, req)
        self.assertEqual(deployed["content"], "other")
        deployed["content"] = prior
        self.daily.decide("b", rid, req)
        self.assertFalse(deployed["enabled"] or deployed["preload"])
        self.assertEqual(self.daily.detail(self.key)["state"], "withdrawn")
