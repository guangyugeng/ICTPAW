"""Document state and evidence stay private to the document service."""

import base64
import json

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from evolution.documents.api import install
from evolution.documents.library import Library
from evolution.hub import SHELL, WEB, AdminRoute
from evolution.store import Conflict, check

from .adapter import Remote
from .base import DB, Identity, admin, call, emit, periodic
from .scheduler import DEFAULTS


class Ports:
    def __init__(self):
        self.db = DB(
            "documents",
            """CREATE TABLE IF NOT EXISTS audit(
        seq INTEGER PRIMARY KEY, actor TEXT,action TEXT,ref TEXT,note TEXT,at INTEGER);
        CREATE TABLE IF NOT EXISTS delivered(id TEXT PRIMARY KEY);""",
        )

    def submit(self, user, username, key, task):
        return call(
            "evolution", "document", dict(user=user, key=key, task=task), timeout=60
        )["id"]

    def statuses(self, items):
        ids = [i["optimization"] for i in items if i["optimization"]]
        if not ids:
            return
        try:
            states = call("evolution", "statuses", dict(ids=ids), timeout=2)
        except Conflict:
            states = {}
        for row in items:
            if row["optimization"]:
                row["evaluation"] = states.get(row["optimization"], "暂不可用")

    def settings(self, actor, data):
        return call("scheduler", "pdf-policy", dict(actor=actor, patch=data))

    def policy(self):
        try:
            return call("scheduler", "state", timeout=2)["policy"]
        except Conflict:
            return dict(DEFAULTS, enabled=False)

    def admit(self, run):
        return call("scheduler", "grant", dict(module="documents", work=run), timeout=3)

    def settle(self, run, outcome=None):
        try:
            call(
                "scheduler",
                "settle",
                dict(module="documents", work=run, outcome=outcome),
                timeout=2,
            )
        except Conflict:
            pass

    def publish(self, row, path):
        info = {
            k: row[k]
            for k in (
                "id",
                "scope",
                "sha",
                "mode",
                "output_sha",
                "name",
                "pages",
                "owner",
            )
        }
        headers = {"X-Document": base64.b64encode(json.dumps(info).encode()).decode()}
        with path.open("rb") as f:
            return call(
                "knowledge", "publish", headers=headers, content=f, timeout=300
            )["path"]

    def indexed(self, row):
        return call(
            "knowledge", "index", dict(id=row["id"], owner=row["owner"]), timeout=40
        )["indexed"]

    def outbox(self):
        with self.db.tx(False) as c:
            rows = c.execute("""SELECT id,pages,report FROM pdf_jobs WHERE output_sha IS NOT NULL
                AND id NOT IN (SELECT id FROM delivered) LIMIT 10""").fetchall()
        for r in rows:
            emit(
                "documents.parsed",
                r["id"],
                pages=r["pages"],
                tables=json.loads(r["report"])["tables"],
            )
            with self.db.tx() as c:
                c.execute("INSERT OR IGNORE INTO delivered VALUES(?)", (r["id"],))


def register(app):
    ports = Ports()
    lib = Library(ports, Remote(), control=ports)
    app.state.auth_service = Identity()
    api = APIRouter(
        prefix="/api/hub/evolution",
        route_class=AdminRoute,
        dependencies=[Depends(admin)],
    )
    app.include_router(install(app, api, admin, ports, library=lib))
    app.include_router(api)

    @app.get("/hub/evolution/{file}")
    def page(file: str):
        check(
            file in ("documents.html", "documents.css", "documents.js", "style.css"),
            "未知资源",
        )
        headers = dict(SHELL)
        headers["Content-Security-Policy"] += "; img-src 'self' blob:"
        return FileResponse(WEB / file, headers=headers)

    app.router.add_event_handler("startup", lib.start)
    app.router.add_event_handler("shutdown", lib.close)
    periodic(app, ports.outbox, 5)
