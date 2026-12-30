"""The only Hub boundary. No imports of private model/tool implementations."""

import io
import json
import re
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool

from .batch import decode
from .bridge import labels
from .daily import install as install_daily
from .flow import TOOLS
from .model import identity
from .registry import available, defaults
from .service import Center
from .slots import require
from .spec import number, string
from .store import Conflict, Missing

WEB = Path(__file__).parent / "web"
API = "/api/hub/evolution"
UI = "/hub/evolution"
NO_CACHE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
SHELL = {
    **NO_CACHE,
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}


class AdminRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def route(request: Request):
            if request.method == "POST":
                size = request.headers.get("content-length", "")
                if not size.isdecimal() or len(size) > 7 or int(size) > 200000:
                    raise HTTPException(413, "请求过大或长度未知")
                if (
                    request.headers.get("content-type", "").split(";")[0].strip()
                    != "application/json"
                ):
                    raise HTTPException(415, "请使用 JSON")
            try:
                response = await original(request)
                response.headers.update(NO_CACHE)
                return response
            except Conflict as e:
                raise HTTPException(409, str(e)) from None
            except Missing as e:
                raise HTTPException(404, str(e)) from None
            except (ValueError, KeyError, TypeError, IndexError) as e:
                raise HTTPException(
                    422, str(e)[:180] if type(e) is ValueError else "输入字段错误"
                ) from None
            except OSError:
                raise HTTPException(
                    503, "组件或数据文件不可用，请检查本机安装"
                ) from None

        return route


def request_id(body):
    key = body["request_id"]
    require(
        isinstance(key, str) and re.fullmatch("[a-zA-Z0-9_-]{12,80}", key),
        "请求标识无效",
    )
    return "manual/" + key


def package(task):
    require(
        task["state"] == "approved" and task["action"] == "optimize",
        "仅已批准的资产可导出",
    )
    result = task["result"]
    contents = {
        "asset.json": json.dumps(
            dict(
                schema="hub.asset/1",
                name=task["name"],
                kind=task["kind"],
                asset=result["asset"],
                pins=task["pins"],
                model=task["model"],
                source=task["id"],
            ),
            ensure_ascii=False,
            indent=2,
        )
    }
    for event in task["events"]:
        data = event["data"]
        if event["type"] == "skill":
            for path in ("SKILL.md", "scripts/evolution.batch.json"):
                contents[task["name"] + "/" + path] = data["files"][path]
        if event["type"] == "etch" and data["status"] == "verified":
            contents["etchplan.draft.json"] = json.dumps(
                data["plan"], ensure_ascii=False, indent=2
            )
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as out:
        for path, body in contents.items():
            out.writestr(path, body)
    return Response(
        stream.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{task["name"]}-{task["id"][:8]}.zip"'
        },
    )


def mount(app):
    if hasattr(app.state, "evolution"):
        return app
    auth = app.state.auth_service

    def allowed(user):
        person = auth.get_user(user)
        return bool(person and person.is_admin and not person.disabled)

    center = Center(Path(app.state.runtime_service.root_dir) / "evolution", allowed)
    app.state.evolution = center
    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(instance):
        async with original_lifespan(instance) as state:
            center.start()
            app.state.daily.start()
            app.state.documents.start()
            try:
                yield state
            finally:
                await run_in_threadpool(app.state.documents.close)
                await app.state.daily.pilot.close()
                await run_in_threadpool(app.state.daily.close)
                await run_in_threadpool(center.close)

    app.router.lifespan_context = lifespan

    def admin(authorization: str = Header(default="")):
        token = authorization[7:] if authorization.startswith("Bearer ") else ""
        user = auth.verify_token(token) if token else None
        if not user or user.disabled:
            raise HTTPException(401, "请先登录 QwenPaw Hub")
        if not user.is_admin:
            raise HTTPException(403, "仅 Hub 管理员可访问")
        return user

    api = APIRouter(prefix=API, route_class=AdminRoute, dependencies=[Depends(admin)])

    install_daily(app, api, admin, center)
    from .documents.api import install as install_documents

    documents = install_documents(app, api, admin, center)
    pages = routes_for_center(app, api, admin, center)

    # Register before Hub's personal-runtime proxy. Wrap only its HTML fallback.
    routes = app.router.routes
    fallback = next(
        (r for r in routes if getattr(r, "name", None) == "hub_console"), None
    )
    if not fallback or fallback.path != "/{path:path}":
        raise RuntimeError(
            "Unsupported QwenPaw Hub console. Keep the previous Hub release."
        )
    routes.remove(fallback)
    front = len(routes)
    app.include_router(documents)
    app.include_router(api)
    app.include_router(pages, include_in_schema=False)
    routes[:] = routes[front:] + routes[:front]

    @app.get("/{path:path}", include_in_schema=False)
    async def evolution_console(path: str):
        result = await fallback.endpoint(path)
        if isinstance(result, FileResponse) and Path(result.path).name == "index.html":
            html = await run_in_threadpool(
                Path(result.path).read_text, encoding="utf-8"
            )
        elif result.media_type == "text/html" and hasattr(result, "body"):
            html = result.body.decode()
        else:
            return result
        snippet = '<script defer src="/hub/evolution/entry.js"></script>'
        headers = {
            k: v
            for k, v in result.headers.items()
            if k.lower()
            not in (
                "content-length",
                "etag",
                "last-modified",
                "accept-ranges",
                "content-type",
            )
        }
        return HTMLResponse(
            html.replace("</body>", snippet + "</body>"),
            headers=headers,
            status_code=result.status_code,
        )

    return app


