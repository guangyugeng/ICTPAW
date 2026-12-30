"""A single local dispatcher per Hub. Queues outlive processes and do not block HTTP."""

import asyncio
import fcntl
import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from .bridge import Pool, labels
from .engine import Experiment
from .flow import execute, qualify
from .model import Model, identity
from .registry import defaults, resolve
from .slots import require
from .spec import needs_model, number, string, validate
from .store import PROFILE, Store, audit, check, head, job, log, now, queue

ZONE = timezone(timedelta(hours=8))
LOG = logging.getLogger(__name__)


def next_run(timestamp, hour, minute):
    current = datetime.fromtimestamp(timestamp, ZONE)
    target = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= current:
        target += timedelta(days=1)
    return int(target.timestamp())


class Cancelled(Exception):
    pass


class Center:
    def __init__(self, folder, authorized):
        self.db = Store(folder)
        self.authorized = authorized
        self.pool = Pool()
        self.thread = None
        self.stop = threading.Event()
        self.wakeup = threading.Event()
        self.lock = None

    def start(self):
        self.lock = self.db.path.with_suffix(".worker.lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise RuntimeError("该 Hub 已有自进化后台进程，请使用单 worker") from None
        self.stop.clear()
        self.db.recover()
        if hasattr(self, "pilot"):
            self.pilot.start()
        self.thread = threading.Thread(
            target=self.loop, name="hub-evolution", daemon=True
        )
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wakeup.set()
        if self.thread:
            self.thread.join(timeout=100)
            if self.thread.is_alive():
                LOG.warning("Waiting for the current adapter operation to finish")
                return
        else:
            self.pool.close()

    def loop(self):
        try:
            while not self.stop.is_set():
                try:
                    self.wakeup.clear()
                    self.tick(now())
                    if self.run_one():
                        continue
                except Exception:
                    LOG.exception("Evolution queue could not advance")
                self.wakeup.wait(5)
        finally:
            self.pool.close()
            self.lock.close()

    def current(self):
        with self.db.tx(False) as conn:
            ref = head(conn, PROFILE)
            return job(conn, ref["job"])["pins"] if ref["job"] else None

    def submit(self, user, username, key, payload, action="optimize", parent=None):
        if action == "qualify":
            pins = resolve(payload)
            data = dict(
                name=PROFILE,
                kind="components",
                title="验证组件组合 · " + " / ".join(labels(pins).values()),
                slots=payload,
            )
            model = None
        else:
            data = validate(payload)
            model = identity() if needs_model(data) else None
            active = self.current()
            pins = resolve(labels(active) if active else defaults())
            require(not active or active == pins, "组件摘要已变化，请先重新验证")
        with self.db.tx() as conn:
            result = queue(conn, action, user, username, data, pins, model, key, parent)
        self.wakeup.set()
        return result

    def run_asset(self, user, username, key, name, value):
        string(value, 2048)
        require("${" not in value and name != PROFILE, "不支持的输入")
        with self.db.tx() as conn:
            active = head(conn, name)
            check(active["job"] is not None, "没有生效版本")
            source = job(conn, active["job"])
            spec = dict(
                name=name,
                title="试运行 · " + name,
                kind=source["kind"],
                asset=source["result"]["asset"],
                input=value,
                budget=source["spec"]["budget"],
            )
            evidence = conn.execute(
                "SELECT data FROM events WHERE job=? AND type='etch' ORDER BY seq DESC LIMIT 1",
                (active["job"],),
            ).fetchone()
            if evidence:
                plan = json.loads(evidence["data"])
                if plan["status"] == "verified":
                    spec["plan"] = plan["plan"]
            model = source["model"] if "model" in spec["asset"]["steps"] else None
            result = queue(
                conn,
                "execute",
                user,
                username,
                spec,
                source["pins"],
                model,
                key,
                source["id"],
            )
        self.wakeup.set()
        return result

    def retry(self, user, username, key, source):
        with self.db.tx() as conn:
            task = job(conn, source)
            check(task["action"] != "trace", "请从原始轨迹重新提交，避免误用历史规则")
            check(
                task["state"]
                in ("failed", "interrupted", "cancelled", "blocked", "rejected"),
                "不允许重复运行",
            )
            if task["action"] == "execute":
                check(head(conn, task["name"])["job"] == task["parent"], "版本已撤回")
            result = queue(
                conn,
                task["action"],
                user,
                username,
                task["spec"],
                task["pins"],
                task["model"],
                key,
                task["parent"] if task["action"] == "execute" else source,
            )
        self.wakeup.set()
        return result

    def review(self, key, user, accept, note):
        if accept:
            with self.db.tx(False) as conn:
                data = job(conn, key)
            require(data["pins"] == resolve(labels(data["pins"])), "组件已变化")
            require(not data["model"] or data["model"] == identity(), "模型配置已变化")
        self.db.review(key, user, accept, note)

    def schedule(self, user, username, source, hour, minute, enabled):
        number(hour, 0, 23)
        number(minute, 0, 59)
        require(type(enabled) is bool, "启用状态无效")
        with self.db.tx() as conn:
            task = job(conn, source)
            check(task["action"] == "optimize", "仅优化任务可定时")
            ts = next_run(now(), hour, minute)
            conn.execute(
                """INSERT INTO schedules(id,source,author,owner,hour,minute,enabled,next_run)
                 VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET hour=excluded.hour,minute=excluded.minute,
                 enabled=excluded.enabled,author=excluded.author,owner=excluded.owner,next_run=excluded.next_run""",
                (uuid4().hex, source, user, username, hour, minute, int(enabled), ts),
            )
            audit(
                conn,
                user,
                "schedule" if enabled else "disable",
                source,
                f"{hour:02d}:{minute:02d} UTC+8",
            )

    def tick(self, ts):
        with self.db.tx() as conn:
            rows = conn.execute(
                "SELECT * FROM schedules WHERE enabled=1 AND next_run<=?", (ts,)
            ).fetchall()
            for row in rows:
                src = job(conn, row["source"])
                due = row["next_run"]
                conn.execute(
                    "UPDATE schedules SET next_run=? WHERE id=?",
                    (next_run(ts, row["hour"], row["minute"]), row["id"]),
                )
                try:
                    check(0 <= ts - due < 3600, "已错过一小时执行窗口")
                    check(
                        self.authorized(row["author"]), "定时任务创建人已失去管理员权限"
                    )
                    pending = conn.execute(
                        """SELECT id FROM jobs WHERE name=? AND action='optimize'
                    AND state IN ('queued','running','review','cancelling')""",
                        (src["name"],),
                    ).fetchone()
                    check(not pending, "同一资产仍有待处理任务")
                    current = head(conn, src["name"])
                    spec = src["spec"]
                    if current["job"]:
                        active = job(conn, current["job"])
                        check(
                            active["pins"] == src["pins"]
                            and active["model"] == src["model"],
                            "组件或模型已切换，请重建计划",
                        )
                        spec = validate({**spec, "base": active["result"]["asset"]})
                    key = queue(
                        conn,
                        "optimize",
                        row["author"],
                        row["owner"],
                        spec,
                        src["pins"],
                        src["model"],
                        f"schedule/{row['id']}/{due}",
                        src["id"],
                    )
                    conn.execute(
                        "UPDATE schedules SET last_job=? WHERE id=?", (key, row["id"])
                    )
                except (ValueError, RuntimeError) as exc:
                    audit(conn, "system", "schedule.skip", src["id"], str(exc)[:200])

    def run_one(self, selected=None):
        task = self.db.claim(selected) if selected else self.db.claim()
        if not task:
            return False
        key = task["id"]
        if task["action"] == "trace":
            # Same durable FIFO and process lock as managed tasks. The native
            # async gateway belongs to the Hub event loop, not this dispatcher.
            future = asyncio.run_coroutine_threadsafe(self.pilot.once(key), self.pilot.loop)
            future.result()
            return True
        pins = task["pins"]
        spec = task["spec"]

        def guard():
            if self.stop.is_set():
                raise InterruptedError()
            with self.db.tx(False) as conn:
                if (
                    conn.execute(
                        "SELECT state FROM jobs WHERE id=?", (key,)
                    ).fetchone()[0]
                    == "cancelling"
                ):
                    raise Cancelled()
                if task["action"] == "execute":
                    check(
                        head(conn, task["name"])["job"] == task["parent"],
                        "生效版本已撤回",
                    )

        def emit(kind, data):
            with self.db.tx() as conn:
                log(conn, key, kind, data)

        self.pool.check = guard
        try:
            guard()
            require(self.authorized(task["author"]), "任务发起人已失去管理员权限")
            require(resolve(labels(pins)) == pins, "组件摘要不匹配，请恢复原版本")
            require(not task["model"] or identity() == task["model"], "模型配置已变化")
            # Bound memory even if many revisions are staged over time.
            for name in list(self.pool.workers):
                if name not in labels(pins).values():
                    self.pool.workers.pop(name).close()
            if task["action"] == "qualify":
                self.pool.close()
                evidence = qualify(
                    self.pool,
                    pins,
                    log=lambda role, v: emit("component", dict(role=role, version=v)),
                )
                result = dict(eligible=True, evidence=evidence)
                state = "review"
            elif task["action"] == "execute":
                meter = Model(spec["budget"], lambda data: emit("usage", data))
                result = execute(
                    self.pool, pins, spec["asset"], spec["input"], meter, guard
                )
                if "plan" in spec:
                    worker = self.pool.get("etch", pins["etch"])
                    if "verify" in worker.ident["methods"]:
                        proof = self.pool.invoke(
                            pins,
                            "etch",
                            "verify",
                            dict(plan=spec["plan"], rows=result["trace"]),
                        )
                    else:
                        # Existing jobs can still use the exact protocol of pre-upgrade slots.
                        proof = dict(verified=False, reason="legacy-adapter")
                    result["etch"] = proof
                    emit("replay", proof)
                state = "completed"
            else:
                result = Experiment(self.pool, pins, spec, emit, guard).run()
                state = "review" if result["eligible"] else "blocked"
            guard()
            self.db.finish(key, state, result)
        except Cancelled:
            self.db.finish(key, "cancelled")
        except InterruptedError:
            self.db.finish(key, "interrupted", message="后台停止，核对用量后可重试")
        except Exception as exc:
            if os.getenv("BRIDGE_DEBUG") == "1":
                LOG.exception("Failed task %s", key)
            msg = (
                str(exc)
                if isinstance(exc, (ValueError, RuntimeError, TimeoutError))
                else "请检查组件状态及后台日志"
            )
            self.db.finish(key, "failed", message=f"{type(exc).__name__} · {msg[:240]}")
        finally:
            self.pool.check = lambda: None
        return True
