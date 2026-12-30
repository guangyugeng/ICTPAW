"""Durable job state, scoped cache, and lease handoff to the offline worker."""

import hashlib
import io
import json
import logging
import os
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from ..native import LOCAL, clean
from ..slots import digest, encode, require
from ..spec import number
from ..store import Conflict, Missing, audit, check, now
from .worker import PROFILE, VERSION, atomic, sha

LOG = logging.getLogger(__name__)
MIB = 1024 * 1024
MAX_PDF = 64 * MIB
SCHEMA = """
CREATE TABLE IF NOT EXISTS pdf_policy (
 id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER, start INTEGER, end INTEGER, max_docs INTEGER);
INSERT OR IGNORE INTO pdf_policy VALUES(1,1,1320,360,50);
CREATE TABLE IF NOT EXISTS pdf_jobs (
 id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, owner TEXT NOT NULL, scope TEXT NOT NULL,
 name TEXT NOT NULL, sha TEXT NOT NULL, pages INTEGER NOT NULL, state TEXT NOT NULL,
 created INTEGER NOT NULL, updated INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '',
 hits INTEGER NOT NULL DEFAULT 0, attempt INTEGER NOT NULL DEFAULT 0, run TEXT,
 report TEXT, output_sha TEXT, next_try INTEGER NOT NULL DEFAULT 0, mode TEXT DEFAULT 'auto',
 optimization TEXT, published TEXT);
CREATE INDEX IF NOT EXISTS pdf_by_owner ON pdf_jobs(owner,created);
CREATE TABLE IF NOT EXISTS pdf_starts (run TEXT PRIMARY KEY, started INTEGER NOT NULL);
"""


def window(ts, policy):
    today = datetime.fromtimestamp(ts, LOCAL).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    start, end = policy["start"], policy["end"]
    begin = today + timedelta(minutes=start)
    if start > end and begin.timestamp() > ts:
        begin -= timedelta(days=1)
    finish = begin + timedelta(minutes=(end - start) % 1440)
    return int(begin.timestamp()), int(finish.timestamp())


def inspect_pdf(raw):
    from pypdf import PdfReader

    require(
        0 < len(raw) <= MAX_PDF and b"%PDF-" in raw[:1024],
        "请选择 64 MiB 以内的 PDF 文件",
    )
    try:
        doc = PdfReader(io.BytesIO(raw))
        pages = 0 if doc.is_encrypted else len(doc.pages)
    except Exception:
        raise ValueError("PDF 无法打开，请先检查文件") from None
    require(0 < pages <= 1200, "暂不接受加密文件、空文件或超过 1200 页的 PDF")
    return pages


def policy_row(c):
    data = dict(c.execute("SELECT * FROM pdf_policy").fetchone())
    data["enabled"] = bool(data["enabled"])
    return data


def lookup(c, key, owner=None):
    row = c.execute("SELECT * FROM pdf_jobs WHERE id=?", (key,)).fetchone()
    if not row or (owner is not None and row["owner"] != owner):
        raise Missing("文档不存在或不可访问")
    return dict(row)


def change(c, key, state, note="", actor="system", **values):
    fields = dict(state=state, note=note, updated=now(), **values)
    c.execute(
        "UPDATE pdf_jobs SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
        (*fields.values(), key),
    )
    audit(c, actor, "pdf." + state, key, note)


