"""Hub-local SQLite store. Mutations and their audit entries commit together."""

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .slots import digest, encode, require

DDL = """
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
 action TEXT NOT NULL, title TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
 author TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL, created INTEGER NOT NULL,
 updated INTEGER NOT NULL, spec TEXT NOT NULL, pins TEXT NOT NULL, model TEXT, generation INTEGER NOT NULL,
 parent TEXT, result TEXT, message TEXT, tokens INTEGER DEFAULT 0, progress INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(state,created);
CREATE INDEX IF NOT EXISTS jobs_asset ON jobs(name,created);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), ts INTEGER NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_job ON events(job,seq);
CREATE TABLE IF NOT EXISTS releases(
 seq INTEGER PRIMARY KEY, name TEXT NOT NULL, generation INTEGER NOT NULL, job TEXT REFERENCES jobs(id),
 actor TEXT NOT NULL, note TEXT NOT NULL, at INTEGER NOT NULL, UNIQUE(name,generation));
CREATE TABLE IF NOT EXISTS audit(
 seq INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, ref TEXT NOT NULL, note TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS schedules(
 id TEXT PRIMARY KEY, source TEXT NOT NULL UNIQUE REFERENCES jobs(id), author TEXT NOT NULL, owner TEXT NOT NULL,
 hour INTEGER NOT NULL, minute INTEGER NOT NULL, enabled INTEGER NOT NULL, next_run INTEGER NOT NULL, last_job TEXT);
"""
PROFILE = "@components"


class Missing(Exception):
    pass


class Conflict(RuntimeError):
    pass


def check(condition, reason):
    if not condition:
        raise Conflict(reason)


def now():
    return int(time.time())


def job(conn, key):
    row = conn.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
    if not row:
        raise Missing("找不到任务")
    data = dict(row)
    for k in ("spec", "result", "model", "pins"):
        if data[k] is not None:
            data[k] = json.loads(data[k])
    return data


def head(conn, name):
    row = conn.execute(
        "SELECT * FROM releases WHERE name=? ORDER BY generation DESC LIMIT 1", (name,)
    ).fetchone()
    return dict(row) if row else dict(name=name, generation=0, job=None)


def audit(conn, user, action, ref, note=""):
    conn.execute(
        "INSERT INTO audit(actor,action,ref,note,at) VALUES (?,?,?,?,?)",
        (user, action, ref, note, now()),
    )


def log(conn, key, event, data):
    conn.execute(
        "INSERT INTO events(job,ts,type,data) VALUES(?,?,?,?)",
        (key, now(), event, encode(data)),
    )
    cost = data["total"] if event == "usage" else 0
    conn.execute(
        "UPDATE jobs SET updated=?,tokens=tokens+?,progress=progress+? WHERE id=?",
        (now(), cost, int(event == "sample"), key),
    )


def queue(conn, action, user, owner, spec, pins, model, request_key, parent=None, *, job_id=None):
    fingerprint = digest([action, user, spec, parent])
    existing = conn.execute(
        "SELECT id,fingerprint FROM jobs WHERE request_key=?", (request_key,)
    ).fetchone()
    if existing:
        check(existing["fingerprint"] == fingerprint, "该请求标识已用于其他操作")
        return existing["id"]
    name = spec["name"]
    current = head(conn, name)
    if current["job"] and action == "optimize":
        prior = job(conn, current["job"])
        check(prior["kind"] == spec["kind"], "同名资产类型不同")
        check(prior["result"]["asset"] == spec["base"], "请从当前生效版本继续迭代")
    count = conn.execute(
        "SELECT count(*) FROM jobs WHERE state IN ('queued','running','cancelling')"
    ).fetchone()[0]
    check(count < 100, "后台队列已满")
    key = job_id or uuid4().hex
    conn.execute(
        """INSERT INTO jobs
      (id,request_key,fingerprint,action,title,name,kind,author,owner,state,created,updated,spec,pins,model,generation,parent)
      VALUES(?,?,?,?,?,?,?,?,?,'queued',?,?,?,?,?,?,?)""",
        (
            key,
            request_key,
            fingerprint,
            action,
            spec["title"],
            name,
            spec["kind"],
            user,
            owner,
            now(),
            now(),
            encode(spec),
            encode(pins),
            encode(model),
            current["generation"],
            parent,
        ),
    )
    audit(conn, user, "queue." + action, key)
    return key


