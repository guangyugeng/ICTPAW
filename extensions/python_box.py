"""OpenSandbox-only runner. No local subprocess, mounts, shell interpolation or host fallback."""

import asyncio
import base64
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from httpx import AsyncHTTPTransport

from evolution.store import Conflict, check

MAX_FILES = 4 * 1024 * 1024
FILE = re.compile(
    r"[\w-][\w.-]{0,99}\.(?:csv|txt|json|md|xlsx|docx|pptx|pdf|png|jpg)", re.I
)


def attachments(files):
    check(isinstance(files, dict) and len(files) <= 8, "每次最多 8 个文件")
    total = 0
    for name, body in files.items():
        check(
            FILE.fullmatch(name)
            and isinstance(body, str)
            and len(body) <= MAX_FILES * 2,
            "附件名称、格式或大小无效",
        )
        total += len(base64.b64decode(body, validate=True))
    check(total <= MAX_FILES, "附件合计超过 4 MiB")
    return files


class ProxyTransport(httpx.AsyncBaseTransport):
    """Keep credentials on the configured server. The SDK's NetworkPolicy
    omits enforcementMode, so verify the sidecar envelope before file upload.
    """

    def __init__(self, server):
        self.origin = httpx.URL(server.geturl())
        self.backend = AsyncHTTPTransport(trust_env=True)
        self.enforced = False

    async def handle_async_request(self, request):
        url = request.url
        check(
            (url.scheme, url.host, url.port)
            == (self.origin.scheme, self.origin.host, self.origin.port),
            "OpenSandbox 代理地址不符",
        )
        response = await self.backend.handle_async_request(request)
        if (
            request.method == "GET"
            and url.path.endswith("/policy")
            and response.status_code == 200
        ):
            await response.aread()
            data = response.json()
            self.enforced = (
                data.get("enforcementMode") == "dns+nft"
                and data.get("policy", {}).get("defaultAction") == "deny"
            )
        return response

    async def aclose(self):
        await self.backend.aclose()


class OpenBox:
    def __init__(self):
        self.url = urlsplit(os.getenv("ICTPAW_OSB_URL", ""))
        self.image = os.getenv("ICTPAW_OSB_IMAGE", "")
        self.key_file = os.getenv("ICTPAW_OSB_KEY_FILE", "")
        self.runtime = os.getenv("ICTPAW_OSB_RUNTIME", "kubernetes")
        self.slots = asyncio.Semaphore(3)

    def key(self):
        url = self.url
        check(self.runtime in ("kubernetes", "docker"), "OpenSandbox 运行环境无效")
        check(
            url.hostname
            and not (url.username or url.password or url.query or url.fragment)
            and url.path in ("", "/")
            and (
                url.scheme == "https"
                or (
                    url.scheme == "http"
                    and url.hostname in ("127.0.0.1", "::1", "localhost")
                )
            ),
            "请配置 OpenSandbox 内网 HTTPS 或本机服务",
        )
        check(
            re.fullmatch(r"[a-zA-Z0-9./_:-]+@sha256:[a-f0-9]{64}", self.image),
            "请固定离线镜像摘要",
        )
        try:
            value = Path(self.key_file).read_text().strip()
        except OSError:
            raise Conflict("OpenSandbox 凭据文件不可用") from None
        check(value and "\n" not in value and "\r" not in value, "OpenSandbox 凭据无效")
        return value

    def ready(self):
        try:
            self.key()
            from opensandbox import Sandbox

            return bool(Sandbox)
        except (Conflict, ImportError, ValueError):
            return False

    async def run(self, source, params, files):
        check(not self.slots.locked(), "沙箱并发已满，稍后重试")
        async with self.slots:
            try:
                return await asyncio.wait_for(
                    self.execute(source, params, files), timeout=100
                )
            except Conflict:
                raise
            except (TimeoutError, asyncio.TimeoutError):
                raise Conflict("OpenSandbox 执行超时") from None
            except Exception:
                # SDK errors can carry credentials, filesystem paths or source.
                raise Conflict(
                    "OpenSandbox 调用失败，请核对服务、镜像与执行回执"
                ) from None

    async def execute(self, source, params, files):
        async with ProxyTransport(self.url) as transport:
            return await self.in_box(source, params, files, transport)

    async def in_box(self, source, params, files, transport):
        from opensandbox import Sandbox
        from opensandbox.config import ConnectionConfig
        from opensandbox.models.sandboxes import NetworkPolicy
        from opensandbox.models.execd import RunCommandOpts

        config = ConnectionConfig(
            domain=self.url.netloc,
            protocol=self.url.scheme,
            api_key=self.key(),
            transport=transport,
            use_server_proxy=True,
            disable_metrics=True,
            enable_tracing=True,
            follow_redirects=False,
            request_timeout=timedelta(seconds=55),
        )
        box = await Sandbox.create(
            self.image,
            connection_config=config,
            timeout=timedelta(seconds=140),
            ready_timeout=timedelta(seconds=32),
            # Docker rejects secureAccess in OpenSandbox Server 1.3.2.
            secure_access=self.runtime == "kubernetes",
            resource={"cpu": "1", "memory": "2Gi"},
            metadata={"module": "ictpaw-sop"},
            network_policy=NetworkPolicy(default_action="deny", egress=[]),
        )
        try:
            policy = await box.get_egress_policy()
            check(
                transport.enforced
                and policy.default_action == "deny"
                and not any(r.action != "deny" for r in policy.egress or []),
                "沙箱未确认禁止出网",
            )
            doc = json.dumps(
                dict(source=source, params=params, files=attachments(files)),
                ensure_ascii=False,
                allow_nan=False,
            )
            await box.files.write_file("/tmp/sop-job.json", doc, mode=600)
            result = await box.commands.run(
                "env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/tmp LANG=C.UTF-8 /opt/sop/venv/bin/python -I -B /opt/sop/worker.py",
                opts=RunCommandOpts(timeout=timedelta(seconds=45)),
            )
            check(
                result.error is None and result.exit_code == 0,
                "Python 执行器未正常结束",
            )
            raw = await box.files.read_file(
                "/tmp/sop-answer.json", range_header="bytes=0-6291456"
            )
            check(len(raw.encode()) <= 6291456, "沙箱输出超过限额")
            output = json.loads(raw)
            check(
                output.get("ok") is True,
                {
                    "timeout": "Python 代码运行超时",
                    "oversize": "输出超过限制",
                    "python": "Python 报错，请检查依赖、变量和附件",
                }.get(output.get("error"), "沙箱未生成有效结果"),
            )
            stdout = output["stdout"]
            check(
                isinstance(stdout, str) and len(stdout.encode()) <= 65536,
                "输出文本过长",
            )
            artifacts = attachments(output["files"])
            check(stdout.strip() or artifacts, "脚本未产生可复核的输出")
            return dict(stdout=stdout, files=artifacts)
        finally:
            try:
                await asyncio.wait_for(box.kill(), timeout=8)
            finally:
                await asyncio.wait_for(box.close(), timeout=5)
