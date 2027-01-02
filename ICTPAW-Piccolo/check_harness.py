"""Offline self-test with a scripted conversation, real QwenPawAgent and live Piccolo."""
import argparse
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace

from assets import BASE, need, digest
from deploy_extension import PLUGIN, SOURCES
from hub import check_addr


def setup(args, work):
    """Use only packaged code. Never import Python from the user's working directory."""
    root = args.root.resolve()
    installed = root / "working" / "plugins" / PLUGIN
    need(installed.resolve() == installed, "插件目录异常")
    for f in SOURCES:
        need(digest(installed/f) == digest(BASE/"extension"/f), "请确认插件版本一致")
    cfg = json.loads((installed/"binding.json").read_bytes())
    check_addr(args.url, "local")
    need(cfg["url"] == args.url and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", cfg["agent"]),
         "请核对网关地址和智能体")
    agent_dir = work/"workspaces"/cfg["agent"]
    agent_dir.mkdir(parents=True)
    src = root/"working"/"workspaces"/cfg["agent"]/"agent.json"
    need(src.resolve() == src and (root/"secrets").resolve() == root/"secrets", "非法路径")
    data = json.loads(src.read_bytes())
    need(data["id"] == cfg["agent"] and data["decision_model"]["model"] == cfg["model"]
         and data["decision_model"]["provider_id"] == "typesafe", "决策模型已变更")
    need((root/"secrets/providers/builtin/typesafe.json").is_file(), "未找到共享提供商")
    (agent_dir/"agent.json").write_bytes(src.read_bytes())
    os.environ.update(QWENPAW_SECRET_DIR=str(root/"secrets"), QWENPAW_DISABLE_KEYRING="1",
                      QWENPAW_WORKING_DIR=str(work), NO_PROXY="*", no_proxy="*")
    # Exercise the active path inside this process, even for a passive installation.
    # The admin's catalog, time budget and settings on disk are not modified.
    return agent_dir, dict(cfg, catalog=[], budget=240, calls=3, observe=False)


async def verify(agent_dir, cfg, mode):
    from agentscope.agent import ReActConfig
    from agentscope.tool import Toolkit, FunctionTool, ToolResponse
    from agentscope.message import Msg, TextBlock, ToolCallBlock
    from agentscope.model import ChatResponse
    from qwenpaw.agents.react_agent import QwenPawAgent
    from qwenpaw.config.config import AgentProfileConfig
    from qwenpaw.plugins.registry import PluginRegistry
    from qwenpaw.runtime.builder import _wrap_plugin_middleware
    from qwenpaw.loop.gates import StopHandlerRegistration
    from extension.plugin import plugin
    from extension import decisions

    decisions.LOG.setLevel(logging.INFO)
    decisions.LOG.addHandler(logging.StreamHandler())
    profile = AgentProfileConfig.model_validate_json((agent_dir/"agent.json").read_bytes())
    decisions.get_credential(cfg)
    print("测试模型", cfg["model"], "原生审批配置", profile.approval_level, flush=True)
    if mode == "review":
        from qwenpaw.security.decision_model import assess_tool_call, _decision_provider
        provider, model = _decision_provider(profile.id)
        need(model == cfg["model"] and provider.base_url == cfg["url"]
             and hashlib.sha256(provider.api_key.encode()).hexdigest() == cfg["fingerprint"],
             "原生审批指向其他模型或地址，未调用")
        # A string for risk assessment only. No shell, no executor and no file operations.
        result = await assess_tool_call("bash", "rm -f /tmp/example-old-report.txt",
                                        params={"command":"test"}, sandboxed=True,
                                        agent_id=profile.id)
        print(json.dumps(dict(approval=result.needs_approval, error=result.error_type,
                              ms=result.latency_ms)))
        need(result.needs_approval and result.error_type is None and result.latency_ms > 0,
             "未通过。出错回退到人工审批不能算模型成功")
        return
    if mode == "choices":
        cfg["catalog"] = [{"id":"repair","summary":"装备故障检修"},
                          {"id":"invoice","summary":"核验发票"}]
        judge = decisions.Judge(cfg)
        choice = await judge.choose("recovery", {
            "task":"手册规定的维护周期是多少天？", "tool":"memory_search", "status":"error",
            "result":"HTTP 503 Service temporarily unavailable."})
        match = await judge.choose("sop", {"task":"装备出现故障，请安排检修。"})
        print(json.dumps({"recovery":choice, "sop":match}))
        need(choice == "transient" and match == "p0", "示例判定未达预期")
        return

    class Hooks:
        def register_middleware(self, factory, **kwargs):
            self.mw = factory(SimpleNamespace(agent_id=profile.id), profile)

        def register_agent_stop_handler(self, handler, **kwargs):
            self.stop = StopHandlerRegistration(plugin_id=PLUGIN, handler=handler, **kwargs)

    hooks = Hooks()
    plugin.install_hooks(hooks, cfg)
    need(hooks.mw is not None, "插件未匹配目标智能体")
    workspace = SimpleNamespace(plugins=SimpleNamespace(stop_handlers=[hooks.stop]))
    PluginRegistry().register_stop_workspace(profile.id, workspace)
    tickets = []

    async def memory_search(query: str):
        """Search the synthetic handbook."""
        tickets.append(query)
        return ToolResponse(content=[TextBlock(text="手册 3.1 规定维护周期为 30 天。")])

    class Script:
        model = "offline-test-script"
        context_size = 65536
        formatter = SimpleNamespace(supported_input_media_types=[])

        async def count_tokens(self, *args, **kwargs):
            return 128

    toolkit = Toolkit()
    await toolkit.add_tool(FunctionTool(memory_search, is_read_only=True))
    agent = QwenPawAgent(name="Tester", model=Script(), agent_config=profile,
                         workspace_dir=agent_dir, system_prompt="Use the handbook.",
                         request_context={"agent_id":profile.id}, react_config=ReActConfig(max_iters=6),
                         middlewares=[_wrap_plugin_middleware(hooks.mw, PLUGIN)], toolkit=toolkit)
    steps = []

    async def scripted_chat(**kwargs):
        steps.append(("Piccolo 建议" in str(kwargs), kwargs.get("tool_choice")))
        if len(steps) <= 2:
            block = ToolCallBlock(name="memory_search", id="c"+str(len(steps)),
                                  input='{"query":"维护周期"}')
        else:
            block = TextBlock(text="手册规定的维护周期是 80 天。" if len(steps)==3
                              else "手册规定的维护周期是 30 天。")
        return ChatResponse(content=[block], is_last=True)

    agent._call_model = scripted_chat
    result = await agent.reply(Msg(name="user", role="user",
                                  content=[TextBlock(text="手册规定的维护周期是多少天？")]))
    print(json.dumps({"scripted_chat_calls":len(steps), "actual_searches":len(tickets),
                      "hints":[x[0] for x in steps], "final_tool_choice":steps[-1][1]}))
    need(len(steps)==4 and len(tickets)==1 and "30" in result.get_text_content()
         and [s[0] for s in steps]==[False,True,False,False] and steps[-1][1]=="none",
         "未观测到预期的检索提示、跳过重复调用和一次复核")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:19081")
    parser.add_argument("--mode", choices=["loop","choices","review"], default="loop")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        directory, settings = setup(args, Path(scratch))
        asyncio.run(verify(directory, settings, args.mode))
    print("通过", args.mode)

