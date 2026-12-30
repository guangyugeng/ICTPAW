"""Compile linear Make Skill Batch actions into native AgentScope milestones."""

import json
import re
from dataclasses import dataclass

from agentscope.event import CustomEvent
from agentscope.message import TextBlock, ToolResultState
from agentscope.sop import (
    SOP,
    SOPEngine,
    SOPPhase,
    SOPRunState,
    SOPStepBase,
    VerificationResult,
)
from agentscope.tool import ToolChunk

from qwenpaw.agents.tools.run_tool_batch import (
    _resolve_args,
    resolve_step_refs,
    run_tool_batch,
)
if __package__ == "extensions.sopkit":
    from extensions.sopkit.tools import transform
else:
    from ..agents.tools.sop_data import transform
from qwenpaw.config.context import current_agent_state, current_toolkit

# Replay-safe closed set. No host files, dynamic imports, network or credentials.
FIELDS = {
    "read_file": {"file_path"},
    "write_file": {"file_path", "content"},
    "sop_reconcile": {"released", "scheduled"},
    "sop_report": {"missing"},
    "sop_filter": {"rows", "field", "equals"},
}
REF = re.compile(r"\$\{(args|steps)\.([a-zA-Z0-9_.-]+)\}")
FILE = re.compile(r"[\w-][\w.-]{0,119}")
START = "$" + "{"


def compact(obj):
    return json.dumps(
        obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False
    )


def check_size(obj, limit=65536):
    if len(compact(obj).encode()) > limit:
        raise ValueError("数据超出本地流程容量限制")


