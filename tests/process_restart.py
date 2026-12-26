"""Kill a disposable child during action 2, then resume from disk in a fresh interpreter."""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "examples/release-check/scripts/release.batch.json"
)


async def run(mode, root):
    os.environ.update(
        QWENPAW_WORKING_DIR=str(root / "work"), QWENPAW_TELEMETRY_DISABLED="true"
    )
    from qwenpaw.hub.control_app import create_hub_app
    from qwenpaw.sop_center import engine
    from qwenpaw.sop_center.hub import Advance, Change, Start

    app = create_hub_app(root_dir=root / "db")
    c = app.state.sop
    db = c.db
    if mode == "interrupt":
        admin = c.auth.initialize_admin("admin-test", secrets.token_urlsafe(18))
        u = c.auth.create_user(username="author", password=secrets.token_urlsafe(18))
        v = db.sync(
            u,
            [
                dict(
                    agent="local",
                    skill="demo",
                    file="demo.batch.json",
                    batch=json.loads(SAMPLE.read_text()),
                )
            ],
            True,
        )["created"][0]
        db.decide(u, v, Change(rev=1, action="submit"))
        db.decide(admin, v, Change(rev=2, action="approve"))
        row = db.create(
            u,
            v,
            Start(
                rev=3,
                request="restart-check-01",
                args=dict(released=["A", "B"], scheduled=["B"]),
            ),
        )
        (root / "ids.json").write_text(json.dumps([u.user_id, row["id"]]))
    else:
        uid, ref = json.loads((root / "ids.json").read_text())
        u = c.auth.get_user(uid)
        row = db.detail(u, ref)
        assert len(row["results"]) == 1 and row["results"][0]["missing"] == ["A"]
    original = engine.run_tool_batch

    async def trace(**kw):
        name = kw["actions"][0]["tool_name"]
        if name == "sop_report" and mode == "interrupt":
            os._exit(67)
        with (root / "calls.txt").open("a") as f:
            f.write(name + "\n")
        return await original(**kw)

    engine.run_tool_batch = trace
    r = await c.advance(u, row["id"], Advance(rev=row["rev"], action="continue"))
    assert r["status"] == "completed"
    assert r["results"][-1]["content"] == "未排产零件共 1 件\nA"
    assert (root / "calls.txt").read_text().splitlines() == [
        "sop_reconcile",
        "sop_report",
        "write_file",
    ]
    print("PASS process exit during step 2, recovered, no replay of step 1")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        asyncio.run(run(sys.argv[1], Path(sys.argv[2])))
    else:
        with tempfile.TemporaryDirectory() as path:
            for mode, code in (("interrupt", 67), ("resume", 0)):
                result = subprocess.run(
                    [sys.executable, __file__, mode, path], timeout=120
                )
                assert result.returncode == code, (result.returncode, code)