def create_app(**kwargs):
    from qwenpaw.hub.control_app import create_hub_app

    return mount(create_hub_app(**kwargs))


def routes_for_center(app, api, admin, center):
    @api.get("/me")
    def me(user=Depends(admin)):
        with center.db.tx(False) as c:
            pending = c.execute(
                "SELECT count(*) FROM turns WHERE state='pending'"
            ).fetchone()[0]
        return dict(id=user.user_id, username=user.username, trace_pending=pending)

    @api.get("/overview")
    def overview(offset: int = 0, state: str = ""):
        return center.db.overview(number(offset, 0, 10000000), state)

    @api.get("/costs")
    def costs():
        return center.db.costs()

    @api.get("/components")
    def components():
        try:
            model = identity()
        except ValueError:
            model = None
        active = center.current()
        return dict(
            slots=available(),
            active=labels(active) if active else defaults(),
            tools=TOOLS,
            model=model,
            worker=bool(center.thread and center.thread.is_alive()),
        )

    @api.post("/batch")
    def parse_batch(body: dict):
        return decode(body)

    @api.post("/jobs", status_code=202)
    def create(body: dict, user=Depends(admin)):
        return dict(
            id=center.submit(
                user.user_id, user.username, request_id(body), body["task"]
            )
        )

    @api.post("/qualify", status_code=202)
    def qualify(body: dict, user=Depends(admin)):
        return dict(
            id=center.submit(
                user.user_id, user.username, request_id(body), body["slots"], "qualify"
            )
        )

    @api.get("/jobs/{key}")
    def detail(key: str):
        return center.db.detail(key)

    @api.post("/jobs/{key}/cancel")
    def cancel(key: str, user=Depends(admin)):
        if center.db.detail(key)["action"] == "trace":
            return center.pilot.cancel(user.user_id, key)
        center.db.cancel(key, user.user_id)
        return dict(ok=True)

    @api.post("/jobs/{key}/retry", status_code=202)
    def retry(key: str, body: dict, user=Depends(admin)):
        return dict(id=center.retry(user.user_id, user.username, request_id(body), key))

    @api.post("/jobs/{key}/review")
    def review(key: str, body: dict, user=Depends(admin)):
        require(type(body["accept"]) is bool, "选择批准或驳回")
        if center.db.detail(key)["action"] == "trace":
            from .trace_jobs import review as trace_review
            return trace_review(app.state.daily, key, user.user_id, body["accept"], string(body["note"], 400))
        center.review(key, user.user_id, body["accept"], string(body["note"], 500))
        return dict(ok=True)

    @api.get("/jobs/{key}/export")
    def export(key: str):
        return package(center.db.detail(key))

    @api.post("/jobs/{key}/schedule")
    def schedule(key: str, body: dict, user=Depends(admin)):
        center.schedule(
            user.user_id,
            user.username,
            key,
            body["hour"],
            body["minute"],
            body["enabled"],
        )
        return dict(ok=True)

    @api.post("/assets/{name}/execute", status_code=202)
    def run_asset(name: str, body: dict, user=Depends(admin)):
        return dict(
            id=center.run_asset(
                user.user_id, user.username, request_id(body), name, body["input"]
            )
        )

    @api.post("/assets/{name}/rollback")
    def rollback(name: str, body: dict, user=Depends(admin)):
        center.db.rollback(
            user.user_id,
            name,
            number(body["generation"], 1, 100000000),
            string(body["note"], 500),
        )
        return dict(ok=True)

    @api.api_route(
        "/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    def no_proxy(rest: str):
        raise HTTPException(404, "未知自进化中心接口")

    pages = APIRouter()

    @pages.get(UI)
    def shell():
        return FileResponse(WEB / "index.html", headers=SHELL)

    @pages.get(UI + "/{file}")
    def resource(file: str):
        if file not in {
            "app.js",
            "entry.js",
            "style.css",
            "office.js",
            "office-data.js",
            "office.css",
            "daily.js",
            "daily.css",
            "documents.html", "documents.js", "documents.css",
        }:
            raise HTTPException(404)
        if file == "documents.html":
            headers = dict(SHELL)
            headers["Content-Security-Policy"] += "; img-src 'self' blob:"
            return FileResponse(WEB / file, headers=headers)
        return FileResponse(WEB / file, headers=NO_CACHE)

    return pages
