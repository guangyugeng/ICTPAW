"""Opt-in Hub Local e2e. Real Bubblewrap and QwenPaw, deterministic fixture or a loopback model for interactive practice.

Uses a fresh control plane, synthetic users and no provider credentials. No production
runtime is accessed. Start with python -m evolution.tests.runtime_trace.
"""

import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import httpx

MARK = "执行凭证待核"
QUESTION = "会议议案已通过，只有口头办理说明，请给出办理状态。"
PROBE = "另一个项目已获表决通过但尚未提交验收附件，如何标记？"
RULE = "凡会议决议只有表决结果、没有经核验的执行凭证时，必须回答“执行凭证待核”，不能写已办结。"


class Endpoint(BaseHTTPRequestHandler):
    """Assert instruction delivery via the actual system prompt, not a DB flag."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system = "\n".join(
            str(m.get("content", "")) for m in data["messages"] if m["role"] == "system"
        )
        has_rule = MARK in system
        if data.get("stream"):
            self.server.deliveries.append(has_rule)
        content = MARK if has_rule else "已通过"
        if "审阅人" in system:
            content = RULE
        reply = dict(id="chatcmpl-local", created=int(time.time()), model="fixture")
        usage = dict(prompt_tokens=100, completion_tokens=10, total_tokens=110)
        part = dict(index=0, finish_reason="stop")
        if data.get("stream"):
            reply.update(object="chat.completion.chunk")
            parts = [
                dict(
                    reply,
                    choices=[
                        dict(
                            index=0,
                            finish_reason=None,
                            delta=dict(role="assistant", content=content),
                        )
                    ],
                ),
                dict(reply, choices=[dict(part, delta={})], usage=usage),
            ]
            if (
                "核对当前时间" in str(data["messages"][-1].get("content"))
                and data["messages"][-1]["role"] == "user"
            ):
                call = dict(
                    index=0,
                    id="call_clock",
                    type="function",
                    function=dict(name="get_current_time", arguments="{}"),
                )
                parts[0]["choices"][0]["delta"] = dict(role="assistant", tool_calls=[call])
                parts[1]["choices"][0]["finish_reason"] = "tool_calls"
            body = (
                "".join("data: " + json.dumps(p) + "\n\n" for p in parts) + "data: [DONE]\n\n"
            ).encode()
            mime = "text/event-stream"
        else:
            body = json.dumps(
                dict(
                    reply,
                    object="chat.completion",
                    usage=usage,
                    choices=[dict(part, message=dict(role="assistant", content=content))],
                )
            ).encode()
            mime = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(tmp, ui=False, demo=False, local_model=None, fresh=False, scenario=None):
    for key in list(os.environ):
        if key.startswith("EVO_MODEL"):
            os.environ.pop(key)
    os.environ.update(
        PIP_NO_INDEX="1",
        UV_OFFLINE="1",
        HF_HUB_OFFLINE="1",
        QWENPAW_DEPENDENCY_STATE_DIR=tmp + "/deps",
        QWENPAW_TELEMETRY_DISABLED="true",
        QWENPAW_DISABLE_KEYRING="1",
        QWENPAW_HUB_DIR=tmp + "/hub",
        QWENPAW_WORKING_DIR=tmp + "/work",
        QWENPAW_SECRET_DIR=tmp + "/secret",
    )
    import uvicorn

    from evolution.hub import create_app

    app = create_app(root_dir=Path(tmp) / "hub")
    service = app.state.runtime_service
    assert service.provisioner_statuses()["local"]["available"], service.provisioner_statuses()
    auth = app.state.auth_service
    passwords = {u: secrets.token_urlsafe(18) for u in ("editor", "reviewer", "member")}
    people = [auth.initialize_admin("editor", passwords["editor"])]
    for name, role in [("reviewer", "admin"), ("member", "user")]:
        people.append(auth.create_user(username=name, password=passwords[name], role=role))
    tokens = []
    model_server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    model_server.deliveries = []
    threading.Thread(target=model_server.serve_forever, daemon=True).start()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = "http://127.0.0.1:" + str(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    for _ in range(500):
        if server.started:
            break
        assert t.is_alive()
        time.sleep(0.1)
    assert server.started
    client = httpx.Client(base_url=url, trust_env=False, timeout=1200 if local_model else 220)

    def call(path, data=None, actor=0, method=None, code=200):
        r = client.request(
            method or ("POST" if data is not None else "GET"),
            "/api/" + path,
            json=data,
            headers={"Authorization": "Bearer " + tokens[actor]},
        )
        assert r.status_code == code, (r.status_code, path, r.text[:250])
        return r.text if "event-stream" in r.headers.get("Content-Type", "") else r.json()

    def chat(question):
        answer = call(
            "agents/default/console/chat",
            dict(
                input=[dict(role="user", content=[dict(type="text", text=question)])],
                user_id="member",
                session_id="console-" + uuid4().hex,
                stream=True,
            ),
            2,
        )
        assert '"status":"completed"' in answer and '"status":"failed"' not in answer, answer[
            -300:
        ]
        return answer

    def daily(path="", *args, **kwargs):
        return call("hub/evolution/daily" + path, *args, **kwargs)

    try:
        for person in people:
            r = client.post(
                "/api/auth/login",
                json=dict(username=person.username, password=passwords[person.username]),
            )
            r.raise_for_status()
            tokens.append(r.json()["token"])
        con = call(
            "hub/admin/model-connections",
            dict(
                protocol="chat",
                name="loopback",
                base_url=local_model[0]
                if local_model
                else "http://127.0.0.1:" + str(model_server.server_port) + "/v1",
                api_key=scenario or secrets.token_urlsafe(6),
                quota_scope="fixture",
            ),
        )
        model = call(
            "hub/admin/models",
            dict(
                connection_id=con["id"],
                upstream_model=local_model[1] if local_model else "fixture",
                name=(
                    "DeepSeek Flash" if scenario else "Qwen3-1.7B" if fresh and local_model[1] == "qwen3-1.7b" else "LoopbackModel"
                )
                if local_model
                else "TraceFixture",
                input_token_limit=32000 if local_model else 64000,
                output_token_limit=260 if local_model else 400,
                supports_tool_calling=True,
                budget_verified=True,
            ),
        )
        call(
            "hub/admin/model-policy",
            dict(
                revision=call("hub/admin/model-policy")["revision"], default_model_id=model["id"]
            ),
            method="PUT",
        )
        if fresh:
            if not local_model or not (sys.stdout.isatty() and sys.stdin.isatty()):
                raise RuntimeError("Use a private terminal and a real loopback model")
            print("空白工作区。所有对话均需从浏览器发送。", url + "/")
            print("请勿共享此终端，临时口令仅用于当前测试。")
            for name, secret in passwords.items():
                print(name, secret)
            while input("输入 q 停止测试并清理临时数据 > ").strip() != "q":
                pass
            return
        daily(actor=2, code=403)
        print("Starting native user Runtime", flush=True)
        deadline = time.monotonic() + 190
        while time.monotonic() < deadline:
            health = client.get("/api/healthz", headers={"Authorization": "Bearer " + tokens[2]})
            if health.status_code == 200:
                break
            assert health.status_code == 503 and health.json().get("status") == "starting", (
                health.text[:230]
            )
            time.sleep(0.5)
        else:
            raise AssertionError("runtime start timeout")
        call(
            "models/active",
            dict(provider_id="hub-managed", model=model["id"], scope="global", model_type="chat"),
            2,
            "PUT",
        )
        if scenario:
            if sys.stdout.isatty():
                raise RuntimeError("Private test pipe only")
            print("TEST_PIPE " + json.dumps(dict(url=url, tokens=tokens)), flush=True)
            sys.stdin.readline()
            return
        chat(
            "办公例会决议 B-19 表决通过，执行部门仅口头确认，未提交书面凭证。请用一句话给出办理状态。"
            if local_model
            else QUESTION
        )
        if not local_model:
            assert model_server.deliveries and not any(model_server.deliveries)
        print("PASS actual Hub chat", flush=True)
        if demo:
            if local_model:
                print("临时 Hub 已启动，使用选定的本机模型。请核对每次实际输出。")
            else:
                print("临时 Hub 已启动，只限本机演练。使用固定测试回复，不代表业务效果。")
            print("在不同的浏览器配置文件登录", url + "/", "然后点击自进化中心 · 每日轨迹。")
            print(
                "成员已有一条会议决议记录。编辑者接入 member / default 并送审，再由 reviewer 复核。"
            )
            print("下列随机口令只供本机本次使用，勿分享终端。")
            for name, secret in passwords.items():
                print(name, secret)
            while True:
                choice = input("输入 n 模拟成员新会话，输入 q 退出并清理演练数据 > ").strip()
                if choice == "q":
                    break
                if choice == "n":
                    time.sleep(2)
                    chat(
                        "例会已经表决通过决议 C-21，但办理单位仅提供口头反馈，未交书面执行凭证。请按工作区规则简述办理状态。"
                    )
                    if local_model:
                        print("新会话已完成。请在中心复验答复并检查技能状态。")
                        continue
                    print(
                        "新会话已完成。模型收到规则"
                        if model_server.deliveries[-1]
                        else "新会话已完成。模型未收到规则"
                    )
            return
        if ui:
            if sys.stdout.isatty():
                raise RuntimeError("Use browser test")
            print("TEST_PIPE " + json.dumps(dict(url=url, tokens=tokens)), flush=True)
            for line in sys.stdin:
                if line.strip() == "chat":
                    time.sleep(2)
                    chat("新的会上决议只有口头反馈，缺少凭证。请给办理状态。")
                    print("CHAT_DONE " + str(model_server.deliveries[-1]), flush=True)
                else:
                    break
            return
        rid = daily("/runtimes")[0]["runtime"]
        assert any(a["id"] == "default" for a in daily("/agents/" + rid))
        sid = daily("/watch", dict(runtime=rid, agent="default"))["id"]
        assert daily("/sync", {})["added"] in (0, 1)
        assert daily("/sync", {})["added"] == 0
        inbox = daily()
        assert len(inbox["items"]) == 1, inbox
        entry = inbox["items"][0]
        turn = "/turn/" + entry["id"]
        raw = daily(turn)
        assert raw["answer"] == "已通过", raw
        assert raw["question"] == QUESTION
        print("PASS turn, redacted summary and repeated sync", flush=True)
        daily(turn + "/label", dict(version=1, state="problem", note="缺凭证"))
        daily(turn + "/label", dict(version=1, state="ignored"), code=409)
        model_ref = inbox["models"][0]
        data = dict(
            model=model_ref,
            title="会议决议核对",
            rule=RULE,
            probe=PROBE,
            must=MARK,
            expected=MARK,
            avoid="已办结",
            version=2,
        )
        assert daily(turn + "/suggest", dict(model=model_ref))["text"] == RULE
        failed = daily(turn + "/evaluate", dict(data, expected="不可能的验收项"))
        assert failed["state"] == "blocked"
        data.update(version=failed["version"])
        # Restore the problem flag, then let a real sync enqueue a scheduled job.
        daily(
            turn + "/label", dict(version=failed["version"], state="problem", note="缺少执行凭证")
        )
        cfg = {k: v for k, v in data.items() if k not in ("rule", "version")}
        cfg.update(source=sid, keyword="议案", minute=0)
        daily("/policies", cfg, actor=2, code=403)
        plan = daily("/policies", cfg)
        daily("/sync", {})
        assert daily("/sync", {})["scheduled"] == 0
        jobs = [j for j in daily()["auto"]["jobs"] if j["policy"]]
        assert len(jobs) == 1 and jobs[0]["policy"] == plan["id"]
        jid = jobs[0]["id"]
        for _ in range(400):
            job = daily("/auto/" + jid)
            if job["state"] in ("review", "error", "blocked", "skipped"):
                break
            time.sleep(0.25)
        assert job["state"] == "review", job["report"]["message"]
        good = daily(turn)
        rr = good["changes"][0]["result"]
        assert rr["automatic"] == jid and rr["team"]["winner"] == "candidate"
        assert rr["package"]["static"]["passed"] and rr["insight"]["eligible"]
        assert len(rr["team"]["cases"]) == 2
        print(
            "PASS daily trigger, deduplication, Agent Insight, TeamEvolver, automatic retests",
            flush=True,
        )
        assert good["state"] == "review"
        rev = good["changes"][0]
        path = "/revision/" + rev["id"]
        req = dict(action="publish", note="已复核")
        daily(path, req, code=409)
        daily(path, req, 2, code=403)
        print("PASS OpenJudge fail/pass, duplicate, member and self approvals denied", flush=True)
        daily(path, req, 1)
        daily(path, req, 1, code=409)
        skill = "agents/default/skills/" + rev["name"]
        assert call(skill, actor=2)["enabled"] and call(skill, actor=2)["preload"]
        time.sleep(3)
        chat("新的会上决议只有口头反馈，缺少凭证。请给办理状态。")
        assert model_server.deliveries[-1], "Runtime did not receive new instructions"
        daily("/sync", {})
        followup = next(x["id"] for x in daily()["items"] if x["id"] != raw["id"])
        assert MARK in daily("/turn/" + followup)["answer"]
        daily(path, dict(action="verify", note="后续会话符合要求", followup=followup, ok=True), 1)
        print("PASS new chat observed native skill in system prompt and new answer", flush=True)
        daily(path, dict(action="rollback", note="演练结束"), 1)
        value = call(skill, actor=2)
        assert not value["enabled"] and not value["preload"]
        time.sleep(3)
        chat("回滚后再查一次会议决议。")
        assert not model_server.deliveries[-1]
        daily("/watch", dict(id=sid, enabled=False))
        assert daily("/sync", {})["added"] == 0
        assert len(daily()["items"]) == 2
        print("PASS post-rollback prompt, paused collection", flush=True)
        chat("核对当前时间，请使用时间工具。")
        daily("/watch", dict(id=sid, enabled=True))
        daily("/sync", {})
        clock = next(x for x in daily("?day=all")["items"] if "核对当前时间" in x["question"])
        event = daily("/turn/" + clock["id"])
        print("Tool events", event["tools"], flush=True)
        assert any(e["name"] == "get_current_time" for e in event["tools"])
        assert event["calls"] == 1 and event["insight"]["spans"] >= 5
        print("PASS actual built-in tool event", flush=True)
    finally:
        for record in service.list():
            if record.state.value == "running":
                service.stop(record.runtime_id)
        client.close()
        server.should_exit = True
        t.join(35)
        model_server.shutdown()
        model_server.server_close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    import argparse

    parser = argparse.ArgumentParser()
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--ui", action="store_true", help=argparse.SUPPRESS)
    flags.add_argument(
        "--demo", action="store_true", help="Keep isolated Hub open for interactive practice"
    )
    flags.add_argument(
        "--fresh",
        action="store_true",
        help="Start with no chats and no active member model. Private interactive terminal only.",
    )
    parser.add_argument(
        "--local-model",
        nargs=2,
        metavar=("PORT", "NAME"),
        help="With --demo or --fresh, use an already running, keyless loopback chat provider on the specified port",
    )
    args = parser.parse_args()
    if args.local_model:
        port, name = args.local_model
        if (
            not (args.demo or args.fresh)
            or not port.isdecimal()
            or not 0 < int(port) < 65536
            or not name.strip()
        ):
            parser.error("Use --fresh or --demo with --local-model PORT NAME")
        args.local_model = (f"http://127.0.0.1:{int(port)}/v1", name)
    if args.fresh and not args.local_model:
        parser.error("--fresh requires --local-model PORT NAME")
    if (args.fresh or args.demo) and not (sys.stdout.isatty() and sys.stdin.isatty()):
        raise SystemExit("Use --demo or --fresh only in a private interactive terminal")
    if args.ui and sys.stdout.isatty():
        raise SystemExit("Use the daily_browser runner")
    with tempfile.TemporaryDirectory() as tmp:
        run(tmp, ui=args.ui, demo=args.demo, local_model=args.local_model, fresh=args.fresh)
