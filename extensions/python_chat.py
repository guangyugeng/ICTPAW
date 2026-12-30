"""Before console inference try one opt-in personal SOP; after inference inspect native receipts."""

import json
import logging
import os
import re
from uuid import uuid4

import httpx
from starlette.responses import StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from evolution.native import uid
from .base import channel, endpoint, service_headers

CHAT = re.compile(r"/api/(?:agents/([A-Za-z0-9_][\w.-]{0,127})/)?console/chat/?")
logger = logging.getLogger(__name__)


def payload(data, agent):
    if (
        not isinstance(data, dict)
        or data.get("stream", True) is False
        or data.get("reconnect")
        or data.get("channel", "console") != "console"
    ):
        return
    context = data.get("request_context") or {}
    if not isinstance(context, dict):
        return
    for declared in (data.get("agent_id"), context.get("agent_id")):
        if declared and declared != agent:
            return
    session = data.get("session_id")
    messages = data.get("input")
    if (
        not isinstance(session, str)
        or not 1 <= len(session) <= 256
        or not isinstance(messages, list)
        or len(messages) != 1
    ):
        return
    msg = messages[0]
    if not isinstance(msg, dict) or msg.get("role") != "user":
        return
    parts = msg.get("content")
    if isinstance(parts, str):
        parts = [dict(type="text", text=parts)]
    text = ""
    if (
        isinstance(parts, list)
        and len(parts) == 1
        and isinstance(parts[0], dict)
        and parts[0].get("type") == "text"
    ):
        text = parts[0].get("text")
    if not isinstance(text, str) or any(
        obj.get(k)
        for obj in (msg, data, context, msg.get("metadata") or {})
        if isinstance(obj, dict)
        for k in ("attachments", "files", "file_ids")
    ):
        text = ""
    meta = msg.get("metadata")
    if not isinstance(meta, dict):
        meta = {}
    key = (
        meta.get("client_message_id")
        or data.get("client_message_id")
        or msg.get("id")
        or uuid4().hex
    )
    return dict(
        agent=agent, question=text, session=session, request=uid(session, agent, key)
    )


async def internal(action, auth, data, timeout):
    async with httpx.AsyncClient(
        transport=channel("sop", True),
        base_url=endpoint("sop"),
        trust_env=False,
        timeout=timeout,
    ) as client:
        r = await client.post(
            "/internal/v1/python/" + action,
            headers=service_headers() | {"authorization": auth},
            json=data,
        )
        r.raise_for_status()
        return r.json()


async def capture(auth, agent, session):
    try:
        await internal("capture", auth, dict(agent=agent, session=session), 75)
    except Exception as e:
        logger.warning("Python SOP capture deferred (%s)", type(e).__name__)


def events(body, session):
    # The console consumes native QwenPaw response/message/content envelopes.
    mid = "msg_" + uuid4().hex
    rid = uuid4().hex
    msg = dict(
        object="message",
        id=mid,
        role="assistant",
        name="assistant",
        type="message",
        content=[],
        status="in_progress",
    )
    item = dict(
        object="content",
        type="text",
        text=body,
        index=0,
        delta=False,
        msg_id=mid,
        status="completed",
    )
    complete = msg | dict(content=[item], status="completed")
    root = dict(
        object="response", id=rid, session_id=session, output=[], status="created"
    )
    for n, event in enumerate(
        [
            root,
            root | dict(status="in_progress"),
            msg,
            item,
            complete,
            root
            | dict(
                output=[complete],
                status="completed",
                metadata={"ictpaw_python_sop": True, "model_tokens": 0},
            ),
        ],
        1,
    ):
        yield (
            "data: "
            + json.dumps(event | dict(sequence_number=n), ensure_ascii=False)
            + "\n\n"
        )


async def route_chat(request, manager):
    """Fail open before match. Never silently dispatch to a paid model after a hit."""
    m = CHAT.fullmatch(request.url.path)
    auth = request.headers.get("authorization", "")
    length = request.headers.get("content-length", "")
    if (
        not m
        or request.method != "POST"
        or not auth.startswith("Bearer ")
        or os.getenv("ICTPAW_PYTHON_CHAT", "1") == "0"
        or request.headers.get("x-ictpaw-skip-sop") == "1"
        or not length.isdecimal()
        or len(length) > 7
        or int(length) > 524288
        or request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        return None, None
    agent = m[1] or request.headers.get("x-agent-id") or "default"
    after = None
    try:
        if not await run_in_threadpool(manager.healthy, "sop"):
            return None, None
        data = payload(await request.json(), agent)
        if not data:
            return None, None
        if os.getenv("ICTPAW_PYTHON_CAPTURE", "1") != "0":
            after = BackgroundTask(capture, auth, agent, data["session"])
        if not data["question"] or len(data["question"]) > 4096:
            return None, after
        hit = await internal("find", auth, data, 8)
        if not hit:
            return None, after
    except Exception as exc:
        logger.warning("Python SOP preflight skipped (%s)", type(exc).__name__)
        return None, after
    try:
        result = await internal(
            "invoke", auth, data | dict(key=hit["key"], rev=hit["rev"]), 125
        )
        stdout = result["stdout"][:12000].replace("```", "`` `")
        body = "**个人 Python SOP · 未调用对话模型**\n\n"
        if stdout:
            body += "```text\n" + stdout + "\n```\n\n"
        body += "[查看完整结果及附件](/hub/sop/python#run-" + result["id"] + ")"
    except Exception:
        body = "个人 Python SOP 已匹配，执行未完成。请检查[运行记录](/hub/sop/python#runs)。本次未转交对话模型。"
    return StreamingResponse(
        events(body, data["session"]),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-ICTPAW-SOP": "python",
        },
    ), None
