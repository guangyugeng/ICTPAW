"""Post-install smoke test of both native compatibility fixes using synthetic inputs."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace


async def smoke(root):
    from agentscope.state import AgentState
    from qwenpaw.runtime.builder import AgentBuilder
    from qwenpaw.app.agent_context import set_current_agent_id
    from qwenpaw.agents.tools.agent_management import chat_with_agent

    name = "hub-evo-01020304050607"
    marker = "交接记录缺签名→待复核"
    folder = root / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 交接记录\n---\n\n{marker}\n"
    )
    (root / "skill.json").write_text(json.dumps({
        "skills": {name: {"enabled": True, "preload": True}}
    }))
    agent = AgentBuilder()
    config = SimpleNamespace(coding_mode=SimpleNamespace(enabled=False))
    for active in (True, False):
        ctx = SimpleNamespace(extras={})
        tools = await agent.build_toolkit(
            config, workspace_dir=str(root), effective_skills=[name] if active else [], ctx=ctx
        )
        loaded = [s.name for s in ctx.extras["preloaded_skills"]]
        assert loaded == ([name] if active else []), loaded
        result = await tools.builtin_skill_viewer.tool.call(name, AgentState())
        text = str(result.content)
        assert (marker in text) == active, text
        assert ("SkillNotFoundError" in text) != active, text
    print("PASS native Skill lookup when live and absence when not effective")
    set_current_agent_id("test-local-operator")
    result = await chat_with_agent("test-local-operator", "test-local")
    assert "自身" in str(result.content)
    print("PASS synchronous self-delegation stopped by native tool")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(HOME=folder, QWENPAW_WORKING_DIR=folder,
                          QWENPAW_SECRET_DIR=folder + "/secrets",
                          QWENPAW_TELEMETRY_DISABLED="true")
        asyncio.run(smoke(Path(folder) / "workspaces" / "default"))
