"""Persistent, opt-in, local automation for selected Hub turns. No automatic publication."""

import asyncio
import json
import logging
import re
from datetime import datetime
from uuid import uuid4

from fastapi import Depends
from starlette.concurrency import run_in_threadpool

from . import partners, trace_jobs
from .native import LOCAL, uid
from .slots import digest, encode, require
from .spec import number
from .store import Conflict, Missing, audit, check, now
from .store import job as get_job

LOG = logging.getLogger(__name__)
DDL = """
CREATE TABLE IF NOT EXISTS trace_policies(
 id TEXT PRIMARY KEY,source TEXT REFERENCES watches(id),owner TEXT,enabled INTEGER,
 version INTEGER,minute INTEGER,config TEXT,updated INTEGER);
CREATE TABLE IF NOT EXISTS auto_runs(
 id TEXT PRIMARY KEY,source TEXT REFERENCES watches(id),tid TEXT REFERENCES turns(id) ON DELETE CASCADE,
 actor TEXT,version INTEGER,policy TEXT,policy_version INTEGER,scheduled TEXT UNIQUE,
 state TEXT,config TEXT,report TEXT,created INTEGER,updated INTEGER);
CREATE INDEX IF NOT EXISTS auto_queue ON auto_runs(state,created);
CREATE INDEX IF NOT EXISTS auto_link ON auto_runs(tid,updated);
"""
BUSY = ("queued", "diagnosing", "drafting", "retesting")
ACTIVE = "state IN ('queued','diagnosing','drafting','retesting')"
SUITABLE = ("pending", "problem")


# Project / minute references like B-19, REQ-234 and AX01 must not become a
# universal rule, or leak from one replay case to another.
REFERENCE = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,16}[-_－]?\d{1,12}(?:[-_－]\d+)*)(?![A-Za-z0-9])"
)


def references(text):
    return {code.upper().replace("－", "-").replace("_", "-") for code in REFERENCE.findall(text)}


def cross_case(rows, spec):
    left, right = (references(row["question"]) for row in rows)
    for row, foreign_ids in zip(rows, (right - left, left - right)):
        for version in ("base", "candidate"):
            if references(row[version]["text"]) & foreign_ids:
                row[version]["ok"] = False
                row[version]["foreign_id"] = True
    return bool((left ^ right) & references(spec["title"] + " " + spec["rule"])) or any(
        row["candidate"].get("foreign_id") for row in rows
    )


def policy_row(row):
    return dict(row) | {"config": json.loads(row["config"])}


# Bind to the specific revision, never to the newest revision for a turn.
# Do not rewrite the immutable end-of-evaluation record during approval.
STATUS = {
    "live": "已发布到原智能体，等待新会话复验",
    "rejected": "复核人已驳回，未发布",
    "withdrawn": "已撤回，技能及预加载已停用",
    "attention": "运行端状态未确认，请检查并恢复",
    "publishing": "正在核对发布结果",
    "reverting": "正在核对撤回结果",
}
JOB_VIEW = """
 FROM auto_runs a LEFT JOIN improvements i
 ON i.id=json_extract(a.report,'$.revision') AND a.tid=i.tid AND a.source=i.source
 LEFT JOIN trace_verifications v ON v.id=(
     SELECT id FROM trace_verifications WHERE revision=i.id ORDER BY id DESC LIMIT 1)
"""
JOB_FIELDS = """a.id,a.tid,a.source,a.state,a.updated,a.policy,
 json_extract(a.config,'$.trigger') trigger,json_extract(a.config,'$.title') title,json_extract(a.report,'$.message') message,
 i.id revision,i.state disposition,i.updated changed,
 EXISTS(SELECT 1 FROM jobs j WHERE j.id=a.id AND j.action='trace') unified,
 json_extract(v.feedback,'$.value') verified,v.at checked_at"""


def present(row):
    value = dict(row)
    stage = value["state"]
    value["run_state"] = stage
    if stage == "review":
        state = value.get("disposition")
        if state != "review":
            message = STATUS.get(state, "未找到对应版本，请核对版本记录")
            if state == "live" and value.get("verified"):
                message = "已发布，复验通过" if value["verified"] == "like" else "已发布，复验不符"
            value.update(
                state=state or "error",
                message=message,
                updated=max(value.get(k) or 0 for k in ("updated", "changed", "checked_at")),
            )
    return value


