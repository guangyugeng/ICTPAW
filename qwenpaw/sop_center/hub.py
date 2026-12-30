"""Hub routes. The installed Hub supplies identity, runtime ownership and vault."""

import asyncio
import logging
import os
from pathlib import Path
from typing import Literal

import httpx
from agentscope.sop import VerificationResult
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from .engine import milestone
from .sources import MAX_SCAN
from .store import Store, load, require, visible

logger = logging.getLogger(__name__)
ROOT = Path(__file__).parent


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Change(Input):
    rev: int = Field(ge=1)
    action: Literal["submit", "approve", "reject", "revoke"]
    gates: list[int] = Field(default_factory=list, max_length=50)
    note: str = Field("", max_length=500)


class Start(Input):
    rev: int = Field(ge=1)
    request: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,80}$")
    args: dict = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)


class Advance(Input):
    rev: int = Field(ge=1)
    action: Literal["continue", "one", "approve", "reject", "cancel"]
    note: str = Field("", max_length=500)


class Upload(Input):
    name: str = Field(pattern=r"^[\w-][\w.-]{0,89}$")
    batch: dict | list


class Center:
    def __init__(self, root, auth, service, vault, url, transport):
        self.db = Store(root / "sop")
        self.auth, self.service, self.vault = auth, service, vault
        self.url, self.transport = url, transport
        self.scanning = {}
        self.busy = set()
        self.warnings = {}

    async def sync(self, user, records=None):
        async with self.scanning.setdefault(user.user_id, asyncio.Lock()):
            if records is None:
                records = await run_in_threadpool(self.service.list, user.user_id)
            own = [r for r in records if r.owner_user_id == user.user_id]
            record = next(
                (r for r in own if r.metadata.get("hub_default") is True),
                own[0] if own else None,
            )
            require(
                record and record.state.value == "running", "请先启动个人运行环境", 503
            )
            token = await run_in_threadpool(
                self.vault.get_runtime_secret,
                tenant_id=record.tenant_id,
                runtime_id=record.runtime_id,
                name="QWENPAW_RUNTIME_INTERNAL_TOKEN",
            )
            require(token, "个人运行环境凭据不可用", 503)
            try:
                async with httpx.AsyncClient(
                    transport=self.transport, trust_env=False, timeout=8
                ) as client:
                    async with client.stream(
                        "GET",
                        self.url(record, scheme="http", path="/api/sop-sources"),
                        headers={"X-QwenPaw-Runtime-Token": token},
                    ) as resp:
                        resp.raise_for_status()
                        raw = bytearray()
                        async for data in resp.aiter_bytes():
                            raw.extend(data)
                            require(len(raw) <= MAX_SCAN * 2, "工作区返回内容过大", 413)
                import json

                doc = json.loads(raw)
                require(
                    isinstance(doc, dict)
                    and isinstance(doc.get("items"), list)
                    and len(doc["items"]) <= 100,
                    "工作区清单异常",
                    502,
                )
            except (httpx.HTTPError, ValueError, RecursionError) as exc:
                raise HTTPException(
                    502, "无法读取技能，请检查个人运行环境是否已安装 SOP 模块"
                ) from exc
            result = await run_in_threadpool(self.db.sync, user, doc["items"])
            result["errors"] += [
                s[:200] for s in doc.get("errors", [])[:50] if isinstance(s, str)
            ]
            self.warnings[user.user_id] = result["errors"]
            return result

    async def watch(self):
        try:
            delay = max(15, int(os.getenv("QWENPAW_SOP_SCAN_SECONDS", "60")))
        except ValueError:
            logger.warning("Invalid SOP scan interval; using 60 seconds")
            delay = 60
        while True:
            try:
                records = await run_in_threadpool(self.service.list)
                for owner in {
                    r.owner_user_id for r in records if r.state.value == "running"
                }:
                    try:
                        user = await run_in_threadpool(self.auth.get_user, owner)
                        if user and not user.disabled:
                            await self.sync(user, records)
                    except HTTPException as exc:
                        self.warnings[owner] = [str(exc.detail)]
            except Exception:
                logger.exception("SOP discovery failed")
            await asyncio.sleep(delay)

    async def ensure_current(self, user, ref):
        with self.db.tx(False) as db:
            v = visible(load(db, "versions", ref), user, True)
        if v["source"].startswith("runtime/"):
            await self.sync(user)

    async def advance(self, user, ref, body):
        review = body.action in ("approve", "reject")
        r, v = self.db.fetch(user, ref, body.rev, review)
        require(ref not in self.busy, "运行正在推进中")
        self.busy.add(ref)
        try:
            if body.action == "cancel":
                require(r["status"] in ("paused", "awaiting", "error"))
                r.update(status="cancelled", next="")
                self.db.save(user, r, "取消运行")
                return r
            if review:
                require(r["status"] == "awaiting")
                require(
                    body.action == "approve" or body.note.strip(), "驳回需说明原因", 422
                )
                if body.action == "approve" and v["source"].startswith("runtime/"):
                    owner = await run_in_threadpool(self.auth.get_user, r["owner"])
                    require(owner and not owner.disabled, "创建人不可用")
                    await self.ensure_current(owner, v["id"])
                    r, v = self.db.fetch(user, ref, body.rev, review)
                verdict = VerificationResult(
                    passed=body.action == "approve",
                    message=body.note,
                    verifier=user.user_id,
                )
                await milestone(r, v, verdict)
                self.db.save(
                    user, r, "验收通过" if verdict.passed else "验收驳回", body.note
                )
                return r
            require(r["status"] in ("paused", "error"), "此状态不可恢复")
            await self.ensure_current(user, v["id"])
            while True:
                r, v = self.db.fetch(user, ref, r["rev"])
                try:
                    await milestone(r, v)
                except Exception as exc:
                    # Discard any partial in-memory result. Only pure functions may retry.
                    r, _ = self.db.fetch(user, ref, r["rev"])
                    r.update(
                        status="error",
                        error=str(exc)[:180]
                        if type(exc) is ValueError
                        else "动作未完成，请检查输入或服务日志",
                    )
                    logger.warning("SOP %s stopped (%s)", ref, type(exc).__name__)
                    self.db.save(user, r, "动作失败", r["next"])
                    break
                self.db.save(
                    user,
                    r,
                    {"awaiting": "等待验收", "completed": "完成运行"}.get(
                        r["status"], "保存检查点"
                    ),
                    f"{len(r['results'])}/{r['total']}",
                )
                if body.action == "one" or r["status"] != "paused":
                    break
                await asyncio.sleep(0)
            return r
        finally:
            self.busy.discard(ref)


