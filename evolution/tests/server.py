"""Loopback-only temporary Hub for the browser test. Readiness goes to a private pipe."""

import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            QWENPAW_TELEMETRY_DISABLED="true",
            QWENPAW_WORKING_DIR=d + "/work",
            QWENPAW_SECRET_DIR=d + "/secret",
            QWENPAW_HUB_DIR=d + "/hub",
        )
        import uvicorn

        from evolution.hub import create_app

        app = create_app(root_dir=Path(d) / "hub")
        auth = app.state.auth_service
        accounts = [auth.initialize_admin("author", secrets.token_urlsafe(24))]
        for name, role in (("reviewer", "admin"), ("member", "user")):
            accounts.append(
                auth.create_user(
                    username=name, password=secrets.token_urlsafe(24), role=role
                )
            )
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", access_log=False)
        )
        t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        t.start()
        for _ in range(600):
            if server.started:
                break
            if not t.is_alive():
                raise RuntimeError("Test server stopped")
            time.sleep(0.1)
        assert server.started
        try:
            tokens = {u.username: auth.create_token(u) for u in accounts}
            print(
                "TEST_PIPE "
                + json.dumps(
                    dict(
                        tokens=tokens,
                        url="http://127.0.0.1:" + str(sock.getsockname()[1]),
                    )
                ),
                flush=True,
            )
            sys.stdin.readline()
        finally:
            server.should_exit = True
            t.join(25)
            assert not t.is_alive()


if __name__ == "__main__":
    if sys.stdout.isatty():
        raise SystemExit("Use python -m evolution.tests.browser")
    main()
