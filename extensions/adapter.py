"""Only public Hub HTTP routes. Never read the Hub database, vault or package."""

import base64
import json
import threading
from types import SimpleNamespace

import httpx
from fastapi import Header, HTTPException
from starlette.concurrency import run_in_threadpool

from evolution.model import Model, identity
from evolution.native import Runtime, clean, segment, uid
from evolution.store import Conflict, check

from .base import HUB, Identity, actor, call, now, periodic


def public(token, path, method="GET", missing=False, **kw):
    try:
        with httpx.Client(
            base_url=HUB, trust_env=False, timeout=24, follow_redirects=False
        ) as client:
            with client.stream(
                method, path, headers={"Authorization": "Bearer " + token}, **kw
            ) as r:
                if r.status_code in (401, 403):
                    raise HTTPException(401, "Hub 授权失效")
                if missing and r.status_code == 404:
                    return None
                check(r.is_success, "Hub 接口不可用")
                raw = bytearray()
                for chunk in r.iter_bytes():
                    raw.extend(chunk)
                    check(len(raw) <= 8 * 1024**2, "Hub 响应过大")
                return json.loads(raw)
    except (ValueError, httpx.HTTPError, OSError):
        raise Conflict("Hub 连接或响应异常") from None


def verify(token):
    if not token or len(token) > 8192:
        raise HTTPException(401)
    info = public(token, "/api/hub/me")
    if (
        info.get("disabled") is not False
        or not info.get("user_id")
        or not info.get("username")
    ):
        raise HTTPException(401)
    return dict(
        user_id=info["user_id"],
        username=info["username"],
        is_admin=info["role"] == "admin",
        disabled=False,
    )


class Adapter:
    def __init__(self):
        self.sessions = {}
        self.lock = threading.RLock()

    def remember(self, token):
        user = verify(token)
        with self.lock:
            self.sessions[user["user_id"]] = (token, now() + 86400)
        return user

    def sweep(self):
        with self.lock:
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now()}

    def session(self, user):
        with self.lock:
            token, expiry = self.sessions.get(user, ("", 0))
        if expiry <= now():
            raise HTTPException(401, "请重新打开扩展入口")
        identity = verify(token)
        check(identity["user_id"] == user, "身份变化")
        return identity, token

    def records(self, user):
        identity, token = self.session(user)
        result = []
        for page in range(1, 101):
            body = public(
                token,
                "/api/hub/runtimes",
                params={"page": page, "page_size": 100, "owner": user},
            )
            result.extend(
                r
                for r in body["items"]
                if r["owner_user_id"] == user and r["runtime_type"] == "qwenpaw"
            )
            if page >= body["pages"]:
                break
        else:
            raise Conflict("运行环境清单不完整")
        if not result:
            return []
        row = next((r for r in result if r["metadata"].get("hub_default")), result[0])
        return [
            {
                k: row[k]
                for k in (
                    "runtime_id",
                    "tenant_id",
                    "owner_user_id",
                    "runtime_type",
                    "created_at",
                    "state",
                    "provisioner",
                )
            }
            | {"metadata": {"hub_default": True}}
        ]

    def forward(self, payload):
        scope = payload["scope"]
        user = scope["owner"]
        records = self.records(user)
        check(records and records[0]["runtime_id"] == scope["runtime"], "工作区已更换")
        row = records[0]
        check(row["state"] == "running", "请打开个人工作区")
        _, token = self.session(user)
        method = payload["method"]
        action = payload["action"]
        if "agent" in scope:
            agent = segment(scope["agent"])
            check(
                uid(scope["runtime"], row["tenant_id"], user, row["created_at"], agent)
                == scope["id"],
                "运行环境已变化",
            )
            check(
                action.split("/")[0] in ("workspace", "skills", "chats", "memory")
                and all(segment(s) for s in action.split("/")),
                "动作未开放",
            )
            path = f"/api/agents/{agent}/" + action
        else:
            check(method == "GET" and action == "agents", "动作未开放")
            path = "/api/agents"
        check(method in ("GET", "POST", "PUT"), "方法未开放")
        files = payload.get("files")
        if files:
            check(action == "workspace/file-upload", "附件路由异常")
            name, data, mime = files
            files = {
                "files": (segment(name), base64.b64decode(data, validate=True), mime)
            }
        return public(
            token,
            path,
            method,
            payload.get("missing", False),
            params=payload.get("params"),
            json=payload.get("body"),
            files=files,
        )


