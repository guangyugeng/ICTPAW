"""Integration regression: real Hub auth, ASGI routes, native SOP, QwenPaw Batch."""

import asyncio
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = json.loads(
    (ROOT / "examples/release-check/scripts/release.batch.json").read_text()
)
PREFIX = "/api/hub/sop"


def test_offline():
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            QWENPAW_WORKING_DIR=d + "/work",
            QWENPAW_TELEMETRY_DISABLED="true",
            QWENPAW_RUNTIME_INTERNAL_TOKEN="test-boundary",
        )
        asyncio.run(exercise(Path(d)))


async def exercise(root):
    from agentscope.sop import SOPRunState
    from qwenpaw.agents.tools import discover_builtin_tool_funcs
    from qwenpaw.app._app import app as runtime
    from qwenpaw.hub.control_app import create_hub_app
    from qwenpaw.hub.models import RuntimeState
    from qwenpaw.sop_center import engine

    assert {"sop_reconcile", "sop_report", "sop_filter"} <= {
        fn.__name__ for fn in discover_builtin_tool_funcs()
    }

    # Personal runtime: real scan endpoint reading an enabled Skill manifest.
    workspace = root / "work/workspaces/default"
    skill = workspace / "skills/release-check"
    (skill / "scripts").mkdir(parents=True)
    (workspace / "skill.json").write_text(
        json.dumps({"skills": {"release-check": {"enabled": True}}})
    )
    (skill / "SKILL.md").write_text("# Test")
    (skill / "scripts/a.batch.json").write_text(json.dumps(SAMPLE))
    (skill / "scripts/b.batch.json").symlink_to(skill / "scripts/a.batch.json")
    transport = httpx.ASGITransport(app=runtime)
    async with httpx.AsyncClient(transport=transport, base_url="http://local") as c:
        assert (await c.get("/api/sop-sources")).status_code == 401
    app = create_hub_app(root_dir=root / "hub", proxy_transport=transport)
    auth = app.state.auth_service
    admin = auth.initialize_admin("reviewer", secrets.token_urlsafe(18))
    user = auth.create_user(username="maker", password=secrets.token_urlsafe(18))
    other = auth.create_user(username="other", password=secrets.token_urlsafe(18))
    headers = {
        u.user_id: {"Authorization": "Bearer " + auth.create_token(u)}
        for u in (admin, user, other)
    }
    record = SimpleNamespace(
        owner_user_id=user.user_id,
        metadata={"hub_default": True},
        host="127.0.0.1",
        state=RuntimeState.RUNNING,
        port=9901,
        tenant_id="personal-" + user.user_id,
        runtime_id="test",
    )

    def wire(application):
        center = application.state.sop
        center.service.list = lambda uid=None: [record]
        center.vault.get_runtime_secret = lambda **kw: "test-boundary"
        return center

    center = wire(app)

    async def req(u, path="", data=None, status=200):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local"
        ) as c:
            kw = {"headers": headers[u.user_id] if u else {}}
            if data is not None:
                r = await c.post(PREFIX + path, json=data, **kw)
            else:
                r = await c.get(PREFIX + path, **kw)
            assert r.status_code == status, (r.text[:400], path, status)
            return r.json()

    await req(None, status=401)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local"
    ) as c:
        assert "entry.js" in (await c.get("/")).text
        assert (await c.get("/hub/sop")).status_code == 200
    task = asyncio.create_task(center.watch())
    try:
        for _ in range(150):
            if center.db.overview(user)["versions"]:
                break
            await asyncio.sleep(0.02)
        assert center.db.overview(user)["versions"], center.warnings
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    sync = await req(user, "/sync", {})
    assert not sync["created"] and sync["errors"]
    assert not (await req(other))["versions"]
    v = (await req(user))["versions"][0]
    path = "/versions/" + v["id"]
    data = dict(
        rev=3,
        request="abcdefgh12345",
        args={"released": ["B", "A", "C"], "scheduled": ["A"]},
    )
    await req(user, path + "/runs", data, 409)
    await req(other, path, dict(action="submit", rev=1), 404)
    await req(user, path, dict(action="submit", rev=1, gates=[1]))
    await req(user, path, dict(action="approve", rev=2), 403)
    await req(admin, path, dict(action="approve", rev=2))
    await req(admin, path, dict(action="reject", rev=2), 409)
    await req(user, path + "/runs", dict(data, args={}), 422)
    r = await req(user, path + "/runs", data)
    assert (await req(user, path + "/runs", data))["id"] == r["id"]
    await req(user, path + "/runs", dict(data, args={"a": 1}), 409)
    p = "/runs/" + r["id"]
    await req(other, p, status=404)
    first = await req(user, p, dict(action="one", rev=1))
    assert first["status"] == "paused" and len(first["results"]) == 1
    await req(user, p, dict(action="one", rev=1), 409)
    waiting = await req(user, p, dict(action="continue", rev=first["rev"]))
    assert (
        waiting["status"] == "awaiting"
        and SOPRunState.model_validate(waiting["state"]).phase.value == "awaiting"
    )
    await req(user, p, dict(action="approve", rev=waiting["rev"]), 403)
    await req(user, p, dict(action="continue", rev=waiting["rev"]), 409)
    print("PASS discovery, authorization, approval, deduplication, checkpoint")
    # Recreate the Hub with a fresh Store and fresh auth service on the same disk.
    app = create_hub_app(root_dir=root / "hub", proxy_transport=transport)
    wire(app)
    accepted = await req(admin, p, dict(action="approve", rev=waiting["rev"]))
    seen = []
    real = engine.run_tool_batch

    async def counted(**kw):
        seen.append(kw["actions"][0]["tool_name"])
        return await real(**kw)

    with patch.object(engine, "run_tool_batch", counted):
        final = await req(user, p, dict(action="continue", rev=accepted["rev"]))
    assert seen == ["sop_report", "write_file"], seen
    assert (
        final["status"] == "completed"
        and final["results"][-1]["content"] == "未排产零件共 2 件\nB\nC"
    )
    await req(user, p, dict(action="continue", rev=final["rev"]), 409)
    print("PASS restart, native state, no repeated completed steps")

    async def another(key):
        r = await req(user, path + "/runs", dict(data, request=key))
        return "/runs/" + r["id"]

    p = await another("parallel-check-01")
    started, release = asyncio.Event(), asyncio.Event()

    async def stalled(**kwargs):
        started.set()
        await release.wait()
        return await real(**kwargs)

    with patch.object(engine, "run_tool_batch", stalled):
        job = asyncio.create_task(req(user, p, dict(action="one", rev=1)))
        await asyncio.wait_for(started.wait(), timeout=5)
        try:
            await req(user, p, dict(action="one", rev=1), 409)
        finally:
            release.set()
        assert len((await job)["results"]) == 1
    print("PASS concurrent resume blocked")
    p = await another("second-test-run")
    r = await req(user, p, dict(action="continue", rev=1))
    bad = await req(
        admin, p, dict(action="reject", rev=r["rev"], note="输入不符合条件")
    )
    assert bad["status"] == "rejected"
    await req(user, p, dict(action="continue", rev=bad["rev"]), 409)
    p = await another("third-run-1234")

    async def broken(**kw):
        raise RuntimeError("not for user")

    with patch.object(engine, "run_tool_batch", broken):
        failed = await req(user, p, dict(action="continue", rev=1))
    assert (
        failed["status"] == "error"
        and not failed["results"]
        and "not for user" not in failed["error"]
    )
    recovered = await req(user, p, dict(action="one", rev=2))
    assert len(recovered["results"]) == 1
    (skill / "SKILL.md").write_text("changed")
    await req(user, p, dict(action="continue", rev=recovered["rev"]), 409)
    assert (await req(user))["versions"][0]["number"] == 2
    await req(user, path + "/runs", dict(data, request="blocked-01234"), 409)
    print("PASS rejection, interrupted step recovery, source changes void approval")

    def action(name, args):
        return {"tool_name": name, "arguments": args}

    await req(
        user,
        "/import",
        dict(name="bad", batch=[action("execute_shell_command", {})]),
        422,
    )
    await req(
        user,
        "/import",
        dict(
            name="bad",
            batch=[action("read_file", {"file_path": "$" + "{steps.1.text}"})],
        ),
        422,
    )
    batch = [
        action("read_file", dict(file_path="in.txt")),
        action("write_file", dict(file_path="out.txt", content="$" + "{steps.0.text}")),
    ]

    async def submit(actor):
        key = (await req(actor, "/import", dict(name="copy", batch=batch)))["created"][
            0
        ]
        url = "/versions/" + key
        await req(actor, url, dict(action="submit", rev=1))
        return url

    selfpath = await submit(admin)
    await req(admin, selfpath, dict(action="approve", rev=2), 403)
    cp = await submit(user)
    await req(admin, cp, dict(action="reject", rev=2, note="请核对"))
    await req(user, cp, dict(action="submit", rev=3))
    await req(admin, cp, dict(action="approve", rev=4))
    r = await req(
        user,
        cp + "/runs",
        dict(rev=5, request="copy-attachment", files={"in.txt": "离线附件"}),
    )
    out = await req(user, "/runs/" + r["id"], dict(rev=1, action="continue"))
    assert out["results"][-1]["content"] == "离线附件"
    r = await req(user, cp + "/runs", dict(rev=5, request="cancel-attachment"))
    assert (await req(user, "/runs/" + r["id"], dict(rev=1, action="cancel")))[
        "status"
    ] == "cancelled"
    r = await req(user, cp + "/runs", dict(rev=5, request="block-attachment"))
    await req(admin, cp, dict(action="revoke", rev=5, note="撤销"))
    await req(user, "/runs/" + r["id"], dict(rev=1, action="continue"), 409)
    assert (await req(other))["events"] == []
    print(
        "PASS tool allowlist, self approval denial, attachment, cancellation, revocation, audit isolation"
    )


if __name__ == "__main__":
    denied = []

    def offline(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            denied.append(event)
            raise RuntimeError("Offline regression")

    sys.addaudithook(offline)
    test_offline()
    print("Offline PASS. Blocked network operations:", len(denied))
