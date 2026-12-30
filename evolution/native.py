"""QwenPaw 2.3 adapter. Only server-registered loopback runtimes, no workspace mounts."""

import hashlib
import ipaddress
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx

from .slots import encode, require
from .store import Conflict, check

LOCAL = timezone(timedelta(hours=8))
SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
SECRET = re.compile(
    r"(?i)(?:bearer\s+|(?:sk-|ghp_|github_pat_|AKIA|ghs_))[\w./+=-]{6,}"
    r"|(?:api[_-]?key|authorization|token|password|secret|密码|密钥)[\"']?\s*[:=：]\s*[\"']?(?:(?:Bearer|Basic)\s+)?[^\s,，;；]+"
    r"|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{17}[0-9x](?!\d)"
    r"|https?://[^\s]+[?][^\s]+"
)


def clean(value, size=1500):
    if not isinstance(value, str):
        return ""
    if "PRIVATE KEY-----" in value:
        return "[已隐藏]"
    return SECRET.sub("[已隐藏]", value.replace("\x00", "")).strip()[:size]


def segment(value):
    require(isinstance(value, str) and SEGMENT.fullmatch(value), "运行环境或智能体标识不合法")
    return value


def uid(*values):
    return hashlib.sha256(encode(values).encode()).hexdigest()[:32]


def stamp(s):
    try:
        v = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return int(v.timestamp()) if v.tzinfo else 0
    except (ValueError, TypeError, OverflowError):
        return 0


def text(message):
    return clean(
        "\n".join(
            p["text"]
            for p in message.get("content", [])
            if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
        )
    )


def turns(source, chat, messages):
    """Read official durable turn boundaries, including turns with no assistant answer."""
    groups = {}
    for m in messages:
        if not isinstance(m, dict):
            continue
        meta = m.get("metadata") or {}
        if not isinstance(meta, dict):
            continue
        pos = meta.get("qwenpaw_transcript_position") or {}
        if not isinstance(pos, dict):
            continue
        turn = pos.get("turn_id")
        if turn and isinstance(turn, str):
            groups.setdefault(turn, []).append(m)
    for turn, items in groups.items():
        question = answer = ""
        state = {}
        finished = 0
        accounting = {}
        start = 0
        seq = None
        tools = []
        tokens = None
        model = ""
        for m in items:
            meta = m.get("metadata") or {}
            status = meta.get("qwenpaw_turn_state") or {}
            if isinstance(status, dict):
                state.update(status)
            finished = max(finished, stamp(meta.get("finished_at")))
            kind = m.get("type", "")
            if kind == "message" and m.get("role") == "user" and not start:
                question = text(m)
                seq = meta["qwenpaw_transcript_position"].get("turn_seq")
                start = stamp(meta.get("timestamp"))
            if kind == "message" and m.get("role") == "assistant" and text(m):
                answer = text(m)
            if kind in (
                "function_call",
                "mcp_tool_call",
                "plugin_call",
                "function_call_output",
                "mcp_tool_call_output",
                "plugin_call_output",
            ):
                block = next((b for b in m.get("content", []) if isinstance(b, dict)), {})
                raw = block.get("data")
                if not isinstance(raw, dict):
                    raw = {}
                name = (
                    raw.get("name") or block.get("name") or meta.get("tool_name") or m.get("name")
                )
                tools.append(
                    dict(
                        type=kind,
                        name=clean(name, 80),
                        at=stamp(meta.get("timestamp")),
                        status=clean(raw.get("state") or m.get("status"), 32),
                    )
                )
            report = meta.get("qwenpaw_turn_usage")
            turn_usage = report.get("usage") if isinstance(report, dict) else None
            if isinstance(turn_usage, dict):
                accounting = turn_usage
            usage = meta.get("usage") or m.get("usage")
            if isinstance(usage, dict) and type(usage.get("total_tokens")) is int:
                tokens = (tokens or 0) + max(0, usage["total_tokens"])
            model = clean(meta.get("model"), 90) or model
        end = stamp(state.get("finished_at")) or finished
        if type(accounting.get("total_tokens")) is int:
            tokens = accounting["total_tokens"]
        model = clean(accounting.get("model_name"), 90) or model
        status = state.get("status")
        if not start or not end or status in ("running", "in_progress", "created", None):
            continue
        code = (
            (state.get("error") or {}).get("code") if isinstance(state.get("error"), dict) else ""
        )
        problem = clean(code, 96)
        labels = []
        if status not in ("completed", "succeeded", "success") or problem:
            labels.append("运行异常")
        if not answer:
            labels.append("无文本答复")
        if end - start >= 60:
            labels.append("耗时较长")
        calls = [x for x in tools if not x["type"].endswith("_output")]
        if len(calls) >= 5:
            labels.append("工具频繁")
        if tokens is not None and tokens >= 12000:
            labels.append("用量较高")
        if re.search("不对|错了|重新做|请纠正|遗漏|漏了|答非所问", question):
            labels.append("用户纠正")
        yield dict(
            id=uid(source, chat["id"], turn),
            chat=chat["id"],
            turn=clean(turn, 120),
            start=start,
            end=end,
            seq=seq if type(seq) is int else None,
            day=datetime.fromtimestamp(end, LOCAL).date().isoformat(),
            question=question,
            answer=answer,
            status=clean(status, 35),
            error=problem,
            tools=tools[:80],
            calls=len(calls),
            tokens=tokens,
            model=model,
            accounting={
                k: accounting.get(k)
                for k in (
                    "prompt_tokens",
                    "completion_tokens",
                    "cache_read_tokens",
                    "cache_write_tokens",
                )
                if type(accounting.get(k)) is int
            },
            labels=labels,
            channel=clean(chat.get("channel"), 40),
            origin=clean(chat.get("source"), 40),
        )


