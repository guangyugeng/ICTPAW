"""Real upstream modules and deterministic Hub doubles for queue boundary checks."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evolution import partners
from evolution.daily import Daily
from evolution.native import LOCAL
from evolution.store import Conflict, Store
from evolution.tests.test_daily import Feed, messages


class AutoFeed(Feed):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.good = True

    async def infer(self, user, model, prompt, question, ref):
        self.calls.append((prompt, question))
        if "审阅人" in prompt:
            return dict(text="遇到未出示书面凭证的情况，请只回答待核。", tokens=12)
        return dict(text="待核" if "适用范围" in prompt and self.good else "通过", tokens=9)


class Automation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.feed = AutoFeed()
        self.hub = SimpleNamespace(db=Store(tmp.name), authorized=lambda uid: uid != "disabled")
        self.d = Daily(self.hub, self.feed)
        self.p = self.d.pilot
        self.sid = self.d.watch("editor", dict(runtime="personal", agent="default"))["id"]
        self.d.sync()
        self.key = self.d.inbox("editor", day="all")["items"][0]["id"]
        self.cfg = dict(
            source=self.sid,
            keyword="决议",
            model=self.feed.models("editor")[0],
            minute=0,
            title="会议决议复核",
            must="待核",
            avoid="已完成",
            probe="验收单 17 未签字，如何标记？",
            expected="待核",
            version=1,
        )
        self.d.judge = self.judge

    @staticmethod
    def judge(rows, **kwargs):
        for row in rows:
            for v in ("base", "candidate"):
                row[v]["ok"] = row["must"] in row[v]["text"] and row["avoid"] not in row[v]["text"]
        return dict(slot="unit")

    def status(self):
        return self.d.detail(self.key)["auto"][0]

    async def test_platform_threshold_counts_only_the_selected_chat(self):
        self.hub.min_auto_tokens = 13000
        self.p.configure("editor", self.cfg)
        self.feed.chats["other"] = messages(self.feed.when, query="无关的问题")
        self.assertEqual(self.d.sync()["scheduled"], 0)
        self.feed.chats["a"] += messages(self.feed.when, 2, query="确认决议细节")
        self.assertEqual(self.d.sync()["scheduled"], 1)
        self.assertFalse(self.feed.calls)

    async def test_daily_and_holdout(self):
        self.p.configure("editor", self.cfg)
        self.assertEqual(self.d.sync()["scheduled"], 1)
        self.assertEqual(self.d.sync()["scheduled"], 0)
        self.assertTrue(await self.p.once())
        self.assertEqual(len(self.feed.calls), 5)
        self.assertNotIn(self.cfg["probe"], str(self.feed.calls[:3]))
        self.assertEqual(self.status()["state"], "review")
        candidate = self.d.detail(self.key)["changes"][0]
        res = candidate["result"]
        self.assertTrue(res["insight"]["eligible"] and res["package"]["static"]["passed"])
        self.assertEqual(res["team"]["winner"], "candidate")
        self.assertFalse(self.feed.deployed)
        self.assertFalse(await self.p.once())
        self.assertEqual(self.p.schedule(), 0)
        req = dict(action="publish", note="复核通过")
        with self.assertRaises(Conflict):
            self.d.decide("editor", candidate["id"], req)
        self.d.decide("reviewer", candidate["id"], req)
        self.assertTrue(self.feed.deployed[candidate["name"]]["preload"])
        self.assertEqual(self.status()["state"], "live")
        self.assertEqual(self.d.inbox("editor", day="all")["auto"]["jobs"][0]["state"], "live")
        self.d.decide("reviewer", candidate["id"], dict(action="rollback", note="验收完毕"))
        self.assertFalse(self.feed.deployed[candidate["name"]]["enabled"])
        self.assertEqual(self.status()["state"], "withdrawn")
        self.assertEqual(self.status()["run_state"], "review")
        item = self.d.inbox("editor", day="all")["auto"]["jobs"][0]
        self.assertEqual(item["state"], "withdrawn")
        self.assertNotIn("等待", item["message"])

    async def test_rejected_card_and_independent_resubmission(self):
        self.p.submit("editor", self.key, self.cfg)
        await self.p.once()
        rid = self.status()["report"]["revision"]
        self.d.decide("reviewer", rid, dict(action="reject", note="须更正"))
        self.assertEqual(self.status()["state"], "rejected")
        cfg = dict(self.cfg, version=self.d.detail(self.key)["version"])
        self.p.submit("editor", self.key, cfg)
        await self.p.once()
        jobs = self.d.inbox("editor", day="all")["auto"]["jobs"]
        self.assertEqual([j["state"] for j in jobs], ["review", "rejected"])
        self.assertEqual(jobs[1]["revision"], rid)

    async def test_budget_blocks_even_if_quality_wins(self):
        self.p.submit("editor", self.key, dict(self.cfg, profile="budget"))
        original = self.feed.infer

        async def expensive(*args):
            result = await original(*args)
            if "适用范围" in args[2]:
                result["tokens"] = 30
            return result

        with patch.object(self.feed, "infer", expensive):
            await self.p.once()
        rev = self.d.detail(self.key)["changes"][0]
        self.assertEqual(rev["state"], "blocked")
        self.assertIn("预算", rev["result"]["reason"])
        self.assertEqual(rev["result"]["tokens"]["delta"], 42)
        self.assertFalse(self.feed.deployed)

    async def test_no_auto_fix_for_infra_failure(self):
        self.feed.chats["failed"] = messages(self.feed.when, status="failed")
        self.d.sync()
        self.key = next(
            x["id"] for x in self.d.inbox("editor", day="all")["items"] if x["status"] == "failed"
        )
        self.p.submit("editor", self.key, self.cfg)
        await self.p.once()
        item = self.status()
        self.assertEqual(item["state"], "skipped")
        self.assertIn("TRACE_RECORDED_FAILURES", item["report"]["insight"]["codes"])
        self.assertFalse(self.feed.calls)

    async def test_skip_correct_or_tool_fault(self):
        for i, case in enumerate(("correct", "failed_tool")):
            history = messages(self.feed.when, answer="待核" if i == 0 else "其他")
            if i:
                history[3]["content"][0]["data"]["state"] = "error"
            self.feed.chats[case] = history
            self.d.sync()
            self.key = next(
                x["id"]
                for x in self.d.inbox("editor", day="all")["items"]
                if self.d.detail(x["id"])["chat"] == case
            )
            self.p.submit("editor", self.key, self.cfg)
            await self.p.once()
            self.assertEqual(self.status()["state"], "skipped")
            self.assertFalse(self.feed.calls)

    async def test_paused_schedule_and_late_label(self):
        cfg = dict(self.cfg, minute=510)
        plan = self.p.configure("editor", cfg)
        # A turn completed just before midnight is still eligible the next morning.
        t = datetime(2026, 12, 29, 8, 30, tzinfo=LOCAL)
        previous = t - timedelta(hours=8, minutes=31)
        with self.d.db.tx() as c:
            c.execute(
                "UPDATE turns SET at=?, day=? WHERE id=?",
                (int(previous.timestamp()), previous.date().isoformat(), self.key),
            )
        self.assertEqual(self.p.schedule(t - timedelta(seconds=1)), 0)
        self.assertEqual(self.p.schedule(t), 1)
        self.p.pause("other", plan["id"], dict(version=1))
        self.assertFalse(await self.p.once())
        self.assertEqual(self.status()["state"], "cancelled")
        self.p.submit("editor", self.key, self.cfg)
        self.d.label("other", self.key, dict(version=1, state="ignored"))
        await self.p.once()
        self.assertEqual(self.status()["state"], "error")
        self.assertFalse(self.feed.calls)

    async def test_decline_regression_and_duplicate(self):
        self.feed.good = False
        self.p.submit("editor", self.key, self.cfg)
        with self.assertRaises(Conflict):
            self.p.submit("editor", self.key, self.cfg)
        await self.p.once()
        self.assertEqual(self.status()["state"], "blocked")
        self.assertFalse(self.feed.deployed)
        with self.assertRaises(Conflict):
            self.d.decide(
                "other",
                self.status()["report"]["revision"],
                dict(action="publish", note="禁止覆盖"),
            )

    async def test_evidence_immutable(self):
        self.p.submit("editor", self.key, self.cfg)
        await self.p.once()
        rid = self.status()["report"]["revision"]
        with self.d.db.tx() as c:
            c.execute(
                "UPDATE improvements SET spec=json_set(spec,'$.rule','edit') WHERE id=?", (rid,)
            )
        with self.assertRaises(Conflict):
            self.d.decide("other", rid, dict(action="publish", note="复核"))
        self.assertFalse(self.feed.deployed)

    async def test_cancel_during_generation(self):
        job = self.p.submit("editor", self.key, self.cfg)

        async def stop(*args):
            self.p.cancel("editor", job["id"])
            return dict(text="待核", tokens=2)

        with patch.object(self.feed, "infer", stop):
            await self.p.once()
        self.assertEqual(self.status()["state"], "cancelled")
        self.assertFalse(self.d.detail(self.key)["changes"])

    async def test_recovery_without_implicit_retry(self):
        job = self.p.submit("editor", self.key, self.cfg)
        with self.d.db.tx() as c:
            c.execute("UPDATE auto_runs SET state='retesting' WHERE id=?", (job["id"],))
        self.p.start()
        await asyncio.sleep(0.03)
        await self.p.close()
        self.assertEqual(self.status()["state"], "error")
        self.assertFalse(self.feed.calls)

    def test_integrity_failure_blocks_adapters(self):
        with patch.object(partners, "UP", Path("/missing-ictpaw-sources")):
            with self.assertRaises(Conflict):
                partners.health()

    def test_no_external_services(self):
        report = partners.health()
        self.assertEqual(report["analyzer"]["key"], "trace-integrity")
        self.assertEqual(report["replay"], "candidate")

    def test_foreign_reference_despite_required_term(self):
        from evolution.autopilot import cross_case

        rows = [
            dict(
                question="议案 " + ref,
                base=dict(text="", ok=False),
                candidate=dict(text="B-19 执行凭证待核", ok=True),
            )
            for ref in ("B-19", "项目 X")
        ]
        self.assertTrue(cross_case(rows, dict(title="决议", rule="执行凭证待核")))
        self.assertFalse(rows[1]["candidate"]["ok"])
        self.assertTrue(rows[0]["candidate"]["ok"])
        rows[1]["candidate"] = dict(text="执行凭证待核", ok=True)
        self.assertTrue(cross_case(rows, dict(title="决议", rule="b_19 执行凭证待核")))
        self.assertFalse(cross_case(rows, dict(title="决议", rule="执行凭证待核")))

    async def test_plan_revocation_requires_fresh_authority(self):
        p = self.p.configure("editor", self.cfg)
        with self.assertRaises(Conflict):
            self.p.configure("reviewer", dict(self.cfg, version=p["version"]))
        self.hub.authorized = lambda u: False
        self.assertEqual(0, self.p.schedule())
        self.hub.authorized = lambda u: True
        self.assertEqual(1, self.p.schedule())
        self.hub.authorized = lambda u: u != "editor"
        await self.p.once()
        self.assertFalse(self.feed.calls)
        self.assertEqual(self.status()["state"], "error")

    async def test_reschedule_cannot_change_running_target(self):
        plan = self.p.configure("editor", self.cfg)
        self.assertEqual(1, self.p.schedule())
        updated = self.p.configure(
            "editor", dict(self.cfg, version=plan["version"], title="收窄适用范围")
        )
        self.assertEqual(updated["version"], 2)
        await self.p.once()
        self.assertEqual(self.status()["state"], "error")
        self.assertFalse(self.feed.calls)
        self.assertEqual(self.p.schedule(), 0)

    async def test_adaptive_arsi_and_unified_review(self):
        from evolution.trace_jobs import review

        async def draft(user, model, prompt, question, ref):
            self.feed.calls.append((prompt, question))
            if "审阅人" in prompt:
                content = (
                    "收到口头反馈时仅回复待核。"
                    if "上轮规则" in question
                    else "书面凭证缺失需待核。"
                )
            else:
                content = "待核" if "收到口头" in prompt else "通过"
            return dict(text=content, tokens=10, input=7, output=3)

        self.p.configure("editor", dict(self.cfg, rounds=4))
        self.assertEqual(self.d.sync()["scheduled"], 1)
        self.assertEqual(self.d.sync()["scheduled"], 0)
        queued = self.d.db.overview()["jobs"][0]
        self.assertEqual(queued["id"], self.status()["id"])
        self.assertEqual(queued["action"], "trace")
        with patch.object(self.feed, "infer", draft):
            await self.p.once(queued["id"])
        task = self.d.db.detail(queued["id"])
        self.assertEqual(task["state"], "review", task["message"])
        self.assertEqual(task["result"]["selected"], 2)
        self.assertEqual(task["result"]["rounds"][1]["operations"], 6)
        self.assertEqual(task["tokens"], 70)
        self.assertEqual(self.d.db.costs()["series"][0]["total"], 70)
        self.assertNotIn(self.cfg["probe"], str(self.feed.calls[:-2]))
        self.assertEqual(len([p for p, q in self.feed.calls if q == self.cfg["probe"]]), 2)
        with self.assertRaises(Conflict):
            self.d.db.review(task["id"], "reviewer", True, "不能切换公共版本")
        with self.assertRaises(Conflict):
            review(self.d, task["id"], "editor", True, "自审")
        review(self.d, task["id"], "reviewer", True, "通过")
        self.assertEqual(self.d.db.detail(task["id"])["state"], "live")
        self.assertFalse(self.d.db.overview()["releases"])
        self.d.decide("reviewer", task["result"]["revision"], dict(action="rollback", note="回滚"))
        self.assertEqual(self.d.db.detail(task["id"])["state"], "withdrawn")

    async def test_no_improvement_stops_without_holdout_and_reuses_answer(self):
        self.feed.good = False
        self.p.submit("editor", self.key, dict(self.cfg, rounds=5))
        await self.p.once()
        report = self.status()["report"]
        self.assertEqual(self.status()["state"], "blocked", report)
        self.assertEqual(len(report["rounds"]), 3)
        self.assertEqual(len(self.feed.calls), 5)  # 3 drafts + baseline + identical candidate
        self.assertNotIn(self.cfg["probe"], str(self.feed.calls))

    async def test_budget_before_first_call(self):
        info = self.p.submit("editor", self.key, dict(self.cfg, budget=1))
        await self.p.once()
        self.assertEqual(self.d.db.detail(info["id"])["state"], "failed")
        self.assertFalse(self.feed.calls)
        self.assertFalse(self.d.detail(self.key)["changes"])

    async def test_adaptive_short_circuit(self):
        entry = self.p.submit("editor", self.key, dict(self.cfg, rounds=5))
        await self.p.once()
        task = self.d.db.detail(entry["id"])
        self.assertEqual(task["result"]["strategy"], "quick")
        self.assertEqual(len(task["result"]["rounds"]), 1)
        self.assertEqual(task["tokens"], 48)
        self.assertEqual(task["result"]["calls"], 5)

    async def test_merged_queue_cancel(self):
        entry = self.p.submit("editor", self.key, self.cfg)
        self.p.cancel("editor", entry["id"])
        self.assertEqual(self.d.db.detail(entry["id"])["state"], "cancelled")
        self.assertIsNone(self.d.db.claim())
        self.assertFalse(self.feed.calls)

    async def test_retest_cannot_tune_on_probe_failure(self):
        original = self.feed.infer

        async def miss(*args):
            answer = await original(*args)
            if args[3] == self.cfg["probe"]:
                answer["text"] = "通过"
            return answer

        with patch.object(self.feed, "infer", miss):
            entry = self.p.submit("editor", self.key, dict(self.cfg, rounds=5))
            await self.p.once()
        self.assertEqual(self.d.db.detail(entry["id"])["state"], "blocked")
        self.assertEqual(len(self.feed.calls), 5)

    def test_literal_negation(self):
        from evolution.daily import status_predicate

        for answer in ("不应标为执行凭证待核", "不能写“执行凭证待核”", "不是执行凭证待核"):
            self.assertFalse(status_predicate(answer, "执行凭证待核", "已办结"))
        self.assertTrue(status_predicate("状态为执行凭证待核。", "执行凭证待核", "已办结"))

    async def test_sync_trigger_groups_case_numbers_and_ignores_backlog(self):
        plan = self.p.configure("editor", dict(self.cfg, trigger="sync", minute=1439, rounds=2))
        self.assertEqual(self.d.sync()["scheduled"], 0)
        moment = datetime.fromtimestamp(plan["config"]["since"], LOCAL)
        for i in range(2):
            self.feed.chats["new-" + str(i)] = messages(moment, query=f"决议 B-{21 + i} 怎么办理？")
        self.feed.chats["other"] = messages(moment, query="决议其他事项", answer="不应标为待核")
        self.d.sync()
        at = moment + timedelta(seconds=8)
        for _ in range(3):
            self.p.schedule(at)
        entries = self.d.db.overview()["jobs"]
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(x["action"] == "trace" for x in entries))
        self.assertEqual(len({x["id"] for x in entries}), 2)
        self.p.pause("editor", plan["id"], {"version": 1})
        self.assertEqual(self.d.db.overview()["counts"], {"cancelled": 2})

    async def test_bound_model_and_budget_errors(self):
        with self.assertRaises(ValueError):
            self.p.submit("editor", self.key, dict(self.cfg, rounds=6))
        with self.assertRaises(ValueError):
            self.p.submit("editor", self.key, dict(self.cfg, rounds=1, depth="compare"))
        task = self.p.submit("editor", self.key, dict(self.cfg, rounds=2))
        with self.d.db.tx() as c:
            c.execute(
                "UPDATE auto_runs SET config=json_set(config,'$.budget',200000) WHERE id=?",
                (task["id"],),
            )
        await self.p.once()
        self.assertEqual(self.status()["state"], "error")
        self.assertFalse(self.feed.calls)
