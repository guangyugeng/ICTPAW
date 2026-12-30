"""Same-origin ingress in front of an unmodified loopback Hub."""

import asyncio
import contextlib
import re
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from evolution.documents.api import UPLOAD, UploadGate
from evolution.store import Conflict

from .adapter import public, verify
from .base import HUB, RUN, channel, endpoint, service_headers
from .catalog import HERE, route
from .supervisor import Supervisor
from .python_chat import route_chat

HOP = {
    "connection",
    "keep-alive",
    "upgrade",
    "te",
    "trailer",
    "transfer-encoding",
    "proxy-authenticate",
    "proxy-authorization",
    "x-ictpaw-link",
    "host",
    "forwarded",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-forwarded-for",
}
ASSETS = HERE / "web"
SECURITY = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def current(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(401)
    return SimpleNamespace(**verify(authorization[7:]))


class Gate:
    def __init__(self, manager):
        self.manager = manager

    def verify_token(self, token):
        return SimpleNamespace(**verify(token))

    def upload_for(self, bearer):
        def send(user, agent, name, raw):
            if not self.manager.healthy("documents"):
                raise HTTPException(503, "PDF 服务已停止，原件未转交")
            with httpx.Client(
                base_url=endpoint("documents"),
                transport=channel("documents"),
                headers=service_headers(),
                timeout=90,
                trust_env=False,
            ) as client:
                try:
                    r = client.post(
                        "/api/hub/documents/upload",
                        params={"agent": agent, "name": name},
                        content=raw,
                        headers={
                            "Authorization": bearer,
                            "Content-Type": "application/pdf",
                        },
                    )
                except httpx.HTTPError:
                    raise HTTPException(503, "文档服务不可用") from None
                if not r.is_success:
                    raise HTTPException(
                        r.status_code, r.json().get("detail", "上传失败")
                    )
                return r.json()

        return send


def target(scope):
    path = scope["path"]
    original = path
    for _ in range(4):
        path = unquote(path)
    if (
        any(s in (".", "..") for s in path.split("/"))
        or "\\" in path
        or "//" in path
        or any(ord(ch) < 32 for ch in path)
    ):
        raise HTTPException(400, "路径无效")
    if path.startswith("/internal/") or path.startswith("/api/platform/control/"):
        raise HTTPException(404)
    if UPLOAD.fullmatch(path) and original != path:
        raise HTTPException(400)
    return route(path)


def copy_headers(source):
    extras = set(s.strip().lower() for s in source.get("connection", "").split(","))
    return [
        (k, v) for k, v in source.raw if k.decode("latin1").lower() not in HOP | extras
    ]


async def foreground():
    while True:
        (RUN / "foreground").touch()
        await asyncio.sleep(5)


async def forward(request, manager):
    scope = request.scope
    module = target(scope)
    path = scope["path"]
    if path == "/hub/evolution/style.css":
        return FileResponse(HERE.parent / "evolution/web/style.css", headers=SECURITY)
    if module and not await run_in_threadpool(manager.healthy, module):
        raise HTTPException(503, "模块已停止或尚未就绪")
    response, after = await route_chat(request, manager) if not module else (None, None)
    if response is not None:
        return response
    origin = endpoint(module) if module else HUB
    client = httpx.AsyncClient(
        transport=channel(module, True) if module else None,
        trust_env=False,
        timeout=httpx.Timeout(300, connect=5),
        follow_redirects=False,
    )
    url = httpx.URL(origin).copy_with(
        raw_path=scope["raw_path"]
        + (b"?" + scope["query_string"] if scope["query_string"] else b"")
    )
    headers = copy_headers(request.headers)
    if module:
        headers.extend([(k.encode(), v.encode()) for k, v in service_headers().items()])
    elif request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        headers = [(k, v) for k, v in headers if k.lower() != b"accept-encoding"] + [
            (b"accept-encoding", b"identity")
        ]
    active = None
    if (
        not module
        and request.method == "POST"
        and re.search(r"/(chat|process|completions|responses|stream)(/|$)", path)
    ):
        active = asyncio.create_task(foreground())

    async def cleanup():
        if active:
            active.cancel()
        await client.aclose()

    try:
        body = request.stream() if request.method not in ("GET", "HEAD") else None
        upstream = await client.send(
            client.build_request(request.method, url, headers=headers, content=body),
            stream=True,
        )
    except BaseException as exc:
        await cleanup()
        if isinstance(exc, httpx.HTTPError):
            raise HTTPException(503, "上游服务暂时不可用") from None
        raise

    async def chunks():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await cleanup()

    out = copy_headers(upstream.headers)
    if (
        not module
        and not path.startswith("/api/")
        and request.method == "GET"
        and upstream.headers.get("content-type", "").startswith("text/html")
        and not upstream.headers.get("content-encoding")
        and upstream.status_code == 200
    ):
        html = b"".join([chunk async for chunk in chunks()])
        tag = b'<script defer src="/hub/platform/entry.js"></script>'
        html = html.replace(b"</body>", tag + b"</body>", 1)
        response = Response(html)
        out = [
            (k, v)
            for k, v in out
            if k.lower() not in (b"content-length", b"etag", b"last-modified")
        ]
        out.append((b"content-length", str(len(html)).encode()))
    else:
        response = StreamingResponse(chunks(), status_code=upstream.status_code)
    if after and upstream.status_code == 200:
        response.background = after
    response.raw_headers = out
    return response


async def bridge(ws):
    from websockets.asyncio.client import connect

    try:
        if target(ws.scope) or not ws.url.path.startswith("/api/"):
            await ws.close(code=1008)
            return
        source = ws.headers.get("origin")
        if source and urlsplit(source).netloc != ws.headers.get("host"):
            await ws.close(code=1008)
            return
        url = HUB.replace("http://", "ws://", 1) + ws.scope["raw_path"].decode("ascii")
        if ws.scope["query_string"]:
            url += "?" + ws.scope["query_string"].decode("ascii")
        headers = {
            k: v
            for k, v in ws.headers.items()
            if k.lower() not in HOP and not k.startswith("sec-websocket-")
        }
        async with connect(
            url,
            additional_headers=headers,
            subprotocols=ws.scope["subprotocols"] or None,
            proxy=None,
            max_size=16 * 1024**2,
        ) as remote:
            await ws.accept(subprotocol=remote.subprotocol)

            async def up():
                while True:
                    msg = await ws.receive()
                    if msg["type"] == "websocket.disconnect":
                        break
                    await remote.send(
                        msg.get("text") if msg.get("text") is not None else msg["bytes"]
                    )

            async def down():
                async for msg in remote:
                    if isinstance(msg, str):
                        await ws.send_text(msg)
                    else:
                        await ws.send_bytes(msg)

            tasks = [asyncio.create_task(f()) for f in (up, down)]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        with contextlib.suppress(RuntimeError):
            await ws.close()


def create_app():
    manager = Supervisor()

    @contextlib.asynccontextmanager
    async def lifespan(app):
        manager.start()
        try:
            yield
        finally:
            await run_in_threadpool(manager.close)

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.manager = manager
    gate = Gate(manager)
    app.state.hub_config = SimpleNamespace(
        control_plane=SimpleNamespace(
            proxy=SimpleNamespace(max_request_size_bytes=1024**3)
        )
    )
    app.add_middleware(UploadGate, library=gate, auth=gate)

    @app.exception_handler(Conflict)
    async def error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/api/platform/modules")
    def modules(user=Depends(current)):
        items = manager.describe()
        if not user.is_admin:
            items = [
                {
                    k: v
                    for k, v in r.items()
                    if k in ("title", "description", "state", "href", "name")
                }
                for r in items
                if r.get("member")
            ]
        return dict(
            admin=user.is_admin,
            items=items,
            versions=list(manager.releases) if user.is_admin else [],
        )

    @app.get("/api/platform/compatibility")
    def inspect_upstream(
        user=Depends(current), authorization: str = Header(default="")
    ):
        if not user.is_admin:
            raise HTTPException(403)
        records = public(
            authorization[7:], "/api/hub/runtimes", params={"page_size": 1}
        )
        shape = {"items", "pages", "total"} <= records.keys()
        valid = shape and all(
            {
                "tenant_id",
                "owner_user_id",
                "runtime_id",
                "created_at",
                "metadata",
                "runtime_type",
                "state",
                "provisioner",
            }
            <= r.keys()
            for r in records["items"]
        )
        return dict(
            identity=True, runtimes=valid, sample=bool(records.get("items")), protocol=1
        )

    @app.post("/api/platform/modules/{name}/{action}")
    def command(name: str, action: str, body: dict, user=Depends(current)):
        if not user.is_admin:
            raise HTTPException(403)
        return manager.command(user.user_id, name, action, body.get("version"))

    @app.get("/hub/platform")
    def portal():
        return FileResponse(ASSETS / "index.html", headers=SECURITY)

    @app.get("/hub/platform/{asset}")
    def file(asset: str):
        if asset not in ("style.css", "app.js", "entry.js"):
            raise HTTPException(404)
        return FileResponse(ASSETS / asset, headers=SECURITY)

    @app.websocket("/{path:path}")
    async def websocket(ws: WebSocket):
        await bridge(ws)

    @app.api_route(
        "/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    async def proxy(request: Request):
        return await forward(request, manager)

    return app