def bindings(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from bindings(v)
    elif isinstance(value, list):
        for v in value:
            yield from bindings(v)
    elif isinstance(value, str):
        if START in REF.sub("", value):
            raise ValueError("只接受 args 和已完成步骤的引用")
        yield from REF.findall(value)


def validate(batch):
    check_size(batch)
    if isinstance(batch, list):
        batch = {"actions": batch}
    if not isinstance(batch, dict) or set(batch) != {"actions"}:
        raise ValueError("Batch 顶层必须只有 actions")
    actions = batch["actions"]
    if not isinstance(actions, list) or not 1 <= len(actions) <= 50:
        raise ValueError("每个流程须包含 1 至 50 个动作")
    params = set()
    for i, a in enumerate(actions):
        if not isinstance(a, dict) or set(a) != {"tool_name", "arguments"}:
            raise ValueError(
                f"第 {i + 1} 步需要 tool_name 和 arguments，暂不接受额外控制字段"
            )
        name = a["tool_name"]
        if not isinstance(name, str) or name not in FIELDS:
            raise ValueError(f"第 {i + 1} 步未授权此工具，仅支持本地白名单")
        if not isinstance(a["arguments"], dict) or set(a["arguments"]) != FIELDS[name]:
            raise ValueError(f"{name} 参数必须为 {', '.join(sorted(FIELDS[name]))}")
        refs = list(bindings(a["arguments"]))
        if len(refs) > 32:
            raise ValueError("单个动作最多引用 32 个值")
        for kind, key in refs:
            if len(key) > 128 or any(
                not x or x in ("__proto__", "prototype", "constructor")
                for x in key.split(".")
            ):
                raise ValueError("无效的参数路径")
            if kind == "args":
                params.add(key)
            else:
                num = key.split(".")[0]
                if not num.isdigit() or int(num) >= i:
                    raise ValueError(f"第 {i + 1} 步引用了尚未完成的步骤")
    if any(
        ".".join(key.split(".")[:i]) in params
        for key in params
        for i in range(1, len(key.split(".")))
    ):
        raise ValueError("参数不能同时作为对象和标量使用")
    return actions, sorted(params)


def preflight(actions, args, files):
    check_size([args, files])
    if any(not FILE.fullmatch(k) for k in files):
        raise ValueError("文件名只能使用不含路径的普通文件名")
    if START in compact(args):
        raise ValueError("参数不能包含 Batch 表达式")
    for item in actions:
        _resolve_args(item["arguments"], args)


def local_call(name, kwargs, files):
    if name in ("read_file", "write_file"):
        path = kwargs["file_path"]
        if not isinstance(path, str) or not FILE.fullmatch(path):
            raise ValueError("只允许本次运行附件的文件名")
        if name == "read_file":
            if path not in files:
                raise ValueError("缺少输入附件")
            return {"text": files[path]}
        body = kwargs["content"]
        return {
            "file_path": path,
            "content": body if isinstance(body, str) else compact(body),
        }
    return transform(name, kwargs)


@dataclass
class Scope:
    owner: str
    files: dict


class LocalTools:
    """Request-scoped QwenPaw batch adapter for isolated data transformations."""

    async def call_tool(self, call, state):
        result = local_call(call.name, json.loads(call.input), state.files)
        check_size(result)
        yield ToolChunk(
            state=ToolResultState.SUCCESS, content=[TextBlock(text=compact(result))]
        )


async def invoke(action, index, prior, args, scope):
    kwargs = resolve_step_refs(_resolve_args(action["arguments"], args), prior)
    check_size(kwargs)
    if START in compact(kwargs):
        raise ValueError("不允许嵌套替换表达式")
    tk = current_toolkit.set(LocalTools())
    st = current_agent_state.set(scope)
    try:
        chunk = await run_tool_batch(
            actions=[dict(tool_name=action["tool_name"], arguments=kwargs)],
            stop_on_error=True,
            maxstep=1,
        )
        body = json.loads(chunk.content[0].text)
        results = body.get("results", [])
        if (
            body.get("ok") is not True
            or len(results) != 1
            or results[0].get("ok") is not True
        ):
            raise ValueError("动作执行失败，请检查参数类型和输入附件")
        return dict(results[0], step=index)
    finally:
        current_toolkit.reset(tk)
        current_agent_state.reset(st)


class BatchStep(SOPStepBase):
    def __init__(self, index, action, run):
        super().__init__(
            f"{index + 1} · {action['tool_name']}",
            "运行已审核的本地动作",
            max_attempts=1,
        )
        self.index, self.action, self.run = index, action, run

    async def reply_stream(self, inputs, state):
        state.phase = SOPPhase.RUNNING
        prior = self.run["results"]
        if len(prior) != self.index:
            raise ValueError("检查点与动作序号不匹配")
        files = dict(self.run["files"])
        for row in prior:
            if row["tool_name"] == "write_file":
                files[row["file_path"]] = row["content"]
        result = await invoke(
            self.action,
            self.index,
            prior,
            self.run["args"],
            Scope(self.run["owner"], files),
        )
        check_size(prior + [result], 524288)
        prior.append(result)
        state.submission = [TextBlock(text=f"results[{self.index}]")]
        state.verifications.append(VerificationResult(passed=True, verifier="batch"))
        state.phase = SOPPhase.COMPLETED
        yield CustomEvent(name="SOP_BATCH_RESULT", value={"index": self.index})


class HumanReview(SOPStepBase):
    def __init__(self, index, verdict):
        super().__init__(
            f"验收第 {index + 1} 步", "由另一位 Hub 管理员审阅输出", max_attempts=1
        )
        self.verdict = verdict

    async def reply_stream(self, inputs, state):
        if self.verdict is None:
            state.phase = SOPPhase.AWAITING
        else:
            state.verifications.append(self.verdict)
            state.phase = SOPPhase.COMPLETED if self.verdict.passed else SOPPhase.FAILED
            state.submission = [
                TextBlock(text="approved" if self.verdict.passed else "rejected")
            ]
        yield CustomEvent(name="SOP_REVIEW", value={"phase": state.phase.value})


async def milestone(run, version, verdict=None):
    """Run exactly one milestone per database commit, including human review."""
    checkpoints = run["state"]
    saved = SOPRunState.model_validate(checkpoints) if checkpoints else SOPRunState()
    steps = []
    for i, action in enumerate(version["actions"]):
        steps.append(BatchStep(i, action, run))
        if i + 1 in version["gates"]:
            steps.append(HumanReview(i, verdict))
    engine = SOPEngine(SOP(version["name"], steps), state=saved)
    native = engine.reply_stream()
    try:
        async for event in native:
            if getattr(event, "name", None) == "SOP_STEP_ENDED":
                break
    finally:
        await native.aclose()
    run["state"] = engine.state.model_dump(mode="json")
    run["status"] = {
        SOPPhase.COMPLETED: "completed",
        SOPPhase.FAILED: "rejected",
        SOPPhase.AWAITING: "awaiting",
    }.get(engine.phase, "paused")
    run["error"] = ""
    run["next"] = next(
        (
            s.subject
            for s, record in zip(steps, engine.state.steps)
            if record.phase != SOPPhase.COMPLETED
        ),
        "",
    )