def run_row(row, c=None):
    value = policy_row(row) | {"report": json.loads(row["report"])}
    if c is not None:
        shown = present(
            c.execute("SELECT " + JOB_FIELDS + JOB_VIEW + " WHERE a.id=?", (row["id"],)).fetchone()
        )
        value.update(shown)
        value["report"]["message"] = shown["message"]
    return value


def profile(body):
    value = body.get("profile", "standard")
    require(value in ("standard", "concise", "budget"), "未知复测模式")
    return value


def check_body(body):
    from .daily import checked_text

    data = {
        k: checked_text(body, k, n, k == "avoid")
        for k, n in (
            ("title", 88),
            ("must", 160),
            ("avoid", 120),
            ("probe", 1200),
            ("expected", 160),
        )
    }
    require("\n" not in data["title"] and "\r" not in data["title"], "范围需写在一行")
    require(
        not data["avoid"] or not any(data["avoid"] in data[k] for k in ("must", "expected")),
        "必含和禁用内容冲突",
    )
    data["rounds"] = number(body.get("rounds", 1), 1, 5)
    data["budget"] = number(body.get("budget", 12000), 1, 200000)
    data["depth"] = body.get("depth", "adaptive")
    require(data["depth"] in ("adaptive", "compare"), "无效的优化深度")
    require(data["depth"] != "compare" or data["rounds"] >= 2, "对比优化至少需要两轮")
    data["model"] = body["model"]
    data["profile"] = profile(body)
    return data


