"""Run the evaluation unit (including its transactional trace jobs) outside Hub."""

import json

from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from evolution.daily import install
from evolution.hub import API, AdminRoute, routes_for_center
from evolution.service import Center
from evolution.store import Conflict, check, head, job

from . import personal
from .adapter import Remote
from .base import ROOT, Identity, admin, call, emit, periodic
from .scheduler import Lease


class Evaluator(Center):
    min_auto_tokens = personal.MIN_TOKENS

    def __init__(self, folder, verify_admin):
        self.verify_admin = verify_admin

        def authorized(author):
            try:
                return verify_admin(author)
            except HTTPException:
                return False

        super().__init__(folder, authorized)

    @staticmethod
    def scheduling_enabled():
        try:
            return call("scheduler", "state", timeout=2)["policy"]["enabled"] is True
        except (Conflict, HTTPException, KeyError):
            return False

    def tick(self, ts):
        # Do not fill the shared evaluation queue while automation is paused.
        if self.scheduling_enabled():
            super().tick(ts)

    def run_one(self):
        # Only scheduled work and policy-triggered replays consume the shared
        # night pool. Manual admin actions remain accessible when it is stopped.
        with self.db.tx(False) as c:
            candidates = c.execute("""SELECT id,author,spec,
                (request_key LIKE 'schedule/%' OR (action='trace' AND json_extract(spec,'$.policy') IS NOT NULL)) auto
                FROM jobs WHERE state='queued' ORDER BY auto,created,rowid LIMIT 100""").fetchall()
        automatic = None
        for row in candidates:
            try:
                if row["auto"]:
                    if automatic is None:
                        automatic = self.scheduling_enabled()
                    if not automatic:
                        return False  # Manual jobs sort first.
                if not self.verify_admin(row["author"]) or not row["auto"]:
                    return super().run_one(row["id"])
                with Lease(
                    "evolution", row["id"], json.loads(row["spec"]).get("budget", 0)
                ) as lease:
                    if not lease:
                        continue
                    ran = super().run_one(row["id"])
                    result = self.db.detail(row["id"])
                    lease.actual = result["tokens"]
                    lease.outcome = (
                        "done"
                        if result["state"] in ("review", "completed", "blocked")
                        else "failed"
                    )
                    return ran
            except HTTPException:
                continue
            except Conflict:
                return False
        return False


def register(app):
    auth = Identity()
    center = Evaluator(ROOT / "evolution", auth.allowed)
    api = APIRouter(prefix=API, route_class=AdminRoute, dependencies=[Depends(admin)])
    install(
        app, api, admin, center, native=Remote(), can_schedule=center.scheduling_enabled
    )
    pages = routes_for_center(app, api, admin, center)
    personal.register(app, center, app.state.daily.native)
    app.include_router(api)
    app.include_router(pages)

    async def start():
        center.start()
        app.state.daily.start()

    async def close():
        await app.state.daily.pilot.close()
        await run_in_threadpool(app.state.daily.close)
        await run_in_threadpool(center.close)

    app.router.add_event_handler("startup", start)
    app.router.add_event_handler("shutdown", close)

    @app.get("/internal/v1/costs")
    def costs():
        return center.db.costs()

    @app.post("/internal/v1/statuses")
    def states(b: dict):
        with center.db.tx(False) as c:
            return dict(
                c.execute(
                    "SELECT id,state FROM jobs WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps(b["ids"]),),
                )
            )

    @app.post("/internal/v1/document")
    def submit(b: dict):
        user = auth.get_user(b["user"])
        check(user.is_admin and b["task"]["name"].startswith("pdf-"), "无权提交")
        spec = b["task"]
        with center.db.tx(False) as c:
            active = head(c, spec["name"])
            if active["job"]:
                spec["base"] = job(c, active["job"])["result"]["asset"]
        return dict(id=center.submit(user.user_id, user.username, b["key"], spec))

    with center.db.tx() as c:
        c.execute("CREATE TABLE IF NOT EXISTS delivered(seq INTEGER PRIMARY KEY)")

    def events():
        with center.db.tx(False) as c:
            rows = c.execute(
                "SELECT seq,data FROM events WHERE type='usage' AND seq NOT IN (SELECT seq FROM delivered) ORDER BY seq LIMIT 50"
            ).fetchall()
        for row in rows:
            usage = json.loads(row["data"])
            emit(
                "evolution.usage",
                str(row["seq"]),
                **{k: usage.get(k) or 0 for k in ("input", "output", "total")},
            )
            with center.db.tx() as c:
                c.execute("INSERT OR IGNORE INTO delivered VALUES(?)", (row["seq"],))

        with center.db.tx(False) as c:
            costs = c.execute(
                "SELECT id,usage FROM personal_flows WHERE usage IS NOT NULL AND sent=0 LIMIT 50"
            ).fetchall()
        for row in costs:
            usage = json.loads(row["usage"])
            emit(
                "evolution.usage",
                "personal-" + row["id"],
                **{key: usage[key] for key in ("input", "output", "total")},
            )
            with center.db.tx() as c:
                c.execute("UPDATE personal_flows SET sent=1 WHERE id=?", (row["id"],))

    periodic(app, events, 5)
