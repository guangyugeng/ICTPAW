"""Single-service entry point shared by supervised and standalone installations."""

import hmac
import importlib
import os
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from evolution.store import Conflict, Missing

from .base import RUN, port, socket


def app_for(name):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    if port(name):
        secret = os.environ["ICTPAW_LINK"]

        @app.middleware("http")
        async def require_link(request, call_next):
            if not hmac.compare_digest(
                request.headers.get("x-ictpaw-link", "").encode(), secret.encode()
            ):
                return JSONResponse({"detail": "仅限受管服务"}, status_code=403)
            return await call_next(request)

    @app.get("/internal/v1/health")
    def health():
        return dict(
            service=name,
            protocol=1,
            pid=os.getpid(),
            version=os.getenv("ICTPAW_VERSION", "bundled"),
        )

    async def error(request, exc):
        code = (
            409
            if isinstance(exc, Conflict)
            else 404
            if isinstance(exc, Missing)
            else 422
        )
        return JSONResponse(
            {"detail": str(exc)[:180] if code == 409 else "参数或记录无效"},
            status_code=code,
        )

    for kind in [Conflict, Missing, ValueError, KeyError, TypeError]:
        app.add_exception_handler(kind, error)
    importlib.import_module("extensions." + name).register(app)
    return app


if __name__ == "__main__":
    import fcntl

    from .catalog import registry

    name = sys.argv[1]
    if name not in registry():
        raise SystemExit("Unregistered module")
    os.umask(0o077)
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (RUN / (name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        Path(socket(name)).unlink(missing_ok=True)
        target = (
            dict(host="127.0.0.1", port=port(name))
            if port(name)
            else dict(uds=socket(name))
        )
        uvicorn.run(
            app_for(name),
            **target,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
        )
