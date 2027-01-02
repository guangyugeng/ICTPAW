"""QwenPaw 2.3.1.post1 plugin. Receives only already-permitted tool calls."""
import hashlib
import json
import re
import time
from pathlib import Path

from agentscope.message import HintBlock, TextBlock, ToolResultState
from agentscope.middleware import MiddlewareBase
from agentscope.tool import ToolResponse
from qwenpaw.loop.gates import StopAction, StopHandlerResult
from .decisions import Judge, LOG, READS, bounded

TAG = "_ictpaw_piccolo_turn"
HINTS = {
    "enough": "现有检索结果可能已足够。核对出处和范围，避免重复执行同一查询。",
    "refine": "检索证据可能不足。核对缺口，只在用户授权范围内调整查询或查阅另一来源。",
    "conflict": "检索证据可能冲突。核对适用版本和来源，无法确认时明确说明。",
    "transient": "只读检索暂时失败。若仍有预算，可按工具退避规则重新发起一次，仍须通过权限检查。",
    "correct": "检索参数或路径可能不正确。核对后再决定是否修改查询，避免原样重试。",
    "halt": "停止重试，向用户说明权限或访问限制。",
}
REVISIONS = {
    "missing": "检查原请求中是否遗漏交付项。",
    "unsupported": "检查答复中是否有与工具证据矛盾的结论。",
}


def signature(call):
    if call.name not in READS or not isinstance(call.input, str) or len(call.input) > 8192:
        return None
    try:
        q = json.loads(call.input)
        if type(q) is not dict:
            return None
        data = json.dumps([call.name, q], sort_keys=True, allow_nan=False)
        return hashlib.sha256(data.encode()).digest()
    except (ValueError, RecursionError):
        return None


def user_goal(inputs):
    for msg in reversed(inputs if isinstance(inputs, list) else [inputs]):
        if getattr(msg, "role", None) == "user":
            return bounded(msg.get_text_content(), 480)
    return None


def tool_text(result):
    texts = []
    for part in result.content:
        if not isinstance(part, TextBlock):
            return None
        texts.append(part.text)
    return bounded("\n".join(texts), 900)


