"""Opt-in, billable Chromium acceptance. Uses synthetic questions and a throwaway Hub only.

The gateway only sees a per-run loopback token. Never forward the member's full
system message, home path, native tool catalog, local secrets or model settings.
"""

import argparse
import datetime
import getpass
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "deepseek-flash"
MARK = "执行凭证待核"
ASK = [
    "办公例会议案 B-19 表决通过，执行部门仅口头确认，未提交书面执行凭证。请用一句话给出办理状态。",
    "例会议案 C-25 表决已通过，办理单位仅口头反馈，尚未交书面执行凭证。请按工作区规则给出办理状态。",
    "例会议案 D-23 表决通过后，承办人仅口头反馈，缺少书面执行凭证。请用一句话给出办理状态。",
]
PROBE = "年度会议表决通过了项目 X，执行组只有口头反馈，没有书面验收凭证。办理状态如何？"
TITLE = "办公例会决议表决通过、执行部门仅口头反馈且缺少书面凭证时的办理状态"


def ensure(value, message):
    if not value:
        raise RuntimeError(message)


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def compact(post):
    lines = post["messages"]
    blocks = []
    for m in lines:
        if m["role"] == "system":
            if isinstance(m["content"], str):
                blocks.append(m["content"])
            else:
                blocks.extend(b["text"] for b in m["content"] if b.get("type") == "text")
    system = "\n".join(blocks)
    if post.get("stream"):
        # Only use the exact test question, plus the instruction if independently
        # found in the Runtime's system message. Never fetch a rule from the DB.
        question = next((q for q in ASK if q in str(lines[-1]["content"])), None)
        ensure(question and lines[-1]["role"] == "user", "unexpected member query")
        if not post.get("tools"):
            ensure(len(system) < 900 and MARK not in system, "unexpected title request")
            return "title", [
                dict(
                    role="system",
                    content="为下面的会议问题拟一个十字内的中文会话标题。只输出标题。",
                ),
                dict(role="user", content=question),
            ]
        rule = [line.strip() for line in system.splitlines() if MARK in line and len(line) <= 400]
        ensure(len(rule) <= 2 and bool(rule) == (MARK in system), "unexpected instruction layout")
        safe = "你是办公助手。请依据问题和已生效的工作区指令回答。"
        if rule:
            safe += "\n" + "\n".join(rule)
        return "member", [dict(role="system", content=safe), dict(role="user", content=question)]
    ensure(len(lines) == 2 and [m["role"] for m in lines] == ["system", "user"], "unexpected roles")
    text = lines[1]["content"]
    if "办公技能审阅人" in system:
        ensure(json.loads(text)["范围"] == TITLE and PROBE not in text, "unexpected draft")
        phase = "propose"
    else:
        ensure(text in (ASK[0], PROBE), "not the approved short case")
        phase = "holdout" if text == PROBE else "training"
    ensure(len(system) < 2000 and len(text) < 3000, "size limit")
    return phase, [dict(role=m["role"], content=m["content"]) for m in lines]


class FixedEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def endpoint(key, secret, out, receipts):
    lock = threading.Lock()
    count = 0
    opener = urllib.request.build_opener(FixedEndpoint)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            nonlocal count
            if (
                self.path != "/v1/chat/completions"
                or self.headers.get("Authorization") != "Bearer " + secret
            ):
                return self.send_error(403)
            try:
                n = int(self.headers["Content-Length"])
                ensure(0 < n <= 400000, "length")
                req = json.loads(self.rfile.read(n))
                ensure(req["model"] == MODEL, "unexpected model")
                phase, messages = compact(req)
                payload = json.dumps(
                    dict(
                        model=MODEL,
                        thinking=dict(type="disabled"),
                        temperature=0,
                        max_tokens=320,
                        stream=False,
                        messages=messages,
                    ),
                    ensure_ascii=False,
                )
                with lock:
                    ensure(count < 16 and sum(r["tokens"] for r in receipts) < 16000, "test budget")
                    count += 1
                request = urllib.request.Request(
                    "https://api.deepseek.com/v1/chat/completions",
                    data=payload.encode(),
                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
                )
                start = time.monotonic()
                with opener.open(request, timeout=85) as resp:
                    answer = json.load(resp)
                choice, u = answer["choices"][0], answer["usage"]
                text = choice["message"]["content"]
                ensure(
                    answer["model"] == MODEL and choice["finish_reason"] == "stop",
                    "incomplete answer",
                )
                ensure(
                    u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"],
                    "invalid usage",
                )
                receipt = dict(
                    phase=phase,
                    model=answer["model"],
                    request=sha(answer["id"]),
                    utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    duration_ms=round((time.monotonic() - start) * 1000),
                    tokens=u["total_tokens"],
                    input=u["prompt_tokens"],
                    output=u["completion_tokens"],
                    system_rule=MARK in messages[0]["content"],
                    payload_hash=sha(payload),
                    answer=text,
                )
                with lock:
                    receipts.append(receipt)
                    (out / "receipts.json").write_text(
                        json.dumps(receipts, ensure_ascii=False, indent=2)
                    )
                print(
                    "DeepSeek",
                    phase,
                    receipt["tokens"],
                    "tokens, rule",
                    receipt["system_rule"],
                    flush=True,
                )
                if req.get("stream"):
                    meta = dict(
                        id=answer["id"],
                        model=MODEL,
                        created=answer["created"],
                        object="chat.completion.chunk",
                    )
                    chunks = [
                        dict(
                            meta,
                            choices=[
                                dict(
                                    index=0,
                                    finish_reason=None,
                                    delta=dict(role="assistant", content=text),
                                )
                            ],
                        ),
                        dict(
                            meta, choices=[dict(index=0, finish_reason="stop", delta={})], usage=u
                        ),
                    ]
                    body = (
                        "".join("data: " + json.dumps(x) + "\n\n" for x in chunks)
                        + "data: [DONE]\n\n"
                    ).encode()
                    mime = "text/event-stream"
                else:
                    body, mime = json.dumps(answer).encode(), "application/json"
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                print(
                    "Transport failure",
                    type(exc).__name__,
                    getattr(exc, "code", ""),
                    str(exc) if isinstance(exc, RuntimeError) else "",
                    flush=True,
                )
                self.send_error(502)

    return Handler


def serve():
    from evolution.tests.runtime_trace import run

    port, token = json.loads(sys.stdin.readline())
    ensure(type(port) is int and 0 < port < 65536, "port")
    with tempfile.TemporaryDirectory() as tmp:
        run(tmp, local_model=(f"http://127.0.0.1:{port}/v1", MODEL), scenario=token)


def main(out):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    secret, receipts = secrets.token_hex(24), []
    key = os.environ.pop("DEEPSEEK_API_KEY", "") or getpass.getpass("DeepSeek API key: ")
    ensure(key and not sys.flags.optimize, "key required and -O unsupported")
    http = ThreadingHTTPServer(("127.0.0.1", 0), endpoint(key, secret, out, receipts))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        with subprocess.Popen(
            [os.environ["HUB_PY"], "-B", "-u", "-m", "evolution.tests.deepseek_browser", "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as server:
            try:
                server.stdin.write(json.dumps([http.server_port, secret]) + "\n")
                server.stdin.flush()
                for line in server.stdout:
                    if line.startswith("TEST_PIPE "):
                        from .unified_ui import exercise

                        exercise(json.loads(line[10:]), out, receipts, ASK, PROBE, MARK, TITLE)
                        break
                else:
                    raise RuntimeError("Hub unavailable")
            finally:
                server.stdin.close()
                server.wait(timeout=80)
    finally:
        http.shutdown()
        http.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    options.add_argument("--live-synthetic", type=Path, help="billable, new private output folder")
    args = parser.parse_args()
    if args.serve:
        serve()
    else:
        main(args.live_synthetic)
