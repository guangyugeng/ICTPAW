"""Governance tests with native transcript events, isolated users and temporary SQLite."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from evolution.native import LOCAL, uid
from evolution.store import Conflict, Missing, Store, now
from evolution.tests.test_daily import Feed, messages
from extensions.personal import Personal


def actor(name, admin=False):
    return SimpleNamespace(username=name, user_id=uid(name), is_admin=admin)


def turn(cost, seq=1, *, query="核对成员项目进度", later=False):
    at = datetime.now(LOCAL) + timedelta(seconds=(3 if later else -42) + seq * 3)
    rows = messages(at, seq, query=query)
    rows[-1]["metadata"]["qwenpaw_turn_usage"]["usage"] = dict(
        total_tokens=cost,
        prompt_tokens=cost - 2,
        completion_tokens=2,
        cache_read_tokens=13,
    )
    return rows


class Native(Feed):
    def __init__(self):
        super().__init__()
        self.chats = {"a": turn(4600) + turn(5400, 2, query="确认这张私有进度表")}
        self.gen = 1
        self.notes = {}

    def list(self, owner):
        return [
            SimpleNamespace(
                owner_user_id=owner,
                runtime_id=owner,
                state=SimpleNamespace(value="running"),
            )
        ]

    def context(self, rid, agent):
        return dict(
            runtime=rid,
            agent=agent,
            id=uid(rid, agent, self.gen),
            owner=rid,
            tenant=rid,
        )

    def call(self, s, method, path, body=None, **kw):
        if path == "workspace/running-config":
            return dict(
                memory_manager_backend="remelight",
                reme_light_memory_config=dict(memory_search_enabled=True),
            )
        if path.startswith("workspace/memory/"):
            key = (s["owner"], path)
            if method == "PUT":
                self.notes[key] = body
            return self.notes.get(key)
        return super().call(s, method, path, body, **kw)


class PersonalFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.n = Native()
        self.p = Personal(Store(tmp.name), self.n)
        self.me, self.peer, self.admin = actor("amy"), actor("jo"), actor("root", True)
        for user in (self.me, self.peer, self.admin):
            self.p.overview(user)

    def view(self, user=None):
        return self.p.overview(user or self.me)

    def pick(self, key="a"):
        return next(
            v for v in self.p.scan(self.me, "default", 0)["items"] if v["chat"] == key
        )

    def generate(self):
        return self.p.generate(self.me, self.pick())["id"]

    def asset(self, k):
        return next(a for a in self.view()["assets"] if a["kind"] == k)

    def enable(self, k):
        a = self.asset(k)
        self.p.apply(self.me, a["id"], dict(confirmed=True, rev=a["rev"]))
        return self.asset(k)

    def test_threshold_and_forged_totals(self):
        self.n.chats["b"] = turn(9999)
        self.n.chats["c"] = turn(10001)
        self.assertEqual(self.pick()["tokens"], 10000)
        self.assertEqual(self.pick()["count"], 2)
        self.assertTrue(self.pick()["eligible"] and self.pick("c")["eligible"])
        with self.assertRaises(Conflict):
            self.p.generate(self.me, self.pick("b") | dict(tokens=99999, eligible=True))
        stale = self.pick()
        self.n.chats["a"] += turn(300, 3)
        with self.assertRaises(Conflict):
            self.p.generate(self.me, stale)
        self.assertFalse(self.view()["assets"])

    def test_ambiguous_usage(self):
        bad = turn(12000)
        bad[-1]["metadata"]["qwenpaw_turn_usage"]["usage"]["completion_tokens"] = 5
        self.n.chats.update(
            b=turn(12000, 2),
            c=bad,
            d=turn(15000) + messages(datetime.now(LOCAL), 2, "running"),
            e=turn(12000) + messages(datetime.now(LOCAL), 2, "failed"),
            f=turn(0),
        )
        self.n.chats["no_meter"] = turn(12000)
        del self.n.chats["no_meter"][-1]["metadata"]["qwenpaw_turn_usage"]
        self.assertEqual(self.p.scan(self.me, "default", 0)["skipped"], 6)

    def test_duplicate_and_personal_scope(self):
        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(len(set(pool.map(lambda _: self.generate(), range(3)))), 1)
        self.assertEqual(len(self.view()["assets"]), 3)
        self.assertFalse(
            self.n.deployed or self.n.notes or self.view(self.admin)["managed"]
        )
        self.assertNotIn("private", json.dumps(self.view()))
        self.n.gen += 1
        with self.assertRaises(Conflict):
            self.enable("skill")

    def test_edit_and_recover(self):
        self.generate()
        a = self.asset("skill")
        b = dict(rev=a["rev"], title="修订", body="先核对日期")
        self.p.save(self.me, a["id"], b)
        with self.assertRaises(Conflict):
            self.p.save(self.me, a["id"], b)
        with self.assertRaises(Missing):
            self.p.save(self.admin, a["id"], b)
        self.n.fail = True
        with self.assertRaises(Conflict):
            self.enable("skill")
        self.assertEqual(self.asset("skill")["status"], "uncertain")
        self.n.fail = False
        self.enable("skill")
        self.enable("skill")
        self.assertEqual(len(self.n.deployed), 1)
        self.assertFalse(next(iter(self.n.deployed.values()))["preload"])

    def test_user_publication_and_revocation(self):
        self.generate()
        a = self.enable("skill")
        b = dict(
            title="核对方法",
            body="按确认的节点核查进度",
            audience="jo",
            rev=a["rev"],
            confirmed=True,
        )
        with self.assertRaises(Missing):
            self.p.publish(self.peer, a["id"], b)
        pub = self.p.publish(self.me, a["id"], b)["id"]
        self.assertFalse(self.view(self.admin)["catalog"])
        self.assertEqual(self.view(self.peer)["catalog"][0]["body"], b["body"])
        with self.assertRaises(Missing):
            self.p.adopt(self.admin, pub, dict(agent="default"))
        self.p.adopt(self.peer, pub, dict(agent="default"))
        self.assertTrue(self.p.adopt(self.peer, pub, dict(agent="default"))["reused"])
        copy = self.view(self.peer)["assets"][0]
        self.assertEqual((copy["owner"], copy["status"]), (self.peer.user_id, "draft"))
        with self.assertRaises(Conflict):
            self.p.publish(self.peer, copy["id"], b | dict(rev=copy["rev"]))
        self.p.revoke(self.admin, pub)
        self.assertFalse(self.view(self.peer)["catalog"])
        self.assertEqual(len(self.view(self.peer)["assets"]), 1)
        with self.assertRaises(Missing):
            self.p.adopt(self.peer, pub, dict(agent="default"))

    def test_admin_publication_and_private_memory(self):
        self.generate()
        a = self.enable("memory")
        self.assertIn("私有进度表", a["body"])
        self.assertNotIn(
            "私有进度表", json.dumps(self.view(self.admin), ensure_ascii=False)
        )
        b = dict(
            title="共享约定",
            body="仅保留核对规则",
            audience="*",
            rev=a["rev"],
            confirmed=True,
        )
        with self.assertRaises(Conflict):
            self.p.publish(self.me, a["id"], b)
        with self.assertRaises(Conflict):
            self.p.publish(self.me, a["id"], b | dict(all=True, body=a["body"]))
        pub = self.p.publish(self.admin, a["id"], b | dict(all=True))["id"]
        self.assertEqual(self.view(self.peer)["catalog"][0]["body"], b["body"])
        self.assertEqual(len(self.n.notes), 1)
        self.p.revoke(self.me, pub)
        self.assertFalse(self.view(self.peer)["catalog"])

    def test_shared_offer_is_not_a_publication(self):
        self.generate()
        a = self.enable("memory")
        b = dict(
            title="仅公开格式要求",
            body="结果保留编号和数量",
            confirmed=True,
            rev=a["rev"],
        )
        with self.assertRaises(Missing):
            self.p.offer(self.admin, a["id"], b)
        self.p.offer(self.me, a["id"], b)
        admin = self.view(self.admin)["managed"][0]
        self.assertEqual(admin["shared_body"], b["body"])
        self.assertNotIn("私有进度表", str(admin))
        self.assertFalse(self.view(self.peer)["catalog"])
        self.p.offer(
            self.me, a["id"], dict(rev=admin["rev"], remove=True, confirmed=True)
        )
        self.assertIsNone(self.view(self.admin)["managed"][0]["shared_body"])
        with self.assertRaises(Conflict):
            self.p.publish(
                self.admin, a["id"], b | dict(rev=admin["rev"], audience="jo")
            )

    def test_checklist(self):
        self.generate()
        a = self.enable("sop")
        self.assertEqual(a["installed"], "checklist")
        for i in range(len(a["body"].splitlines())):
            self.p.step(self.me, a["id"], dict(step=i, runs=0))
        self.assertEqual(self.asset("sop")["runs"], 1)
        with self.assertRaises(Conflict):
            self.p.step(self.me, a["id"], dict(step=0, runs=0))

    def test_net_savings_and_cost(self):
        def model(info, rows, meter):
            meter(dict(total=408))
            return dict(skill="核对", memory="格式", sop="确认")

        b = self.pick() | dict(refine=True)
        with (
            patch("evolution.model.identity"),
            patch("extensions.personal.refine", side_effect=model) as api,
        ):
            key = self.p.generate(self.me, b)["id"]
            self.p.generate(self.me, b)
            api.assert_called_once()
        self.enable("skill")
        self.n.chats["later"] = turn(3400, later=True)
        proof = self.pick("later") | dict(
            quality=True, equivalent=True, note="规模和输出相同", tokens=1
        )
        with self.assertRaises(Missing):
            self.p.prove(self.peer, key, proof)
        self.p.prove(self.me, key, proof)
        with self.assertRaises(Conflict):
            self.p.prove(self.me, key, proof)
        self.n.chats["failed"] = turn(2300, later=True)
        self.p.prove(
            self.me,
            key,
            self.pick("failed")
            | dict(quality=False, equivalent=True, note="输出有遗漏"),
        )
        self.assertEqual(self.view()["flows"][0]["net"], 10000 - 3400 - 2300 - 408)

    def test_unknown_model_cost(self):
        with (
            patch("evolution.model.identity"),
            patch("extensions.personal.refine", side_effect=RuntimeError()),
        ):
            self.p.generate(self.me, self.pick() | dict(refine=True))
        self.assertIsNone(self.view()["flows"][0]["cost"])
        self.assertEqual(len(self.view()["assets"]), 3)

    def test_direct_runs_bound_to_owner_and_version(self):
        self.n.chats["a"] = turn(16000, query="已发布零件的未排产差集")
        key = self.generate()
        with patch("extensions.personal.call", return_value=dict(version="v1")):
            self.enable("sop")
        proof = dict(
            quality=True, equivalent=True, note="差集和数量相符", run="r", direct=True
        )
        with patch(
            "extensions.personal.call", return_value=[dict(id="r", created=now() + 1)]
        ) as get:
            with self.assertRaises(Missing):
                self.p.sop_runs(self.peer, key)
            with self.assertRaises(Conflict):
                self.p.prove(self.me, key, proof | dict(run="bogus"))
            self.p.prove(self.me, key, proof)
            self.assertEqual(get.call_args[0][2]["version"], "v1")
            with self.assertRaises(Conflict):
                self.p.prove(self.me, key, proof)
        self.assertEqual(self.view()["flows"][0]["net"], 16000)