def register(app):
    a = Adapter()
    periodic(app, a.sweep, 60)

    @app.post("/internal/v1/verify")
    def login(authorization: str = Header(default="")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401)
        return a.remember(authorization[7:])

    @app.post("/api/platform/revoke")
    def revoke(authorization: str = Header(default="")):
        if not authorization.startswith("Bearer "):
            raise HTTPException(401)
        user = verify(authorization[7:])
        with a.lock:
            a.sessions.pop(user["user_id"], None)
        return {"ok": True}

    @app.post("/internal/v1/user")
    def get_user(b: dict):
        return a.session(b["user"])[0]

    @app.post("/internal/v1/records")
    def records(b: dict):
        return a.records(b["user"])

    @app.get("/internal/v1/owners")
    def owners():
        with a.lock:
            return list(a.sessions)

    @app.post("/internal/v1/runtime")
    def runtime(b: dict):
        return a.forward(b)


class Remote:
    # The shared helpers operate only on the call() contract, never the SDK.
    history = Runtime.history
    agents = Runtime.agents

    def __init__(self):
        self.auth = Identity()
        self.service = self
        self.owners = {}

    def list(self, owner=None):
        records = []
        for key in [owner] if owner else call("adapter", "owners"):
            try:
                for row in call("adapter", "records", {"user": key}, timeout=30):
                    row["state"] = SimpleNamespace(value=row["state"])
                    self.owners[row["runtime_id"]] = key
                    records.append(actor(row))
            except (HTTPException, Conflict):
                if owner:
                    raise Conflict("打开个人工作区后再试") from None
        return records

    def get(self, rid):
        records = self.list(self.owners.get(rid))
        r = next((r for r in records if r.runtime_id == rid), None)
        check(r, "未授权该工作区")
        return r

    def username(self, user):
        try:
            return clean(self.auth.get_user(user).username)
        except (Conflict, HTTPException):
            return "工作区未授权"

    sources = Runtime.sources

    def context(self, rid, agent):
        r = self.get(rid)
        return dict(
            runtime=rid,
            tenant=r.tenant_id,
            owner=r.owner_user_id,
            agent=segment(agent),
            id=uid(rid, r.tenant_id, r.owner_user_id, r.created_at, agent),
        )

    def call(
        self,
        scope,
        method,
        action,
        body=None,
        params=None,
        missing=False,
        *,
        files=None,
    ):
        if "owner" not in scope:
            scope = dict(scope, owner=self.get(scope["runtime"]).owner_user_id)
        if files:
            name, data, mime = files["files"]
            files = [name, base64.b64encode(data).decode(), mime]
        try:
            return call(
                "adapter",
                "runtime",
                dict(
                    scope=scope,
                    method=method,
                    action=action,
                    body=body,
                    params=params,
                    missing=missing,
                    files=files,
                ),
                timeout=75,
            )
        except HTTPException:
            raise Conflict("工作区授权已过期") from None

    def models(self, user):
        try:
            item = identity()
            return (
                [dict(id=item["name"], name=item["name"], revision=uid(item))]
                if self.auth.allowed(user)
                else []
            )
        except (ValueError, Conflict, HTTPException):
            return []

    async def infer(self, user, model, prompt, question, ref):
        check(model in await run_in_threadpool(self.models, user), "模型或权限已变更")
        usage = []
        text, tokens = await run_in_threadpool(
            Model(24000, usage.append), prompt, question
        )
        return dict(
            text=clean(text, 4000),
            tokens=tokens,
            input=usage[0]["input"],
            output=usage[0]["output"],
            request=ref,
        )