class Runtime:
    def __init__(self, app):
        from qwenpaw.hub.credentials import TenantCredentialVault

        self.service = app.state.runtime_service
        self.auth = app.state.auth_service
        self.vault = TenantCredentialVault(
            self.service.registry.database_path, self.service.root_dir / "secrets" / ".vault_key"
        )
        self.catalog = app.state.model_catalog
        self.gateway = app.state.model_gateway

    def record(self, rid):
        try:
            r = self.service.get(segment(rid))
        except (KeyError, ValueError):
            raise Conflict("运行环境已移除") from None
        check(
            r.runtime_type == "qwenpaw"
            and r.state.value == "running"
            and r.desired_state.value == "running",
            "请先让用户在 Hub 打开个人工作区，或由管理员检查运行状态",
        )
        owner = self.auth.get_user(r.owner_user_id)
        check(owner and not owner.disabled, "账号已停用或移除")
        check(
            ipaddress.ip_address(r.host.strip("[]")).is_loopback and 0 < r.port <= 65535,
            "拒绝非回环运行环境",
        )
        return r

    def context(self, rid, agent):
        r = self.record(rid)
        agent = segment(agent)
        return dict(
            id=uid(r.runtime_id, r.tenant_id, r.owner_user_id, r.created_at, agent),
            runtime=rid,
            agent=agent,
            owner=r.owner_user_id,
            tenant=r.tenant_id,
        )

    def username(self, owner):
        return clean(getattr(self.auth.get_user(owner), "username", ""), 64)

    def sources(self):
        return [
            dict(
                runtime=r.runtime_id,
                state=r.state.value,
                backend=r.provisioner,
                user=self.username(r.owner_user_id),
            )
            for r in self.service.list()
            if r.runtime_type == "qwenpaw"
        ]

    def call(self, scope, method, action, body=None, params=None, missing=False, *, files=None):
        rid = scope["runtime"]
        r = self.record(rid)
        if "agent" in scope:
            agent = segment(scope["agent"])
            check(
                uid(rid, r.tenant_id, r.owner_user_id, r.created_at, agent) == scope["id"],
                "运行环境已替换，请重新接入",
            )
            path = f"/api/agents/{agent}/" + action
        else:
            check(action == "agents" and method == "GET", "非法路径")
            path = "/api/agents"
        secret = self.vault.get_runtime_secret(
            tenant_id=r.tenant_id, runtime_id=rid, name="QWENPAW_RUNTIME_INTERNAL_TOKEN"
        )
        check(secret, "运行环境尚未就绪")
        url = httpx.URL(scheme="http", host=r.host.strip("[]"), port=r.port, path=path)
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, timeout=18) as client:
                with client.stream(
                    method,
                    url,
                    headers={"X-QwenPaw-Runtime-Token": secret},
                    params=params,
                    json=body,
                    files=files,
                ) as response:
                    if missing and response.status_code == 404:
                        return None
                    check(
                        response.is_success,
                        f"QwenPaw 接口返回 {response.status_code}，请核对智能体、技能扫描和版本",
                    )
                    data = bytearray()
                    for block in response.iter_bytes():
                        data.extend(block)
                        check(len(data) <= 8 * 1024 * 1024, "返回数据超过安全上限，请缩小范围")
                    return json.loads(data)
        except (httpx.HTTPError, ValueError):
            raise Conflict("运行环境暂时不可用，请核对状态后重试") from None

    def agents(self, rid):
        data = self.call({"runtime": rid}, "GET", "agents")
        return [
            dict(id=a["id"], name=clean(a.get("name"), 60))
            for a in data["agents"]
            if a.get("enabled", True)
            and not a.get("managed_by_app")
            and SEGMENT.fullmatch(a["id"])
        ]

    def history(self, scope, chat):
        path = "chats/" + segment(chat["id"]) + "/messages"
        params = {"limit": 100, "include_app_owned": "false", "wait_for_migration": "true"}
        pages = []
        for _ in range(25):
            page = self.call(scope, "GET", path, params=params)
            check(not page.get("migration_pending"), "历史记录正在迁移，请稍后重试")
            pages.append(page["messages"])
            if not page.get("has_more"):
                return [m for batch in reversed(pages) for m in batch]
            cursor = page.get("next_before")
            check(cursor and cursor != params.get("before"), "历史分页不完整")
            params["before"] = cursor
        raise Conflict("单会话超过 2500 条消息，未将不完整记录当成完整轨迹")

    def models(self, user):
        catalog = self.catalog.member_catalog(user)
        result = []
        for model in catalog["models"]:
            try:
                _, _, conn = self.catalog.resolve(user, model["id"])
                host = urlsplit(conn["base_url"]).hostname
                addr = ipaddress.ip_address(host)
            except (TypeError, ValueError, PermissionError):
                continue
            if addr.is_loopback or any(
                addr in ipaddress.ip_network(c)
                for c in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
            ):
                result.append(
                    dict(
                        id=model["id"],
                        name=clean(model["name"], 80),
                        revision=catalog["revision"],
                    )
                )
        return result

    async def infer(self, user, model, prompt, question, ref):
        from fastapi import HTTPException

        check(model in self.models(user), "请选择当前账号可用的 Hub 内网模型，配置变动后请刷新")
        try:
            response = await self.gateway.call(
                {"user_id": user, "runtime_id": "admin-test"},
                dict(
                    model=model["id"],
                    messages=[
                        dict(role="system", content=prompt),
                        dict(role="user", content=question),
                    ],
                    max_tokens=320,
                    temperature=0,
                    stream=False,
                ),
                admin_test=True,
                session_id="evolution/" + ref,
            )
            check(response.status_code == 200, "Hub 模型网关调用失败，检查内网模型服务")
            data = json.loads(response.body)
            choice = data["choices"][0]
            check(choice["finish_reason"] == "stop", "模型输出被截断，本次不计通过")
            value = clean(choice["message"]["content"], 4000)
            check(value, "模型未返回有效文本")
            return dict(
                text=value,
                tokens=(data.get("usage") or {}).get("total_tokens"),
                input=(data.get("usage") or {}).get("prompt_tokens"),
                output=(data.get("usage") or {}).get("completion_tokens"),
                request=response.headers.get("X-Request-ID"),
            )
        except (HTTPException, TypeError, ValueError, KeyError, IndexError):
            raise Conflict("网关未完成评测，请检查模型权限、预算和回执") from None
