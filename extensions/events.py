"""Durable metadata only. Each projection commits its own cursor and changes atomically."""

import json
import re

from fastapi import Depends

from evolution.store import check

from .base import DB, admin, now


def register(app):
    db = DB(
        "events",
        """CREATE TABLE IF NOT EXISTS journal(
       seq INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,ref TEXT,at INTEGER,metrics TEXT,UNIQUE(kind,ref));""",
    )

    @app.post("/internal/v1/append")
    def append(b: dict):
        check(
            re.fullmatch(
                r"(documents|knowledge|evolution|sop|scheduler)\.[a-z_]+", b["kind"]
            )
            and re.fullmatch("[a-z0-9_-]{1,100}", b["key"]),
            "事件类型错误",
        )
        check(
            set(b["metrics"])
            <= {"pages", "input", "output", "total", "tables", "count"}
            and all(type(n) is int and n >= 0 for n in b["metrics"].values()),
            "仅允许数值",
        )
        with db.tx() as c:
            c.execute(
                "INSERT OR IGNORE INTO journal(kind,ref,at,metrics) VALUES(?,?,?,?)",
                (b["kind"], b["key"], now(), json.dumps(b["metrics"])),
            )
        return {"ok": True}

    @app.get("/internal/v1/events")
    def events(after: int = 0):
        with db.tx(False) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM journal WHERE seq>? ORDER BY seq LIMIT 100", (after,)
                )
            ]

    @app.get("/api/platform/events")
    def recent(user=Depends(admin)):
        with db.tx(False) as c:
            return [
                dict(r)
                for r in c.execute(
                    "SELECT seq,kind,at,metrics FROM journal ORDER BY seq DESC LIMIT 30"
                )
            ]
