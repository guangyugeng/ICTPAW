"""Local v1 contracts. Private Unix sockets by default, authenticated loopback when requested."""

import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, Header, HTTPException

from evolution.store import Conflict

ROOT = Path(os.environ.get("ICTPAW_STATE", "/var/lib/ictpaw-platform")).resolve()
RUN = Path(os.environ.get("ICTPAW_RUN", ROOT / "run")).resolve()
HUB = os.environ.get("ICTPAW_UPSTREAM", "http://127.0.0.1:18088").rstrip("/")
url = urlsplit(HUB)
if (
    url.hostname not in ("127.0.0.1", "::1")
    or url.scheme != "http"
    or url.username
    or url.path
    or url.query
    or url.fragment
    or not url.port
):
    raise ValueError("Set ICTPAW_UPSTREAM to a dedicated loopback HTTP port")


def socket(name):
    return str(RUN / (name + ".sock"))


def port(name):
    # Explicit fixed service IDs survive changes to manifest ordering.
    from .catalog import registry

    base = int(os.getenv("ICTPAW_LOOPBACK_PORT") or 0)
    return base + registry()[name]["slot"] if base else None


def endpoint(name):
    return f"http://127.0.0.1:{port(name)}" if port(name) else "http://local"


def channel(name, asynchronous=False):
    transport = httpx.AsyncHTTPTransport if asynchronous else httpx.HTTPTransport
    return transport(uds=None if port(name) else socket(name), trust_env=False)


def service_headers():
    return (
        {"x-ictpaw-link": os.environ["ICTPAW_LINK"]}
        if os.getenv("ICTPAW_LOOPBACK_PORT")
        else {}
    )


def call(name, path, body=None, *, timeout=10, **kw):
    try:
        with httpx.Client(
            transport=channel(name),
            base_url=endpoint(name),
            headers=service_headers(),
            timeout=timeout,
            trust_env=False,
        ) as client:
            r = client.request(
                "POST" if body is not None or "content" in kw else "GET",
                "/internal/v1/" + path,
                json=body,
                **kw,
            )
            if r.status_code == 401:
                raise HTTPException(401, "请重新登录 Hub 并打开扩展入口")
            if not r.is_success:
                raise Conflict("模块暂不可用或请求未通过校验 · " + name)
            return r.json()
    except (httpx.HTTPError, ValueError, OSError):
        raise Conflict("模块暂不可用 · " + name) from None


def actor(data):
    return SimpleNamespace(**data) if data else None


class Identity:
    def verify_token(self, token):
        return actor(
            call("adapter", "verify", {}, headers={"authorization": "Bearer " + token})
        )

    def get_user(self, user):
        return actor(call("adapter", "user", {"user": user}))

    def allowed(self, user):
        u = self.get_user(user)
        return bool(u and u.is_admin and not u.disabled)


def member(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "请先登录 Hub")
    user = Identity().verify_token(authorization[7:])
    if not user or user.disabled:
        raise HTTPException(401, "请先登录 Hub")
    return user


def admin(user=Depends(member)):
    if not user.is_admin:
        raise HTTPException(403, "仅管理员可操作")
    return user


class DB:
    def __init__(self, name, schema):
        self.path = ROOT / name / (name + ".db")
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.tx(False) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(schema)

    @contextmanager
    def tx(self, write=True):
        c = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            c.row_factory = sqlite3.Row
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        finally:
            c.close()


def periodic(app, task, seconds):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                task()
            except Exception as exc:
                logging.warning("Deferred %s (%s)", task.__name__, type(exc).__name__)
            stop.wait(seconds)

    thread = threading.Thread(target=loop, daemon=True)
    app.router.add_event_handler("startup", thread.start)

    def close():
        stop.set()
        thread.join(12)

    app.router.add_event_handler("shutdown", close)


def emit(kind, key, **metrics):
    return call(
        "events", "append", dict(kind=kind, key=key, metrics=metrics), timeout=2
    )


def now():
    return int(time.time())
