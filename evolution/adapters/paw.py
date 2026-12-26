"""Use QwenPaw's own Batch runner and Make Skill scripts. No live workspace."""

import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import ToolChunk
from qwenpaw.agents.tools.run_tool_batch import run_tool_batch
from qwenpaw.config.context import current_agent_state, current_toolkit

ROLE = "paw"
TOOLS = {
    "identity": lambda x: x,
    "trim": str.strip,
    "upper": str.upper,
    "lower": str.lower,
    "normalize": lambda x: x.strip().upper(),
    "label": lambda x: "[" + x + "]",
    "collapse": lambda x: " ".join(x.split()),
    "unique": lambda x: "\n".join(dict.fromkeys(x.splitlines())),
    "sort": lambda x: "\n".join(sorted(x.splitlines())),
    "compact_json": lambda x: json.dumps(
        json.loads(x), ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ),
}


class PureTools:
    async def call_tool(self, call, state):
        args = json.loads(call.input)
        if (
            set(args) != {"value"}
            or not isinstance(args["value"], str)
            or not call.name.startswith("hub_")
        ):
            raise ValueError("Invalid arguments")
        value = TOOLS[call.name[4:]](args["value"])
        yield ToolChunk(
            state=ToolResultState.SUCCESS,
            content=[TextBlock(text=json.dumps({"value": value}, ensure_ascii=False))],
        )


async def invoke(tool, value):
    if (
        tool not in TOOLS
        or not isinstance(value, str)
        or len(value) > 8192
        or "${" in value
    ):
        raise ValueError("Unsupported action or input")
    tok = current_toolkit.set(PureTools())
    owner = current_agent_state.set({"scope": "hub-evolution"})
    try:
        chunk = await run_tool_batch(
            actions=[{"tool_name": "hub_" + tool, "arguments": {"value": value}}],
            stop_on_error=True,
            maxstep=1,
        )
        data = json.loads(chunk.content[0].text)
        rows = data["results"]
        if (
            data["ok"] is not True
            or len(rows) != 1
            or rows[0]["ok"] is not True
            or rows[0]["tool_name"] != "hub_" + tool
        ):
            raise ValueError("Batch did not complete")
        return {"value": rows[0]["value"]}
    finally:
        current_agent_state.reset(owner)
        current_toolkit.reset(tok)


async def build_skill(name, prompt, steps):
    if not re.fullmatch("[a-z][a-z0-9-]{1,47}", name) or any(
        t not in TOOLS and t != "model" for t in steps
    ):
        raise ValueError("Bad skill")
    scripts = (
        Path(importlib.util.find_spec("qwenpaw").origin).parent
        / "agents/skills/make-skill-zh/scripts"
    )
    with tempfile.TemporaryDirectory() as tmp:
        space = Path(tmp) / "workspaces/default"
        space.mkdir(parents=True)
        env = dict(
            os.environ,
            PATH=str(Path(sys.executable).parent) + ":/usr/bin:/bin",
            QWENPAW_RUNTIME_INTERNAL_TOKEN=secrets.token_hex(24),
            QWENPAW_WORKING_DIR=tmp,
            QWENPAW_SECRET_DIR=tmp + "/.secret",
        )

        def call(stage, **payload):
            p = subprocess.run(
                [sys.executable, str(scripts / (stage + ".py"))],
                input=json.dumps(dict(workspace=str(space), **payload)),
                text=True,
                capture_output=True,
                env=env,
                timeout=int(os.getenv("EVO_SKILL_TIMEOUT", "180")),
            )
            if p.returncode:
                if os.environ.get("BRIDGE_DEBUG") == "1":
                    print(p.stdout, p.stderr, file=sys.stderr)
                raise ValueError("Make Skill " + stage)
            result = json.loads(p.stdout)
            if result["ok"] is not True:
                raise ValueError(stage)
            return result

        batch_path = "scripts/evolution.batch.json"
        plan = call(
            "create_plan",
            plan=dict(
                revision=1,
                focus="文本处理",
                name=name,
                goal="按已评测的工具顺序处理文本",
                type="workflow",
                batch=True,
                steps=list(steps),
                package=["SKILL.md", batch_path],
            ),
        )
        draft = call("init_draft", plan_id=plan["plan_id"])
        root = Path(draft["skill_dir"])
        actions = []
        for i, tool in enumerate(steps):
            args = {
                "value": "${args.value}" if i == 0 else "${steps.%d.value}" % (i - 1)
            }
            if tool == "model":
                args["prompt"] = prompt
            actions.append({"tool_name": "hub_" + tool, "arguments": args})
        files = {
            "SKILL.md": f"---\nname: {name}\ndescription: 通过 Hub 自进化中心处理文本，只在其受管工具集运行。\n---\n\n输入 value 为文本。使用 {batch_path}。工具不可用时停止，禁止调用 shell。\n\n{prompt}\n",
            batch_path: json.dumps({"actions": actions}, ensure_ascii=False, indent=2),
        }
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        valid = call("validate_skill", draft_id=draft["draft_id"])
        call(
            "publish_skill", draft_id=draft["draft_id"], expected_digest=valid["digest"]
        )
        return dict(files=files, digest=valid["digest"], scope="isolated")


async def batch(actions, value):
    if (
        not isinstance(actions, list)
        or not 1 <= len(actions) <= 12
        or not isinstance(value, str)
        or "${" in value
    ):
        raise ValueError("Invalid batch")
    for i, action in enumerate(actions):
        name = action["tool_name"]
        ref = "${args.value}" if i == 0 else "${steps.%d.value}" % (i - 1)
        if (
            not name.startswith("hub_")
            or name[4:] not in TOOLS
            or action != {"tool_name": name, "arguments": {"value": ref}}
        ):
            raise ValueError("Untrusted Batch action")
    tok = current_toolkit.set(PureTools())
    owner = current_agent_state.set({"scope": "hub-evolution"})
    try:
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "evolution.batch.json"
            source.write_text(json.dumps({"actions": actions}, ensure_ascii=False))
            chunk = await run_tool_batch(
                file_path=str(source),
                args={"value": value},
                maxstep=len(actions),
                stop_on_error=True,
            )
        data = json.loads(chunk.content[0].text)
        if (
            not data.get("ok")
            or len(data["results"]) != len(actions)
            or not all(row.get("ok") for row in data["results"])
        ):
            if os.environ.get("BRIDGE_DEBUG") == "1":
                print(data.get("error"), file=sys.stderr)
            raise ValueError("Multi-action Batch failed")
        return {"value": data["results"][-1]["value"]}
    finally:
        current_agent_state.reset(owner)
        current_toolkit.reset(tok)


METHODS = {"invoke": invoke, "build_skill": build_skill, "batch": batch}
