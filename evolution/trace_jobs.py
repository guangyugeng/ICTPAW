"""Transactional bridge between Hub jobs and private, per-workspace trace evidence."""

import json

from .bridge import labels
from .registry import defaults, resolve
from .slots import digest, encode
from .store import PROFILE, audit, check, head, job, now, queue

# A trace job cannot switch a shared asset pointer. Disposition follows the exact
# native revision even if the same turn is subsequently optimized again.
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS trace_disposition AFTER UPDATE OF state ON improvements
WHEN json_extract(NEW.result,'$.automatic') IS NOT NULL
BEGIN
 UPDATE jobs SET state=NEW.state,updated=NEW.updated,message=NEW.note
 WHERE action='trace' AND id=json_extract(NEW.result,'$.automatic')
 AND json_extract(result,'$.revision')=NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS trace_cancel AFTER UPDATE OF state ON auto_runs
WHEN NEW.state='cancelled'
BEGIN
 UPDATE jobs SET state='cancelled',updated=NEW.updated,message='任务已取消'
 WHERE action='trace' AND id=NEW.id AND state IN ('queued','running','cancelling');
END;
"""


def snapshot(c):
    ref = head(c, PROFILE)
    active = job(c, ref["job"])["pins"] if ref["job"] else None
    pins = resolve(labels(active) if active else defaults())
    check(not active or active == pins, "组件版本已变化，请重新验证")
    return pins


def enqueue(c, user, row, cfg, scope, key, policy, parent=None):
    spec = dict(
        name="trace-" + row["id"],
        title=cfg["title"],
        kind="trace",
        tid=row["id"],
        source=scope["id"],
        agent=scope["agent"],
        owner=scope["owner"],
        target=scope["title"],
        version=row["version"],
        policy=policy,
        rounds=cfg.get("rounds", 1),
        budget=cfg.get("budget", 12000),
        contract=digest(cfg),
    )
    return queue(
        c,
        "trace",
        user,
        scope["owner"],
        spec,
        snapshot(c),
        cfg["model"],
        "trace/" + key,
        parent,
        job_id=key,
    )


def record(c, run, state, message):
    report = run["report"]
    status = {
        "error": "failed",
        "drafting": "running",
        "diagnosing": "running",
        "retesting": "running",
    }.get(state, state)
    result = dict(
        eligible=state == "review",
        revision=report.get("revision"),
        stop=report.get("stop"),
        rounds=report.get("rounds", []),
        selected=report.get("selected"),
        strategy=report.get("strategy"),
        calls=report.get("calls", 0),
        etch=report.get("etch"),
    )
    if "score" in report:
        result["after"] = {"score": report["score"]}
    c.execute(
        """UPDATE jobs SET state=?,result=?,message=?,updated=?
        WHERE id=? AND action='trace' AND state IN ('queued','running')""",
        (status, encode(result), message, now(), run["id"]),
    )


def recover(c):
    # A legacy queued row has no pinned model/slot evidence. Never charge an
    # administrator for implicitly re-running it against today's configuration.
    rows = c.execute("""SELECT a.id,a.report FROM auto_runs a LEFT JOIN jobs j ON j.id=a.id
        WHERE a.state IN ('diagnosing','drafting','retesting')
        OR (a.state='queued' AND (j.id IS NULL OR j.state!='queued'))""").fetchall()
    for row in rows:
        msg = "升级或重启中断，请核对用量并手动重试"
        report = json.loads(row["report"]) | dict(message=msg)
        c.execute(
            "UPDATE auto_runs SET state='error',report=?,updated=? WHERE id=?",
            (encode(report), now(), row["id"]),
        )
        c.execute(
            """UPDATE jobs SET state='interrupted',message=?,updated=?
                    WHERE id=? AND action='trace' AND state IN ('running','queued')""",
            (msg, now(), row["id"]),
        )
        audit(c, "system", "trace.interrupt", row["id"])


def review(daily, key, user, accept, note):
    with daily.db.tx(False) as c:
        task = job(c, key)
        check(task["action"] == "trace" and task["state"] == "review", "任务不在待审状态")
        revision = task["result"]["revision"]
    return daily.decide(user, revision, dict(action="publish" if accept else "reject", note=note))
