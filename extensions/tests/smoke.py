"""Run against a fresh, unpatched Hub in a private temporary directory. No model required."""

import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from fastapi.testclient import TestClient


def wait_for(predicate):
    deadline = time.monotonic() + 100
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("Service did not start")
        time.sleep(0.5)


def run(root):
    for name in (
        "ICTPAW_EXTERNAL_MODULES",
        "ICTPAW_MINERU_PYTHON",
        "ICTPAW_MINERU_EXCHANGE",
        "ICTPAW_RUN",
        "ICTPAW_RELEASES",
        "ICTPAW_LINK",
    ):
        os.environ.pop(name, None)
    for name in list(os.environ):
        if name.startswith("EVO_MODEL"):
            os.environ.pop(name)
    os.environ.update(
        HOME=str(root),
        QWENPAW_TELEMETRY_DISABLED="true",
        QWENPAW_WORKING_DIR=str(root / "work"),
        QWENPAW_SECRET_DIR=str(root / "secret"),
        QWENPAW_HUB_DIR=str(root / "hub"),
        QWENPAW_DEPENDENCY_STATE_DIR=str(root / "deps"),
        HF_HUB_OFFLINE="1",
        UV_OFFLINE="1",
        PIP_NO_INDEX="1",
        QWENPAW_DISABLE_KEYRING="1",
    )
    from qwenpaw.hub.control_app import create_hub_app

    official = create_hub_app(root_dir=root / "hub")
    auth = official.state.auth_service
    admin = auth.initialize_admin("tester", secrets.token_urlsafe(20))
    user = auth.create_user(username="member", password=secrets.token_urlsafe(20))
    headers = {
        "Authorization": "Bearer " + auth.create_token(admin),
        "X-Agent-Id": "default",
    }
    member = {"Authorization": "Bearer " + auth.create_token(user)}
    other = auth.create_user(username="another", password=secrets.token_urlsafe(20))
    another = {"Authorization": "Bearer " + auth.create_token(other)}
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(
        uvicorn.Config(official, log_level="error", access_log=False)
    )
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, daemon=True
    )
    release = root / "releases.json"
    release.write_text(
        json.dumps(
            {
                tag: dict(root=str(path), python=sys.executable)
                for tag, path in (
                    ("trial", Path(__file__).resolve().parents[2]),
                    ("broken", root),
                )
            }
        )
    )
    os.environ.update(
        ICTPAW_RELEASES=str(release),
        ICTPAW_STATE=str(root / "platform"),
        ICTPAW_UPSTREAM="http://127.0.0.1:" + str(sock.getsockname()[1]),
    )
    thread.start()
    try:
        wait_for(lambda: server.started)
        from extensions.gateway import create_app

        app = create_app()
        with TestClient(app, headers=headers) as client:

            def modules():
                r = client.get("/api/platform/modules")
                r.raise_for_status()
                return {i["name"]: i for i in r.json()["items"]}

            def command(name, action, **kw):
                r = client.post("/api/platform/modules/" + name + "/" + action, json=kw)
                r.raise_for_status()
                assert r.json()["ok"]

            wait_for(
                lambda: sum(i["state"] == "running" for i in modules().values()) == 8
            )
            assert client.get("/internal/v1/health").status_code == 404
            assert client.get("/api/platform/compatibility").json()["runtimes"]
            assert (
                client.post(
                    "/api/platform/modules/events/stop", headers=member, json={}
                ).status_code
                == 403
            )
            assert (
                client.get("/api/platform/scheduler", headers=member).status_code == 403
            )
            assert (
                len(client.get("/api/platform/modules", headers=member).json()["items"])
                == 4
            )
            assert (
                client.get("/api/hub/evolution/me", headers=member).status_code == 403
            )
            assert (
                client.get("/api/hub/evolution/personal", headers=member).json()[
                    "username"
                ]
                == "member"
            )
            assert (
                client.get("/hub/evolution/personal", headers=member).status_code == 200
            )
            for endpoint in [
                "hub/evolution/me",
                "hub/sop",
                "platform/scheduler",
                "platform/tokens",
                "platform/knowledge",
                "hub/documents",
            ]:
                client.get("/api/" + endpoint).raise_for_status()
            imported = client.post(
                "/api/hub/sop/import",
                headers=member,
                json={
                    "name": "demo",
                    "batch": {
                        "actions": [
                            {
                                "tool_name": "sop_report",
                                "arguments": {"missing": ["A1"]},
                            }
                        ]
                    },
                },
            )
            imported.raise_for_status()
            assert "demo" in client.get("/api/hub/sop", headers=member).text
            assert "demo" in client.get("/api/hub/sop").text
            assert "demo" not in client.get("/api/hub/sop", headers=another).text
            paused = client.get("/api/platform/scheduler").json()
            assert not paused["policy"]["enabled"] and not paused["window"]
            assert not client.get("/api/hub/documents").json()["policy"]["enabled"]
            assert (
                client.post(
                    "/api/hub/evolution/documents/policy",
                    json=dict(enabled=True, start=1320, end=360, max_docs=7),
                ).status_code
                == 409
            )
            client.post(
                "/api/platform/scheduler", json={"max_docs": 7}
            ).raise_for_status()
            command("scheduler", "restart")
            settings = client.get("/api/platform/scheduler").json()["policy"]
            assert settings["max_docs"] == 7 and not settings["enabled"]
            command("tokens", "upgrade", version="trial")
            assert modules()["tokens"]["version"] == "trial"
            command("tokens", "rollback")
            assert modules()["tokens"]["version"] == "bundled"
            assert (
                client.post(
                    "/api/platform/modules/tokens/upgrade", json={"version": "broken"}
                ).status_code
                == 409
            )
            wait_for(lambda: modules()["tokens"]["state"] == "running")
            assert modules()["tokens"]["version"] == "bundled"
            command("documents", "stop")
            command("events", "stop")
            assert client.get("/api/hub/documents").status_code == 503
            assert (
                client.post(
                    "/api/console/upload",
                    files={"file": ("in.pdf", b"%PDF-1.4", "application/pdf")},
                ).status_code
                == 503
            )
            command("adapter", "stop")
            assert client.get("/api/hub/me").json()["user_id"] == admin.user_id
            assert modules()["events"]["state"] == "stopped"
            command("adapter", "start")
            command("documents", "start")
            client.get("/api/hub/documents").raise_for_status()
            print(
                "PASS: unmodified Hub, RBAC, owner isolation, private routes, persistent policy, independent stop/start, switch, rollback and failed upgrade recovery"
            )
    finally:
        server.should_exit = True
        thread.join(30)
        sock.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
