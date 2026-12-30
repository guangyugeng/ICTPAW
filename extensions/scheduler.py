"""A single transactional capacity pool. No Hub runtime, module database or timers in Hub."""

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import Depends

from evolution.spec import number
from evolution.store import Conflict, check

from .base import DB, RUN, admin, call, now

ZONE = timezone(timedelta(hours=8))
DEFAULTS = dict(
    enabled=False,
    start=1320,
    end=360,
    parallel=1,
    max_docs=50,
    max_evolution=25,
    max_sop=5,
    max_knowledge=50,
    token_budget=600000,
)
KINDS = {
    "documents": "max_docs",
    "evolution": "max_evolution",
    "sop": "max_sop",
    "knowledge": "max_knowledge",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS config(id INTEGER PRIMARY KEY,body TEXT);
CREATE TABLE IF NOT EXISTS changes(seq INTEGER PRIMARY KEY,at INTEGER,actor TEXT,body TEXT);
CREATE TABLE IF NOT EXISTS leases(id TEXT PRIMARY KEY,module TEXT,work TEXT,created INTEGER,
 expires INTEGER,finished INTEGER,reserved INTEGER,actual INTEGER,outcome TEXT,UNIQUE(module,work));
CREATE INDEX IF NOT EXISTS pool ON leases(created,expires);
"""


def bounds(ts, p):
    begin = datetime.fromtimestamp(ts, ZONE).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(minutes=p["start"])
    if p["start"] > p["end"] and begin.timestamp() > ts:
        begin -= timedelta(days=1)
    return int(begin.timestamp()), int(begin.timestamp()) + (
        p["end"] - p["start"]
    ) % 1440 * 60


def validate(p):
    if set(p) != set(DEFAULTS) or type(p["enabled"]) is not bool:
        raise ValueError("策略字段错误")
    for k in ("start", "end"):
        number(p[k], 0, 1439)
    number((p["end"] - p["start"]) % 1440, 1, 720)
    for k in KINDS.values():
        number(p[k], 1, 500)
    number(p["parallel"], 1, 16)
    number(p["token_budget"], 1, 1000000000)
    return p


def busy():
    try:
        return now() - (RUN / "foreground").stat().st_mtime < 12
    except FileNotFoundError:
        return False


class Pool:
    def __init__(self):
        self.db = DB("scheduler", SCHEMA)
        with self.db.tx() as c:
            c.execute(
                "INSERT OR IGNORE INTO config VALUES(1,?)", (json.dumps(DEFAULTS),)
            )
            # The first release opted every site in. Pause it once, keeping
            # the existing limits and any in-flight leases. Later choices persist.
            if c.execute("PRAGMA user_version").fetchone()[0] == 0:
                policy = self.settings(c)
                if policy["enabled"]:
                    self._save(
                        c, "system:pause-on-upgrade", policy | {"enabled": False}
                    )
                c.execute("PRAGMA user_version=1")

    def settings(self, c):
        return json.loads(c.execute("SELECT body FROM config WHERE id=1").fetchone()[0])

    def _save(self, c, who, policy):
        body = json.dumps(validate(policy))
        c.execute("UPDATE config SET body=? WHERE id=1", (body,))
        c.execute(
            "INSERT INTO changes(at,actor,body) VALUES(?,?,?)", (now(), who, body)
        )
        return policy

    def update(self, who, patch, *, from_documents=False):
        with self.db.tx() as c:
            current = self.settings(c)
            if from_documents:
                check(
                    patch["enabled"] is current["enabled"],
                    "请在平台扩展中调整统一派发开关",
                )
            return self._save(c, who, current | patch)

    def state(self, c, ts):
        p = self.settings(c)
        begin, end = bounds(ts, p)
        active = c.execute(
            "SELECT count(*) FROM leases WHERE finished IS NULL AND expires>?", (ts,)
        ).fetchone()[0]
        rows = c.execute(
            "SELECT module,count(*),sum(coalesce(actual,reserved)) FROM leases WHERE created>=? AND created<? GROUP BY module",
            (begin, end),
        ).fetchall()
        return dict(
            policy=p,
            window=bool(p["enabled"] and begin <= ts < end),
            until=end,
            active=active,
            busy=busy(),
            counts={r[0]: r[1] for r in rows},
            tokens=sum(r[2] for r in rows),
        )

    def grant(self, module, work, reserve=0):
        check(
            module in KINDS and re.fullmatch("[0-9a-z_-]{1,100}", work),
            "未知类型或任务",
        )
        number(reserve, 0, 100000000)
        ts = now()
        with self.db.tx() as c:
            # Do not hand out a previous grant again while dispatch is paused.
            # Running workers use settle() for heartbeat and completion.
            if not self.settings(c)["enabled"]:
                return dict(id=None)
            c.execute(
                "UPDATE leases SET finished=?,outcome='expired' WHERE finished IS NULL AND expires<=?",
                (ts, ts),
            )
            old = c.execute(
                "SELECT * FROM leases WHERE module=? AND work=?", (module, work)
            ).fetchone()
            state = self.state(c, ts)
            if old and old["outcome"] == "expired":
                # Retain spent capacity and issue a fresh generation only inside a window.
                c.execute(
                    "UPDATE leases SET work='expired:'||id WHERE id=?", (old["id"],)
                )
                old = None
            if old:
                return dict(
                    id=old["id"] if old["finished"] is None else None,
                    until=state["until"],
                )
            p = state["policy"]
            if (
                not state["window"]
                or state["busy"]
                or state["active"] >= p["parallel"]
                or state["counts"].get(module, 0) >= p[KINDS[module]]
                or state["tokens"] + reserve > p["token_budget"]
            ):
                return dict(id=None)
            key = uuid4().hex
            c.execute(
                "INSERT INTO leases VALUES (?,?,?,?,?,NULL,?,NULL,'running')",
                (key, module, work, ts, ts + 120, reserve),
            )
            return dict(id=key, until=state["until"])

    def settle(self, module, work, outcome=None, actual=None, lease_id=None):
        ts = now()
        if actual is not None:
            number(actual, 0, 1000000000)
        with self.db.tx() as c:
            if (
                lease_id
                and not c.execute(
                    "SELECT 1 FROM leases WHERE module=? AND work=? AND id=?",
                    (module, work, lease_id),
                ).fetchone()
            ):
                return {"updated": False}
            if outcome is None:
                cur = c.execute(
                    "UPDATE leases SET expires=? WHERE module=? AND work=? AND finished IS NULL",
                    (ts + 120, module, work),
                )
            else:
                check(
                    outcome in ("done", "cancelled", "failed", "review", "deferred"),
                    "未知结果",
                )
                cur = c.execute(
                    "UPDATE leases SET finished=?,outcome=?,actual=? WHERE module=? AND work=? AND finished IS NULL",
                    (ts, outcome, actual, module, work),
                )
            return {"updated": bool(cur.rowcount)}


def register(app):
    pool = Pool()

    @app.get("/internal/v1/state")
    def state():
        with pool.db.tx(False) as c:
            return pool.state(c, now())

    @app.get("/api/platform/scheduler")
    def dashboard(user=Depends(admin)):
        with pool.db.tx(False) as c:
            return pool.state(c, now()) | dict(
                recent=[
                    dict(r)
                    for r in c.execute(
                        """SELECT module,created,expires,finished,
            CASE WHEN finished IS NULL AND expires<=? THEN 'expired' ELSE outcome END outcome,reserved,actual
            FROM leases ORDER BY rowid DESC LIMIT 20""",
                        (now(),),
                    )
                ]
            )

    @app.post("/api/platform/scheduler")
    def update(b: dict, user=Depends(admin)):
        return pool.update(user.user_id, b)

    @app.post("/internal/v1/pdf-policy")
    def update_pdf(b: dict):
        check(set(b["patch"]) == {"enabled", "start", "end", "max_docs"}, "策略不完整")
        return pool.update(b["actor"], b["patch"], from_documents=True)

    @app.post("/internal/v1/grant")
    def grant(b: dict):
        return pool.grant(**b)

    @app.post("/internal/v1/settle")
    def settle(b: dict):
        return pool.settle(**b)


class Lease:
    def __init__(self, module, work, reserve=0):
        self.ref = dict(module=module, work=work)
        self.grant = call(
            "scheduler", "grant", self.ref | dict(reserve=reserve), timeout=3
        )
        self.ref["lease_id"] = self.grant.get("id")
        self.stop = threading.Event()

    def __bool__(self):
        return bool(self.grant.get("id"))

    def __enter__(self):
        if self:

            def renew():
                while not self.stop.wait(20):
                    try:
                        call("scheduler", "settle", self.ref, timeout=3)
                    except Conflict:
                        continue

            threading.Thread(target=renew, daemon=True).start()
        return self

    def __exit__(self, typ, *args):
        self.stop.set()
        if self:
            call(
                "scheduler",
                "settle",
                self.ref
                | dict(
                    outcome="failed" if typ else getattr(self, "outcome", "done"),
                    actual=getattr(self, "actual", None),
                ),
                timeout=3,
            )