class Harness(MiddlewareBase):
    """One middleware per request, never a global conversation or result cache."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.goal = None

    async def on_reply(self, agent, input_kwargs, next_handler):
        active = user_goal(input_kwargs.get("inputs"))
        if not active or input_kwargs.get("structured_schema") is not None or hasattr(agent, TAG):
            async for event in next_handler():
                yield event
            return
        self.goal = active
        self.judge = Judge(self.cfg)
        self.pending = self.last = self.skip = None
        self.seen = set()
        self.initial = True
        self.checked = self.mixed = self.revising = False
        self.serial = 0
        self.inflight = 0
        setattr(agent, TAG, self)
        try:
            async for event in next_handler():
                yield event
        finally:
            delattr(agent, TAG)
            self.goal = self.pending = self.last = self.skip = None
            self.seen.clear()

    async def on_acting(self, agent, input_kwargs, next_handler):
        if getattr(agent, TAG, None) is not self:
            async for event in next_handler():
                yield event
            return
        if self.revising:
            yield ToolResponse(state=ToolResultState.DENIED, content=[TextBlock(
                text="本次复核仅允许根据已有证据修订答复。没有执行工具。")])
            return
        call = input_kwargs["tool_call"]
        sig = signature(call)
        self.serial += 1
        ticket = self.serial
        previous, self.skip = self.skip, None
        if (previous and sig and not self.mixed and previous[0] == sig and
                time.monotonic() < previous[1] and not self.inflight):
            LOG.info("kind=duplicate decision=skip")
            # Never replay private output. Tell the model the tool did not run.
            yield ToolResponse(state=ToolResultState.ERROR, content=[TextBlock(
                text="本轮刚才的同一只读检索已有足够证据，本次未执行。请核对前次结果或调整查询。")])
            return

        # Parallel batches, foreign tools, multiple lookups without a reasoning
        # boundary and side effects invalidate the evidence for final review.
        if self.inflight or self.pending or not sig:
            self.mixed = True
        self.last = self.pending = None
        self.inflight += 1
        try:
            async for event in next_handler():
                if (isinstance(event, ToolResponse) and ticket == self.serial and sig
                        and self.inflight == 1 and event.state in
                        (ToolResultState.SUCCESS, ToolResultState.ERROR)):
                    text = tool_text(event)
                    if text and getattr(agent, TAG, None) is self:
                        self.pending = (sig, call.name, text, event.state == ToolResultState.SUCCESS)
                yield event
        finally:
            self.inflight -= 1

    async def advice(self):
        if self.initial:
            self.initial = False
            if self.cfg["catalog"]:
                match = await self.judge.choose("sop", {"task": self.goal})
                if match and match != "none":
                    ident = self.cfg["catalog"][int(match[1:])]["id"]
                    return f"候选 SOP 编号 {ident}。仅供核对，须先检查适用性、版本和访问权限，不能据此自动执行。"
        if not self.pending or self.inflight:
            return None
        sig, tool, text, success = self.pending
        self.pending = None
        self.last = {"task": self.goal, "tool": tool, "result": text,
                     "status": "success" if success else "error"}
        if not success and sig in self.seen:
            return "停止重试，说明连续失败的原因。"
        if not success:
            self.seen.add(sig)
        elif sig in self.seen:
            self.seen.discard(sig)
        kind = "retrieval" if success else "recovery"
        action = await self.judge.choose(kind, self.last)
        if (action == "transient" and (not re.search(
                r"timeout|timed out|temporarily unavailable|429|503|超时|繁忙", text, re.I)
                or re.search(r"denied|forbidden|unauthorized|401|403|拒绝|权限", text, re.I))):
            action = "halt"
        if action == "enough" and not self.mixed and not self.cfg["observe"]:
            self.skip = (sig, time.monotonic() + 30)
        return HINTS.get(action)

    async def on_reasoning(self, agent, input_kwargs, next_handler):
        hint = None
        if getattr(agent, TAG, None) is self:
            advice = await self.advice()
            if advice and not self.cfg["observe"]:
                hint = HintBlock(source="ictpaw-piccolo", hint="Piccolo 建议，不改变用户授权。"+advice)
                agent.state.append_context(agent.name, [hint])
        try:
            args = {"tool_choice":"none"} if getattr(agent, TAG, None) is self and self.revising else {}
            async for event in next_handler(**args):
                yield event
        finally:
            if hint:
                # Temporary hint for one reasoning pass, not a persistent memory.
                for msg in reversed(agent.state.context):
                    if any(getattr(block, "id", None) == hint.id for block in msg.content):
                        msg.content = [b for b in msg.content if getattr(b, "id", None) != hint.id]
                        break

    async def check_final(self, ctx):
        bypass = StopHandlerResult(action=StopAction.BYPASS)
        if self.checked or self.mixed or self.inflight or not self.last or ctx["has_tool_calls"]:
            return bypass
        # Do not compete with active Mission/Goal/custom stop policies.
        handlers = getattr(ctx["agent"], "_get_stop_handlers", lambda: [])()
        if handlers:
            from qwenpaw.loop.gates.runner import _filter_by_scope
            if any(row.scope not in ("", "default") for row in _filter_by_scope(handlers)):
                return bypass
        cfg = ctx["agent"]._agent_config.running
        limits = [cfg.max_iters, cfg.loop.iteration.max_iterations,
                  getattr(getattr(ctx["agent"], "react_config", None), "max_iters", None)]
        if (cfg.loop.rubric.enabled or any(ctx["iteration"] + 1 >= lim
                                          for lim in limits if isinstance(lim, int))):
            return bypass
        draft = bounded(ctx["final_msg"].get_text_content(), 800)
        if not draft:
            return bypass
        self.checked = True
        answer = await self.judge.choose("completion", {**self.last, "draft": draft})
        if self.cfg["observe"] or answer not in REVISIONS:
            return bypass
        self.revising = True
        return StopHandlerResult(
            action=StopAction.INTERRUPT_AND_CONTINUE, reason="Piccolo: " + answer,
            continuation_message=("Piccolo 交付自检。" + REVISIONS[answer] +
                                  "仅据已有证据复核并回复，注明缺口，不再调用工具，不增加授权。"))


class PiccoloPlugin:
    def register(self, api):
        from qwenpaw.__version__ import __version__
        if __version__ != "2.3.1.post1":
            raise ValueError("请先核对 QwenPaw 与扩展版本")
        self.install_hooks(api, json.loads(Path(__file__).with_name("binding.json").read_bytes()))

    def install_hooks(self, api, cfg):

        def factory(ctx, agent_config):
            slot = agent_config.decision_model
            if (agent_config.id == cfg["agent"] == getattr(ctx, "agent_id", None)
                    and slot and slot.provider_id == "typesafe" and slot.model == cfg["model"]):
                return Harness(cfg)
            return None

        async def review(ctx):
            obj = getattr(ctx["agent"], TAG, None)
            if isinstance(obj, Harness) and obj.cfg is cfg:
                return await obj.check_final(ctx)
            return StopHandlerResult(action=StopAction.BYPASS)

        api.register_middleware(factory, priority=90)
        # The default-mode chain at priority zero terminates even on no opinion.
        api.register_agent_stop_handler(review, priority=-1, name="piccolo-final-review")


plugin = PiccoloPlugin()

