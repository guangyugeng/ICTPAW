"""Standalone AgentScope SOP runner and public skill discovery."""

import asyncio
import hashlib
import json

from starlette.concurrency import run_in_threadpool

from .adapter import Remote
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
    mount(app, None, None, None, None, None, member, center=center)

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
