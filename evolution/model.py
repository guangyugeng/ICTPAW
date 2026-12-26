"""Only operators can configure the model. No ambient HTTP proxies, redirects or remote DNS."""

import http.client
import ipaddress
import json
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from .slots import digest, encode, require

PRIVATE = tuple(
    map(
        ipaddress.ip_network,
        (
            "127.0.0.0/8",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "::1/128",
            "fc00::/7",
        ),
    )
)


def target():
    base = urlsplit(os.getenv("EVO_MODEL_BASE", ""))
    model = os.getenv("EVO_MODEL", "")
    require(
        model
        and base.scheme in ("http", "https")
        and not base.username
        and not base.password
        and base.hostname
        and not base.query
        and not base.fragment,
        "请由运维配置内网模型",
    )
    ip = ipaddress.ip_address(base.hostname)
    require(
        any(ip in block for block in PRIVATE) and "%" not in base.netloc,
        "仅允许内网或回环 IP",
    )
    require(
        ip.is_loopback
        or base.scheme == "https"
        or os.getenv("EVO_ALLOW_LAN_HTTP") == "1",
        "内网非回环地址默认要求 HTTPS",
    )
    return base, model


def identity():
    base, model = target()
    return dict(
        name=model,
        endpoint=digest(base.geturl()),
        revision=os.getenv("EVO_MODEL_REVISION", ""),
    )


class Model:
    def __init__(self, limit, record=lambda info: None):
        self.limit = limit
        self.total = 0
        self.record = record

    def __call__(self, prompt, value, phase="execute"):
        base, model = target()
        body = dict(
            model=model,
            temperature=0,
            stream=False,
            messages=[
                dict(role="system", content=prompt),
                dict(role="user", content=value),
            ],
        )
        remaining = self.limit - self.total
        # Budget on actual usage. Reserve input bytes conservatively, then bound generation.
        remaining -= len(encode(body["messages"]).encode()) + 64
        require(remaining >= 1, "Token 预算不足，已阻止新请求")
        body["max_tokens"] = min(remaining, 384)
        headers = {"Content-Type": "application/json"}
        key = os.getenv("EVO_MODEL_KEY")
        secret_file = os.getenv("EVO_MODEL_KEY_FILE")
        if secret_file:
            require(not key, "请选择一种模型凭据来源")
            key = Path(secret_file).read_text().strip()
            require(key and "\n" not in key and "\r" not in key, "模型凭据文件无效")
        if key:
            headers["Authorization"] = "Bearer " + key
        params = dict(host=base.hostname, port=base.port, timeout=90)
        if base.scheme == "https":
            conn = http.client.HTTPSConnection(
                **params,
                context=ssl.create_default_context(cafile=os.getenv("EVO_MODEL_CA")),
            )
        else:
            conn = http.client.HTTPConnection(**params)
        try:
            conn.request(
                "POST",
                base.path.rstrip("/") + "/chat/completions",
                encode(body).encode(),
                headers,
            )
            response = conn.getresponse()
            require(response.status == 200, f"模型服务异常 HTTP {response.status}")
            raw = response.read(1048577)
            require(len(raw) <= 1048576, "模型回复过大")
            d = json.loads(raw)
            usage = d.get("usage") or {}
            values = [
                usage.get(k)
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            ]
            require(
                all(type(x) is int and x >= 0 for x in values)
                and values[2] > 0
                and values[0] + values[1] == values[2],
                "缺少准确的模型 Token 计量",
            )
            self.total += values[2]
            self.record(
                dict(phase=phase, input=values[0], output=values[1], total=values[2])
            )
            require(self.total <= self.limit, "模型实耗超出预算，停止本轮")
            item = d["choices"][0]
            require(item.get("finish_reason") == "stop", "模型未正常完成或输出截断")
            result = item["message"]["content"]
            require(isinstance(result, str) and len(result) <= 8192, "模型回复格式异常")
            return result, values[2]
        except (
            http.client.HTTPException,
            OSError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ):
            raise RuntimeError("内网模型调用失败或协议异常") from None
        finally:
            conn.close()