class Store:
    def __init__(self, folder):
        root = Path(folder)
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = root / "evolution.db"
        with self.tx(False) as conn:
            conn.commit()
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(DDL)

    @contextmanager
    def tx(self, write=True):
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def detail(self, key):
        with self.tx(False) as conn:
            data = job(conn, key)
            data.pop("fingerprint")
            data.pop("request_key")
            data["events"] = [
                dict(r, data=json.loads(r["data"]))
                for r in conn.execute(
                    "SELECT seq,ts,type,data FROM events WHERE job=? ORDER BY seq",
                    (key,),
                )
            ]
            return data

    def recover(self):
        with self.tx() as conn:
            for row in conn.execute(
                "SELECT id,state FROM jobs WHERE state in ('running','cancelling')"
            ).fetchall():
                state = "cancelled" if row["state"] == "cancelling" else "interrupted"
                conn.execute(
                    "UPDATE jobs SET state=?,message=?,updated=? WHERE id=?",
                    (state, "后台服务中断，核对用量后可重新发起", now(), row["id"]),
                )
                audit(conn, "system", state, row["id"])

    def claim(self, selected=None):
        with self.tx() as conn:
            row = conn.execute(
                "SELECT id FROM jobs WHERE state='queued' AND (? IS NULL OR id=?) ORDER BY created,rowid LIMIT 1",
                (selected, selected),
            ).fetchone()
            if not row:
                return None
            key = row["id"]
            conn.execute(
                "UPDATE jobs SET state='running',updated=? WHERE id=?", (now(), key)
            )
            audit(conn, "system", "start", key)
            return job(conn, key)

    def finish(self, key, state, result=None, message=""):
        with self.tx() as conn:
            current = job(conn, key)["state"]
            check(current in ("running", "cancelling"), "任务已结束")
            if current == "cancelling":
                state, result, message = "cancelled", None, ""
            conn.execute(
                "UPDATE jobs SET state=?,result=?,message=?,updated=? WHERE id=?",
                (state, encode(result), message, now(), key),
            )
            audit(conn, "system", state, key, message)

    def cancel(self, key, user):
        with self.tx() as conn:
            task = job(conn, key)
            check(task["action"] != "trace", "轨迹任务请从统一调度入口取消")
            current = task["state"]
            check(current in ("queued", "running"), "该状态不能取消")
            state = "cancelled" if current == "queued" else "cancelling"
            conn.execute(
                "UPDATE jobs SET state=?,updated=? WHERE id=?", (state, now(), key)
            )
            audit(conn, user, "cancel", key)

    def review(self, key, user, accept, note):
        with self.tx() as conn:
            current = job(conn, key)
            check(current["action"] != "trace", "轨迹任务只能向来源工作区发布")
            check(current["state"] == "review", "任务不在待审状态")
            check(current["author"] != user, "必须由另一位管理员审批")
            if accept:
                require(current["result"]["eligible"], "未通过验收")
                name = current["name"]
                rev = head(conn, name)["generation"]
                check(rev == current["generation"], "生效版本已变化，请重新评测")
                conn.execute(
                    "INSERT INTO releases(name,generation,job,actor,note,at) VALUES(?,?,?,?,?,?)",
                    (name, rev + 1, key, user, note, now()),
                )
            state = "approved" if accept else "rejected"
            conn.execute(
                "UPDATE jobs SET state=?,message=?,updated=? WHERE id=?",
                (state, note, now(), key),
            )
            audit(conn, user, state, key, note)

    def rollback(self, user, name, generation, note):
        with self.tx() as conn:
            current = head(conn, name)
            check(
                generation == current["generation"] and generation > 0, "版本已发生变化"
            )
            previous = conn.execute(
                "SELECT job FROM releases WHERE name=? AND generation=?",
                (name, generation - 1),
            ).fetchone()
            target = previous["job"] if previous else None
            require(
                target is None or job(conn, target)["state"] == "approved",
                "目标版本未经审批",
            )
            conn.execute(
                "INSERT INTO releases(name,generation,job,actor,note,at) VALUES(?,?,?,?,?,?)",
                (name, generation + 1, target, user, note, now()),
            )
            audit(conn, user, "rollback", name, note)

    def overview(self, offset=0, state=""):
        with self.tx(False) as conn:

            def rows(sql, *args):
                return [dict(r) for r in conn.execute(sql, args)]

            jobs = rows(
                """SELECT id,title,action,name,kind,author,owner,state,created,updated,tokens,progress,
                        json_extract(result,'$.after.score') score,json_extract(result,'$.saved') saved,
                        json_extract(spec,'$.target') target
                        FROM jobs WHERE (?='' OR state=?) ORDER BY created DESC,rowid DESC LIMIT 50 OFFSET ?""",
                state,
                state,
                offset,
            )
            releases = rows("""SELECT r.*,j.title,j.kind FROM releases r LEFT JOIN jobs j ON j.id=r.job
                        JOIN (SELECT name,max(generation) rev FROM releases GROUP BY name) h
                        ON h.name=r.name AND h.rev=r.generation ORDER BY r.seq DESC""")
            return dict(
                jobs=jobs,
                counts={
                    r[0]: r[1]
                    for r in conn.execute(
                        "SELECT state,count(*) FROM jobs GROUP BY state"
                    )
                },
                releases=releases,
                schedules=rows("""SELECT s.*,j.title,j.name FROM schedules s JOIN jobs j
                     ON s.source=j.id ORDER BY s.next_run"""),
                history=rows("SELECT * FROM releases ORDER BY seq DESC LIMIT 100"),
                audit=rows("SELECT * FROM audit ORDER BY seq DESC LIMIT 100"),
                totals=rows("""SELECT coalesce(sum(tokens),0) tokens,
                       coalesce(sum(CASE WHEN state='approved' AND action='optimize' THEN
                       json_extract(result,'$.saved') ELSE 0 END),0) saved FROM jobs""")[
                    0
                ],
            )

    def costs(self):
        """Reported use and holdout estimates are intentionally separate."""
        with self.tx(False) as conn:
            series = [
                dict(row)
                for row in conn.execute("""
                SELECT date(e.ts,'unixepoch','+8 hours') day,
                    sum(json_extract(e.data,'$.input')) input,
                    sum(json_extract(e.data,'$.output')) output,
                    sum(CASE WHEN j.action='execute' THEN json_extract(e.data,'$.total') ELSE 0 END) live,
                    sum(CASE WHEN json_extract(e.data,'$.phase')='propose' THEN json_extract(e.data,'$.total') ELSE 0 END) proposals,
                    sum(json_extract(e.data,'$.total')) total
                FROM events e JOIN jobs j ON e.job=j.id WHERE e.type='usage' AND
                   date(e.ts,'unixepoch','+8 hours') >=date('now','+8 hours','-29 days')
                GROUP BY day ORDER BY day DESC""")
            ]
            assets = [
                dict(row)
                for row in conn.execute("""
                SELECT j.id,j.name,j.generation,j.title,j.tokens cost,
                    json_extract(j.result,'$.saved') saved,
                    json_extract(j.result,'$.payback') payback,
                    json_array_length(j.spec,'$.holdout') cases,
                    json_extract(j.result,'$.before.tokens') baseline,
                    json_extract(j.result,'$.after.tokens') candidate,
                    (SELECT count(*) FROM jobs r WHERE r.parent=j.id AND r.action='execute' AND r.state='completed') executions,
                    (SELECT coalesce(sum(tokens),0) FROM jobs r WHERE r.parent=j.id AND r.action='execute') actual
                FROM jobs j WHERE j.state='approved' AND j.action='optimize'
                ORDER BY j.updated DESC LIMIT 100""")
            ]
            return dict(series=series, assets=assets)
