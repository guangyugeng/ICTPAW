"""Standalone AgentScope SOP runner and public skill discovery."""

import asyncio
import hashlib
import json

from starlette.concurrency import run_in_threadpool

from .adapter import Remote
from . import python_sop
from .flow_assets import recipe
from .base import ROOT, Identity, call, emit, member, now, periodic
from .scheduler import Lease, bounds
from .sopkit.hub import Center, mount
from .sopkit.sources import MAX_DOC, MAX_SCAN, NAME
from .sopkit.store import require


class Workflows(Center):
    def scan(self, user):
        sources = []
        size = 0
        records = self.service.list(user.user_id)
        require(bool(records), "请先打开个人工作区", 409)
        for record in records:
            rid = record.runtime_id
            for agent in self.service.agents(rid):
                scope = self.service.context(rid, agent["id"])
                get = lambda path, **kw: self.service.call(scope, "GET", path, **kw)
                for skill in get("skills"):
                    name = skill["name"]
                    if (
                        not skill["enabled"]
                        or not NAME.fullmatch(name)
                        or name in (".", "..")
                    ):
                        continue
                    cursor = None
                    for _ in range(100):
                        params = dict(root="workspace", path=f"skills/{name}/scripts")
                        if cursor:
                            params["cursor"] = cursor
                        listing = get("workspace/tree", params=params, missing=True)
                        if not listing:
                            break
                        for e in listing["entries"]:
                            f = e["name"]
                            if (
                                e["kind"] != "file"
                                or not f.endswith(".batch.json")
                                or not NAME.fullmatch(f)
                            ):
                                continue
                            raw = get(f"skills/{name}/files/scripts/{f}")["content"]
                            size += len(raw.encode())
                            require(
                                len(raw.encode()) <= MAX_DOC
                                and size <= MAX_SCAN
                                and len(sources) < 100,
                                "技能清单过大",
                                413,
                            )
                            text = get(f"skills/{name}")["content"]
                            sources.append(
                                dict(
                                    agent=agent["id"],
                                    skill=name,
                                    file=f,
                                    batch=json.loads(raw),
                                    instructions=hashlib.sha256(
                                        text.encode()
                                    ).hexdigest(),
                                )
                            )
                        if not listing["has_more"]:
                            break
                        cursor = listing["next_cursor"]
                    else:
                        require(False, "清单分页不完整")
        return self.db.sync(user, sources)

    async def sync(self, user, records=None):
        async with self.scanning.setdefault(user.user_id, asyncio.Lock()):
            result = await run_in_threadpool(self.scan, user)
            self.warnings[user.user_id] = result["errors"]
            return result


def register(app):
    center = Workflows(ROOT / "workflows", Identity(), Remote(), None, None, None)
    python_sop.register(app, center)
    mount(app, None, None, None, None, None, member, center=center)

    @app.post("/internal/v1/from-flow")
    def from_flow(body: dict):
        # Delivery to the workflow module imports an owner-bound draft only.
        user = center.auth.get_user(body["owner"])
        require(
            user and user.user_id == body["owner"] and not user.disabled, "身份已变化"
        )
        name = "flow-" + body["asset"][:20]
        batch = recipe(body["route"])
        require(batch and NAME.fullmatch(name), "无效动作")
        result = center.db.sync(
            user,
            [
                dict(
                    agent=body["agent"],
                    skill=name,
                    file=name + ".batch.json",
                    batch=batch,
                )
            ],
            manual=True,
        )
        require(not result["errors"], "无法写入 SOP 草稿")
        source = f"upload/{body['agent']}/{name}/{name}.batch.json"
        with center.db.tx(False) as c:
            item = c.execute(
                "SELECT id, body FROM versions WHERE owner=? AND source=? AND current=1",
                (user.user_id, source),
            ).fetchone()
            require(
                item and json.loads(item[1])["actions"] == batch["actions"],
                "SOP 读回失败",
            )
            return dict(version=item[0])

    @app.post("/internal/v1/flow-runs")
    def flow_runs(body: dict):
        # Never trust a client-reported zero. Only the built-in non-model
        # actions pinned to the original version qualify as a direct SOP run.
        name = "flow-" + body["asset"][:20]
        source = f"upload/{body['agent']}/{name}/{name}.batch.json"
        batch = recipe(body["route"])
        with center.db.tx(False) as c:
            row = c.execute(
                "SELECT body FROM versions WHERE id=? AND owner=? AND source=?",
                (body["version"], body["owner"], source),
            ).fetchone()
            require(
                batch and row and json.loads(row[0])["actions"] == batch["actions"],
                "SOP 来源不匹配",
            )
            return [
                dict(id=v[0], created=v[1])
                for v in c.execute(
                    """SELECT id,json_extract(body,'$.created') FROM runs
                WHERE owner=? AND json_extract(body,'$.version')=?
                AND json_extract(body,'$.status')='completed'
                ORDER BY rowid DESC LIMIT 50""",
                    (body["owner"], body["version"]),
                )
            ]

    def scheduled():
        state = call("scheduler", "state")
        if not state["window"]:
            return
        accounts = call("adapter", "owners")
        if not accounts:
            return
        work = "scan-" + str(bounds(now(), state["policy"])[0])
        with Lease("sop", work) as lease:
            if not lease:
                return
            count = 0
            for owner in accounts:
                try:
                    user = center.auth.get_user(owner)
                    center.scan(user)
                    count += 1
                except Exception:
                    center.warnings[owner] = [
                        "自动同步未完成，请打开个人工作区后手动同步"
                    ]
            emit("sop.synced", work, count=count)

    periodic(app, scheduled, 60)