class Pilot:
    def __init__(self, daily):
        self.daily = daily
        self.db = daily.db
        self.loop = None
        daily.center.pilot = self
        with self.db.tx(False) as c:
            c.executescript(DDL + trace_jobs.TRIGGERS)

    def start(self):
        self.loop = asyncio.get_running_loop()
        with self.db.tx() as c:
            trace_jobs.recover(c)

    async def close(self):
        # The Center owns the only dispatcher. Interrupt between gateway calls.
        # Keep the loop reference valid while the dispatcher drains.
        if hasattr(self.daily.center, "stop"):
            self.daily.center.stop.set()

    def list(self, c, source=""):
        policies = [
            policy_row(v)
            for v in c.execute(
                "SELECT * FROM trace_policies WHERE (?='' OR source=?) ORDER BY updated DESC",
                (source, source),
            )
        ]
        jobs = [
            present(v)
            for v in c.execute(
                "SELECT "
                + JOB_FIELDS
                + JOB_VIEW
                + """ WHERE (?='' OR a.source=?)
                ORDER BY CASE WHEN a.state IN ('queued','diagnosing','drafting','retesting')
                THEN 0 ELSE 1 END,a.updated DESC,a.rowid DESC LIMIT 50""",
                (source, source),
            )
        ]
        return dict(policies=policies, jobs=jobs, versions=partners.versions())

    def configure(self, user, body):
        from .daily import checked_text, one, target

        config = check_body(body)
        config["keyword"] = checked_text(body, "keyword", 60)
        config["trigger"] = body.get("trigger", "daily")
        require(config["trigger"] in ("sync", "daily"), "请选择同步触发或每日计划")
        if config["trigger"] == "sync":
            config["since"] = now()
            body = dict(body, minute=0)
        require(type(body.get("minute")) is int and 0 <= body["minute"] < 1440, "时间不正确")
        check(config["model"] in self.daily.native.models(user), "请选择可用的 Hub 内网模型")
        with self.db.tx() as c:
            source = target(c, body["source"])
            check(source["enabled"], "轨迹源已暂停")
            key = uid(source["id"], config["keyword"])
            old = c.execute("SELECT * FROM trace_policies WHERE id=?", (key,)).fetchone()
            if old:
                check(
                    old["version"] == body.get("version"),
                    "匹配词已存在或计划已改变，请刷新后编辑",
                )
                check(old["owner"] == user, "仅计划创建人可修改规则，其他管理员可停用")
            else:
                check(
                    c.execute(
                        "SELECT count(*) FROM trace_policies WHERE source=?", (source["id"],)
                    ).fetchone()[0]
                    < 20,
                    "单智能体最多 20 条计划",
                )
            c.execute(
                """INSERT INTO trace_policies VALUES(?,?,?,1,1,?,?,?)
                ON CONFLICT(id) DO UPDATE SET version=version+1,enabled=1,minute=excluded.minute,
                config=excluded.config,updated=excluded.updated""",
                (key, source["id"], user, body["minute"], encode(config), now()),
            )
            audit(c, user, "trace.plan", key, source["id"])
            return policy_row(one(c, "SELECT * FROM trace_policies WHERE id=?", key))

    def pause(self, user, key, body):
        from .daily import one

        with self.db.tx() as c:
            plan = one(c, "SELECT * FROM trace_policies WHERE id=?", key)
            check(plan["version"] == body.get("version"), "计划已改变")
            c.execute(
                "UPDATE trace_policies SET enabled=0,version=version+1,updated=? WHERE id=?",
                (now(), key),
            )
            c.execute(
                "UPDATE auto_runs SET state='cancelled',updated=? WHERE "
                + ACTIVE
                + " AND policy=?",
                (now(), key),
            )
            audit(c, user, "trace.plan_pause", key)
        return {"ok": True}

    def cancel(self, user, key):
        with self.db.tx() as c:
            check(
                c.execute(
                    "UPDATE auto_runs SET state='cancelled',updated=? WHERE id=? AND " + ACTIVE,
                    (now(), key),
                ).rowcount,
                "任务已经结束",
            )
            audit(c, user, "trace.auto_cancel", key)
        return {"ok": True}

    def _queue(self, c, user, row, config, policy=None, scheduled=None):
        from .daily import target

        check(target(c, row["source"])["enabled"], "轨迹源已暂停")
        check(
            row["state"] in (*SUITABLE, "blocked", "rejected", "withdrawn", "useful"),
            "请先完成版本处理",
        )
        check(row["question"].strip() != config["probe"], "请提供不同的复测题")
        check(
            not c.execute(
                "SELECT 1 FROM auto_runs WHERE tid=? AND " + ACTIVE, (row["id"],)
            ).fetchone(),
            "这条轨迹已有自动任务",
        )
        check(
            c.execute("SELECT count(*) FROM auto_runs WHERE " + ACTIVE).fetchone()[0] < 50,
            "自动任务已满",
        )
        key = uuid4().hex
        trace_jobs.enqueue(
            c, user, row, config, target(c, row["source"]), key, policy and policy["id"]
        )
        c.execute(
            """INSERT INTO auto_runs VALUES(?,?,?,?,?,?,?,?,'queued',?,'{}',?,?)""",
            (
                key,
                row["source"],
                row["id"],
                user,
                row["version"],
                policy and policy["id"],
                policy and policy["version"],
                scheduled,
                encode(config),
                now(),
                now(),
            ),
        )
        audit(c, user, "trace.auto_queued", key, row["id"])
        if hasattr(self.daily.center, "wakeup"):
            self.daily.center.wakeup.set()
        return {"id": key, "state": "queued"}

    def submit(self, user, tid, b):
        from .daily import check_version, checked_text, read_turn

        config = check_body(b)
        check(config["model"] in self.daily.native.models(user), "请选择可用的 Hub 内网模型")
        if b.get("seed"):
            config["seed"] = checked_text(b, "seed", 1200)
        with self.db.tx() as c:
            row = read_turn(c, tid)
            check_version(row, b)
            return self._queue(c, user, row, config)

    def schedule(self, at=None, source=None):
        from .daily import read_turn, status_predicate

        at = at or datetime.now(LOCAL)
        day = at.date().isoformat()
        count = 0
        with self.db.tx() as c:
            c.create_function("answer_ok", 3, status_predicate, deterministic=True)
            c.create_function(
                "pattern_id", 1, lambda q: uid(REFERENCE.sub("#", q).strip()), deterministic=True
            )
            plans = list(
                c.execute(
                    """SELECT p.* FROM trace_policies p JOIN watches w ON w.id=p.source
                  WHERE p.enabled=1 AND w.enabled=1 AND w.warning='' AND w.synced>0 AND (p.minute<=? OR json_extract(p.config,'$.trigger')='sync')
                  AND (? IS NULL OR p.source=?) ORDER BY p.updated,p.id""",
                    (at.hour * 60 + at.minute, source, source),
                )
            )
            for plan in plans:
                slot = plan["id"] + "/" + day
                if not self.daily.center.authorized(plan["owner"]):
                    continue
                # Pre-upgrade policies keep their single-round ceiling.
                config = dict(rounds=1, budget=12000, depth="adaptive") | json.loads(plan["config"])
                immediate = config.get("trigger") == "sync"
                if (
                    not immediate
                    and c.execute("SELECT 1 FROM auto_runs WHERE scheduled=?", (slot,)).fetchone()
                ):
                    continue
                if (
                    immediate
                    and c.execute(
                        """SELECT count(*) FROM auto_runs
                     WHERE policy=? AND created>=?""",
                        (plan["id"], int(at.timestamp()) - 86400),
                    ).fetchone()[0]
                    >= 10
                ):
                    continue
                # No unbounded history replay on first installation. Prefer explicit corrections.
                rows = c.execute(
                    """SELECT t.id,t.version FROM turns t WHERE t.source=? AND t.state IN ('pending','problem')
                 AND t.at>=? AND t.at<=? AND instr(json_extract(t.payload,'$.question'),?)>0
                 AND json_extract(t.payload,'$.question')!=?
                 AND answer_ok(json_extract(t.payload,'$.answer'),?,?)=0
                 AND (?=0 OR json_extract(t.payload,'$.chat') IN (
                     SELECT json_extract(s.payload,'$.chat') FROM turns s
                     WHERE s.source=? GROUP BY json_extract(s.payload,'$.chat')
                     HAVING count(*)=count(DISTINCT json_extract(s.payload,'$.seq'))
                       AND min(json_extract(s.payload,'$.seq'))=1
                       AND max(json_extract(s.payload,'$.seq'))=count(*)
                       AND sum(json_extract(s.payload,'$.status') IN ('completed','success','succeeded'))=count(*)
                       AND sum(json_extract(s.payload,'$.tokens')>0)=count(*)
                       AND sum(json_extract(s.payload,'$.tokens'))>=?))
                 AND (?=0 OR NOT EXISTS (
                    SELECT 1 FROM auto_runs a JOIN turns u ON a.tid=u.id
                    WHERE a.policy=? AND a.created>=?
                    AND pattern_id(json_extract(u.payload,'$.question'))=pattern_id(json_extract(t.payload,'$.question'))))
                 AND NOT EXISTS(SELECT 1 FROM auto_runs a WHERE a.tid=t.id AND a.version=t.version)
                 ORDER BY CASE t.state WHEN 'problem' THEN 0 ELSE 1 END,t.at DESC LIMIT 1""",
                    (
                        plan["source"],
                        max(int(at.timestamp()) - 86400, config.get("since", 0)),
                        int(at.timestamp()),
                        config["keyword"],
                        config["probe"],
                        config["must"],
                        config["avoid"],
                        getattr(self.daily.center, "min_auto_tokens", 0),
                        plan["source"],
                        getattr(self.daily.center, "min_auto_tokens", 0),
                        int(immediate),
                        plan["id"],
                        int(at.timestamp()) - 86400,
                    ),
                ).fetchone()
                if not rows:
                    continue
                if immediate:
                    slot = plan["id"] + "/turn/" + rows["id"] + "/" + str(rows["version"])
                try:
                    self._queue(c, plan["owner"], read_turn(c, rows["id"]), config, plan, slot)
                except Conflict:
                    continue
                count += 1
        return count

    def guard(self, c, job):
        from .daily import one, read_turn, target

        current = one(c, "SELECT * FROM auto_runs WHERE id=?", job["id"])
        check(current["state"] in BUSY, "任务已取消")
        s = target(c, job["source"])
        check(
            s["enabled"]
            and self.daily.center.authorized(s["actor"])
            and self.daily.center.authorized(job["actor"]),
            "接入已停用或管理员已失去权限",
        )
        check(
            read_turn(c, job["tid"])["version"] == job["version"],
            "轨迹已重新标注，请按新意见重试",
        )
        if job["policy"]:
            plan = one(c, "SELECT * FROM trace_policies WHERE id=?", job["policy"])
            check(plan["enabled"] and plan["version"] == job["policy_version"], "计划已暂停或更改")

    def save(self, c, job, state, message):
        job["report"]["message"] = message
        changed = c.execute(
            "UPDATE auto_runs SET state=?,report=?,updated=? WHERE id=? AND " + ACTIVE,
            (state, encode(job["report"]), now(), job["id"]),
        ).rowcount
        if changed:
            trace_jobs.record(c, job, state, message)
            audit(c, job["actor"], "trace.auto_" + state, job["id"], message)
        return changed

    def stage(self, job, state, msg):
        with self.db.tx() as c:
            self.guard(c, job)
            self.save(c, job, state, msg)

    async def once(self, key=None):
        with self.db.tx() as c:
            row = c.execute(
                "SELECT * FROM auto_runs WHERE state='queued' AND (? IS NULL OR id=?) ORDER BY created,rowid LIMIT 1",
                (key, key),
            ).fetchone()
            if not row:
                return False
            job = run_row(row)
            task = get_job(c, job["id"])
            job["pins"] = task["pins"]
            job["contract"] = task["spec"]["contract"]
            self.save(c, job, "diagnosing", "Agent Insight 核对轨迹和故障证据")
        try:
            await self.process(job)
        except Exception as exc:
            message = (
                str(exc)[:160]
                if isinstance(exc, (Conflict, Missing))
                else "处理未完成，请检查模型、槽位及验收输入"
            )
            with self.db.tx() as c:
                self.save(c, job, "error", message)
        return True

    async def process(self, job):
        user, tid, config = job["actor"], job["tid"], job["config"]
        with self.db.tx(False) as c:
            self.guard(c, job)
        check(digest(config) == job["contract"], "验收条件发生变化")
        from .bridge import labels
        from .registry import resolve

        check(
            await run_in_threadpool(resolve, labels(job["pins"])) == job["pins"], "组件摘要发生变化"
        )
        check(config["model"] in self.daily.native.models(user), "模型授权或版本已变化")
        row = self.daily.detail(tid)
        report = job["report"]
        report["insight"] = await run_in_threadpool(partners.insight, row, config)
        report["versions"] = partners.versions()
        if not report["insight"]["eligible"]:
            self.stage(job, "skipped", report["insight"]["reason"])
            return
        from .trace_search import propose

        report.update(
            rounds=[],
            calls=0,
            spent=0,
            draft_tokens=0,
            strategy="quick",
            etch=dict(status="unsupported", reason="文本技能使用模型，无确定性工具序列"),
        )
        rule = config.get("seed") or await propose(self.daily, job, row)
        report["rule"] = rule
        self.stage(job, "retesting", "TeamEvolver 检查技能，OpenJudge 核对原题")
        await self.daily.evaluate(
            user, tid, dict(config, rule=rule, version=job["version"]), job=job
        )


def install_routes(api, admin, pilot):
    @api.post("/daily/policies")
    def configure(body: dict, user=Depends(admin)):
        return pilot.configure(user.user_id, body)

    @api.post("/daily/policies/{key}/pause")
    def pause(key: str, body: dict, user=Depends(admin)):
        return pilot.pause(user.user_id, key, body)

    @api.post("/daily/turn/{key}/auto", status_code=202)
    def auto(key: str, body: dict, user=Depends(admin)):
        return pilot.submit(user.user_id, key, body)

    @api.get("/daily/auto/{key}")
    def status(key: str):
        from .daily import one

        with pilot.db.tx(False) as c:
            return run_row(one(c, "SELECT * FROM auto_runs WHERE id=?", key), c)

    @api.post("/daily/auto/{key}/cancel")
    def cancel(key: str, user=Depends(admin)):
        return pilot.cancel(user.user_id, key)