def mount(app, service, auth, vault, url, transport, require_user, *, center=None):
    center = center or Center(service.root_dir, auth, service, vault, url, transport)
    app.state.sop = center
    api = APIRouter(prefix="/api/hub/sop", tags=["Hub SOP"])

    @app.get("/hub/sop", include_in_schema=False)
    def page():
        return FileResponse(
            ROOT / "index.html",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            },
        )

    @app.get("/hub/sop/{asset}", include_in_schema=False)
    def assets(asset: str):
        require(asset in ("sop.css", "sop.js", "entry.js"), "无此资源", 404)
        return FileResponse(ROOT / asset, headers={"Cache-Control": "no-cache"})

    @api.get("")
    def overview(user=Depends(require_user)):
        return center.db.overview(user) | {
            "warnings": center.warnings.get(user.user_id, [])
        }

    @api.post("/sync")
    async def sync(user=Depends(require_user)):
        return await center.sync(user)

    @api.post("/import")
    def upload(body: Upload, user=Depends(require_user)):
        result = center.db.sync(
            user,
            [
                dict(
                    agent="local",
                    skill=body.name,
                    file=body.name + ".batch.json",
                    batch=body.batch,
                )
            ],
            manual=True,
        )
        require(not result["errors"], "；".join(result["errors"]), 422)
        return result

    @api.post("/versions/{ref}")
    def decide(ref: str, body: Change, user=Depends(require_user)):
        return center.db.decide(user, ref, body)

    @api.post("/versions/{ref}/runs")
    async def start(ref: str, body: Start, user=Depends(require_user)):
        await center.ensure_current(user, ref)
        return center.db.create(user, ref, body)

    @api.get("/runs/{ref}")
    def detail(ref: str, user=Depends(require_user)):
        return center.db.detail(user, ref)

    @api.post("/runs/{ref}")
    async def act(ref: str, body: Advance, user=Depends(require_user)):
        return await center.advance(user, ref, body)

    app.include_router(api)
    return center