class Library:
    def __init__(self, center, native, *, control=None):
        self.control = control
        self.center, self.native, self.db = center, native, center.db
        self.root = self.db.path.parent / "pdf"
        self.exchange = Path(
            os.getenv("ICTPAW_MINERU_EXCHANGE", self.root / "exchange")
        )
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.exchange.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.stop = threading.Event()
        self.thread = None
        with self.db.tx(False) as c:
            c.executescript(SCHEMA)

    def start(self):
        self.stop.clear()
        self.thread = threading.Thread(target=self.loop, name="hub-pdf", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(55)

    def loop(self):
        while not self.stop.is_set():
            try:
                self.tick(now())
            except Exception as exc:
                LOG.error("PDF dispatcher: %s", type(exc).__name__)
            self.stop.wait(4)

    def settings(self, actor, data):
        if self.control:
            return self.control.settings(actor, data)
        start = number(data["start"], 0, 1439)
        end = number(data["end"], 0, 1439)
        limit = number(data["max_docs"], 1, 500)
        require(
            type(data["enabled"]) is bool and 0 < (end - start) % 1440 <= 720,
            "执行窗口须为 1 分钟至 12 小时",
        )
        with self.db.tx() as c:
            c.execute(
                "UPDATE pdf_policy SET enabled=?,start=?,end=?,max_docs=?",
                (data["enabled"], start, end, limit),
            )
            audit(c, actor, "pdf.policy", "mineru", encode(policy_row(c)))
            return policy_row(c)

    def live(self, ts):
        try:
            signal = self.exchange / "heartbeat"
            return (
                abs(ts - signal.stat().st_mtime) < 35 and signal.read_text() == PROFILE
            )
        except OSError:
            return False

    def scope(self, owner, agent):
        records = [
            r
            for r in self.native.service.list(owner)
            if r.owner_user_id == owner and r.runtime_type == "qwenpaw"
        ]
        check(records, "请先打开个人工作区")
        r = next((r for r in records if r.metadata.get("hub_default")), records[0])
        choices = self.native.agents(r.runtime_id)
        if not agent and len(choices) == 1:
            agent = choices[0]["id"]
        check(any(agent == a["id"] for a in choices), "请在工作区指定接收文档的智能体")
        scope = self.native.context(r.runtime_id, agent)
        check(scope["owner"] == owner, "工作区归属已变化")
        return scope

    def enqueue(self, owner, agent, name, raw):
        scope = self.scope(owner, agent)
        checksum = hashlib.sha256(raw).hexdigest()
        fingerprint = digest([scope["id"], owner, checksum, VERSION, PROFILE])
        name = clean(name, 140).replace("\n", " ").replace("\r", " ") or "document.pdf"
        pages = inspect_pdf(raw)
        with self.db.tx() as c:
            item = c.execute(
                "SELECT * FROM pdf_jobs WHERE fingerprint=?", (fingerprint,)
            ).fetchone()
            if item:
                key = item["id"]
                c.execute("UPDATE pdf_jobs SET hits=hits+1 WHERE id=?", (key,))
                audit(c, owner, "pdf.reuse", key, item["state"])
                return dict(id=key, state=item["state"], cached=True)
            count = c.execute(
                "SELECT count(*) FROM pdf_jobs WHERE owner=? AND state NOT IN ('ready','cancelled')",
                (owner,),
            ).fetchone()[0]
            check(count < 100, "待处理文档已达上限")
            key = uuid4().hex
            path = self.root / key
            path.mkdir(mode=0o700)
            atomic(path / "source.pdf", raw)
            c.execute(
                """INSERT INTO pdf_jobs(id,fingerprint,owner,scope,name,sha,pages,state,created,updated)
                VALUES(?,?,?,?,?,?,?,'queued',?,?)""",
                (
                    key,
                    fingerprint,
                    owner,
                    encode(scope),
                    name,
                    checksum,
                    pages,
                    now(),
                    now(),
                ),
            )
            audit(c, owner, "pdf.queued", key, f"{pages} 页")
            return dict(id=key, state="queued", cached=False)

    def snapshot(self, owner, admin, offset):
        ts = now()
        with self.db.tx(False) as c:
            policy = self.control.policy() if self.control else policy_row(c)
            begin, end = window(ts, policy)
            counts = dict(
                c.execute(
                    "SELECT state,count(*) FROM pdf_jobs WHERE owner=? GROUP BY state",
                    (owner,),
                )
            )
            evaluation = (
                "NULL"
                if self.control
                else "(SELECT state FROM jobs WHERE jobs.id=pdf_jobs.optimization)"
            )
            rows = c.execute(
                f"""SELECT id,name,pages,state,updated,hits,note,report,attempt,optimization,published,
                       json_extract(scope,'$.agent') agent,
                       {evaluation} evaluation
                       FROM pdf_jobs WHERE owner=? ORDER BY created DESC,rowid DESC LIMIT 30 OFFSET ?""",
                (owner, offset),
            )
            items = [dict(r, report=json.loads(r["report"] or "null")) for r in rows]
            if self.control and admin:
                self.control.statuses(items)
            summary = (
                dict(c.execute("SELECT state,count(*) FROM pdf_jobs GROUP BY state"))
                if admin
                else None
            )
            return dict(
                items=items,
                counts=counts,
                admin=admin,
                summary=summary,
                policy=policy,
                online=self.live(ts),
                window=bool(policy["enabled"] and begin <= ts < end),
                revision=VERSION,
                offset=offset,
            )

    def action(self, owner, key, command):
        with self.db.tx() as c:
            row = lookup(c, key, owner)
            if command == "cancel":
                check(
                    row["state"] in ("queued", "parsing", "waiting"), "当前状态无法取消"
                )
                change(c, key, "cancelled", actor=owner, run=None)
            elif command == "sync":
                check(row["state"] == "ready" and row["output_sha"], "暂无可同步的缓存")
                change(
                    c,
                    key,
                    "waiting",
                    "从已校验图文包恢复知识条目",
                    actor=owner,
                    next_try=0,
                )
            elif command == "retry":
                check(
                    row["state"] in ("failed", "cancelled", "waiting", "review"),
                    "当前状态无需重试",
                )
                change(
                    c,
                    key,
                    "waiting" if row["output_sha"] else "queued",
                    actor=owner,
                    next_try=0,
                    run=None,
                )
            else:
                raise ValueError("未知操作")
        if command == "cancel" and row["run"]:
            shutil.rmtree(self.exchange / row["run"], ignore_errors=True)
            if self.control:
                self.control.settle(row["run"], "cancelled")
        return {"ok": True}

    def tick(self, ts):
        with self.db.tx(False) as c:
            running = c.execute(
                "SELECT * FROM pdf_jobs WHERE state='parsing'"
            ).fetchone()
        if running:
            if self.control:
                self.control.settle(running["run"])
            self.collect(dict(running), ts)
        if self.stop.is_set():
            return
        with self.db.tx() as c:
            row = c.execute(
                """SELECT * FROM pdf_jobs WHERE state IN ('waiting','publishing')
                        AND next_try<=? ORDER BY updated LIMIT 1""",
                (ts,),
            ).fetchone()
            if row:
                change(c, row["id"], "publishing")
        if row:
            self.publish(dict(row), ts)
        if self.stop.is_set() or not self.live(ts):
            return
        with self.db.tx() as c:
            policy = self.control.policy() if self.control else policy_row(c)
            begin, end = window(ts, policy)
            if not policy["enabled"] or not begin <= ts < end:
                return
            if c.execute("SELECT 1 FROM pdf_jobs WHERE state='parsing'").fetchone():
                return
            if not self.control and (
                c.execute(
                    "SELECT count(*) FROM pdf_starts WHERE started>=? AND started<?",
                    (begin, end),
                ).fetchone()[0]
                >= policy["max_docs"]
            ):
                return
            if not self.control and any(
                getattr(self.native.gateway.limiter, "active", {}).values()
            ):
                return
            row = c.execute(
                "SELECT * FROM pdf_jobs WHERE state='queued' ORDER BY created,rowid LIMIT 1"
            ).fetchone()
            if not row:
                return
            if not self.control:
                scope = json.loads(row["scope"])
                try:
                    current = self.native.service.get(scope["runtime"])
                    from ..native import uid

                    check(
                        current.owner_user_id == row["owner"]
                        and uid(
                            current.runtime_id,
                            current.tenant_id,
                            current.owner_user_id,
                            current.created_at,
                            scope["agent"],
                        )
                        == scope["id"],
                        "工作区已变更",
                    )
                    owner = self.native.auth.get_user(row["owner"])
                    check(owner and not owner.disabled, "用户已停用")
                except (ValueError, KeyError, Conflict, AttributeError):
                    change(c, row["id"], "failed", "工作区或用户已失效")
                    return
            run = uuid4().hex
            key = row["id"]
            if self.control:
                permit = self.control.admit(run)
                if not permit.get("id"):
                    return
                end = permit["until"]
            target = self.exchange / run
            target.mkdir(mode=0o700)
            shutil.copyfile(self.root / key / "source.pdf", target / "source.pdf")
            c.execute("INSERT INTO pdf_starts VALUES(?,?)", (run, ts))
            change(c, key, "parsing", run=run, attempt=row["attempt"] + 1)
            request = dict(sha=row["sha"], mode=row["mode"], profile=PROFILE, until=end)
        # Commit the lease first. Only a completely written request is visible.
        if target.is_dir():
            atomic(target / "request.json", encode(request).encode())

    def collect(self, row, ts):
        from .quality import verify

        folder = self.exchange / row["run"]
        result = folder / "result.zip"
        key = row["id"]
        changes = dict(run=None)
        if result.is_file() and not result.is_symlink():
            try:
                require(result.stat().st_size <= 256 * MIB, "结果包超过 256 MiB")
                saved = self.root / key / "result.zip"
                shutil.copyfile(result, saved)
                report = verify(saved, row)
                changes.update(
                    state="waiting", report=encode(report), output_sha=sha(saved)
                )
            except Exception as exc:
                retry = row["mode"] == "auto" and row["attempt"] == 1
                reason = (
                    str(exc)
                    if type(exc) is ValueError and str(exc).startswith("质检")
                    else "解析结果不完整"
                )
                changes.update(
                    state="queued" if retry else "review",
                    mode="ocr",
                    note=reason + ("，改用视觉识别复测" if retry else "，请核对原件"),
                )
        elif (folder / "error").exists():
            changes.update(
                state="failed", note="MinerU 执行失败，请检查离线模型、资源和原件"
            )
        elif ts - row["updated"] > 43200 or (
            ts - row["updated"] > 180 and not self.live(ts)
        ):
            changes.update(state="failed", note="解析超时，请检查服务后重试")
        elif not (folder / "started").exists():
            with self.db.tx(False) as c:
                policy = self.control.policy() if self.control else policy_row(c)
            begin, end = window(ts, policy)
            if (
                policy["enabled"]
                and begin <= ts < end
                and (folder / "request.json").exists()
                and ts - row["updated"] < 120
            ):
                return
            changes.update(state="queued", note="尚未开始，等待下个可用时段")
        else:
            return
        with self.db.tx() as c:
            if lookup(c, key)["run"] == row["run"]:
                change(c, key, **changes)
        shutil.rmtree(folder, ignore_errors=True)
        if self.control:
            self.control.settle(
                row["run"], "done" if "output_sha" in changes else "failed"
            )

    def publish(self, row, ts):
        from .quality import write_memory

        key = row["id"]
        try:
            path = self.root / key / "result.zip"
            check(sha(path) == row["output_sha"], "结果已变化")
            dest = (
                self.control.publish(row, path)
                if self.control
                else write_memory(self.native, row, path, self.stop)
            )
        except Exception as exc:
            LOG.warning("ReMe publish deferred %s: %s", key, type(exc).__name__)
            with self.db.tx() as c:
                change(
                    c,
                    key,
                    "waiting",
                    "请启动原工作区并检查 ReMe 配置或文件冲突，5 分钟后重试",
                    next_try=ts + 300,
                )
            return
        with self.db.tx() as c:
            change(c, key, "ready", "已写入 ReMe 并读回核对", published=dest)
