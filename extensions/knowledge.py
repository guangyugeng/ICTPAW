"""Isolated ReMe publisher. No permanent copy of the submitted artifact."""

import base64
import json
import tempfile
import threading
from pathlib import Path

from fastapi import Depends, Header, Request
from starlette.concurrency import run_in_threadpool

from evolution.documents.quality import indexed, verify, write_memory
from evolution.documents.worker import sha
from evolution.store import check

from .adapter import Remote
from .base import DB, call, emit, member, now, periodic
from .scheduler import Lease, bounds


def register(app):
    db = DB(
        "knowledge",
        """CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY,owner TEXT,scope TEXT,
    published TEXT,sha TEXT,updated INTEGER,pages INTEGER,delivered INTEGER);""",
    )
    with db.tx() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS checks(id TEXT PRIMARY KEY,at INTEGER,ok INTEGER)"
        )
    stop = threading.Event()
    app.router.add_event_handler("shutdown", stop.set)
    native = Remote()

    def save(row, path):
        check(
            sha(path) == row["output_sha"]
            and json.loads(row["scope"])["owner"] == row["owner"],
            "来源异常",
        )
        verify(path, row)
        target = write_memory(native, row, path, stop)
        with db.tx() as c:
            c.execute("DELETE FROM checks WHERE id=?", (row["id"],))
            c.execute(
                "INSERT OR REPLACE INTO entries VALUES(?,?,?,?,?,?,?,0)",
                (
                    row["id"],
                    row["owner"],
                    row["scope"],
                    target,
                    row["output_sha"],
                    now(),
                    row["pages"],
                ),
            )
        return {"path": target}

    @app.post("/internal/v1/publish")
    async def publish(request: Request, x_document: str = Header()):
        data = json.loads(base64.b64decode(x_document, validate=True))
        with tempfile.TemporaryDirectory(dir=db.path.parent) as tmp:
            path = Path(tmp) / "input.zip"
            with path.open("wb") as output:
                async for chunk in request.stream():
                    check(output.tell() + len(chunk) <= 256 * 1024**2, "附件过大")
                    await run_in_threadpool(output.write, chunk)
            return await run_in_threadpool(save, data, path)

    @app.post("/internal/v1/index")
    def index(b: dict):
        with db.tx(False) as c:
            row = c.execute(
                "SELECT * FROM entries WHERE id=? AND owner=?", (b["id"], b["owner"])
            ).fetchone()
        check(row, "未找到索引")
        return dict(indexed=probe(row))

    def probe(row):
        result = indexed(native, dict(row))
        with db.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO checks VALUES(?,?,?)",
                (row["id"], now(), result),
            )
        return result

    def audit_index():
        state = call("scheduler", "state", timeout=2)
        if not state["window"]:
            return
        begin, _ = bounds(now(), state["policy"])
        with db.tx(False) as c:
            row = c.execute(
                "SELECT * FROM entries WHERE id NOT IN (SELECT id FROM checks WHERE at>=?) ORDER BY updated LIMIT 1",
                (begin,),
            ).fetchone()
        if not row:
            return
        work = "check-" + row["id"] + "-" + str(begin)
        with Lease("knowledge", work) as lease:
            if lease:
                try:
                    probe(row)
                except Exception:
                    with db.tx() as c:
                        c.execute(
                            "INSERT OR REPLACE INTO checks VALUES(?,?,NULL)",
                            (row["id"], now()),
                        )
                    raise

    periodic(app, audit_index, 20)

    @app.get("/api/platform/knowledge")
    def entries(user=Depends(member)):
        with db.tx(False) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT entries.id,published,pages,updated,checks.ok AS indexed,checks.at AS checked FROM entries LEFT JOIN checks USING(id) WHERE owner=? ORDER BY updated DESC LIMIT 50",
                    (user.user_id,),
                )
            ]

    def publish_events():
        with db.tx(False) as c:
            rows = c.execute(
                "SELECT * FROM entries WHERE delivered=0 LIMIT 10"
            ).fetchall()
        for r in rows:
            emit("knowledge.ready", r["id"], pages=r["pages"])
            with db.tx() as c:
                c.execute("UPDATE entries SET delivered=1 WHERE id=?", (r["id"],))

    periodic(app, publish_events, 5)
