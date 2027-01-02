"""Send a synthetic, authenticated decision from a configured Runtime's provider."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
from assets import MODELS, need


async def compact(engine, options):
    from reme.components.as_decision_model import AgentScopeAsDecisionModel
    from reme.schema.compaction import CompactionResult
    from reme.steps.compaction import CompactContextStep
    model = AgentScopeAsDecisionModel()
    model.model = engine
    goal = 'Compute 5 + 6. The earlier weather task is complete and irrelevant.'
    old = 'A completed weather report. Old temperatures are obsolete. ' * 9
    def msg(role, text):
        return {'role':role, 'content':[{'type':'text','text':text}]}
    messages = [msg('user','Read weather.'), {'role':'assistant','content':[
        {'id':'call1','type':'tool_call','name':'read_file','input':'{}','state':'finished'},
        {'id':'call1','type':'tool_result','name':'read_file','output':old,'state':'success'}]}]
    messages += [msg('assistant','Done.') for _ in range(6)] + [msg('user',goal)]
    refs = {'call1':'test-weather-archive'}
    try:
        reply = await CompactContextStep(as_decision_model=model)(
            messages=messages, source_refs=refs, goal=goal, eligible_tool_names=['read_file'],
            options=options.model_dump(exclude={'enabled'}))
        need(reply.success, 'ReMe 执行失败')
        result = CompactionResult.model_validate(reply.answer)
        d = result.decisions[0]
        output = result.messages[1]['content'][1]['output']
        print(json.dumps({'action':d.action, 'reason':d.reason, 'probability':d.probability,
              'old_chars':len(old), 'new_chars':len(output), 'has_ref':refs['call1'] in output}))
        need(d.probability is not None and result.messages[-1] == messages[-1] and
             messages[1]['content'][1]['output'] == old, '未获得有效评分或当前任务被改变')
        if d.action == 'preview':
            need(len(output) < len(old) and refs['call1'] in output, '预览缺少引用或没有缩短')
    finally:
        await model.close()


async def check(agent, expected, compaction):
    from agentscope.classifier import BinaryQuestion, ChoiceQuestion
    from qwenpaw.config.config import AgentProfileConfig
    from qwenpaw.providers.provider_manager import ProviderManager
    from qwenpaw.agents.model_factory import create_decision_model_async
    from hub import check_addr
    config = AgentProfileConfig.model_validate_json(agent.read_bytes())
    opts = config.running.light_context_config
    need(opts.context_compact_config.enabled and opts.decision_compact_config.enabled, '压缩未启用')
    slot = config.decision_model
    need(slot and slot.provider_id == 'typesafe' and slot.model in MODELS, '未选择共享 Piccolo')
    provider = ProviderManager.get_instance().get_provider(slot.provider_id)
    need(provider.enabled and provider.api_key.startswith('pc_') and provider.base_url == expected,
         '决策提供商未指向预期的内网网关')
    check_addr(expected, 'local')
    models = await provider.fetch_models(timeout=8)
    need(slot.model in [m.id for m in models], '网关未提供指定模型')
    engine = await create_decision_model_async(config)
    try:
        if compaction:
            return await compact(engine, opts.decision_compact_config)
        reply = await engine(state='User requests the sum of two amounts, 28 and 39. Both values are needed.',
                             questions={
                                'retain': BinaryQuestion(instructions='Are the amounts needed to answer the task?'),
                                'action': ChoiceQuestion(instructions='Choose the appropriate next step.',
                                                         criteria={'sum':'Add both amounts', 'ignore':'Discard both values'})})
        choice = reply.content['action'].choice
        score = reply.content['retain'].probability
        print(json.dumps({'model': reply.model, 'action':choice, 'retain':score,
                          'input_tokens':reply.usage.input_tokens, 'output_tokens':reply.usage.output_tokens}))
        need(reply.model == slot.model and choice == 'sum' and score >= 0.5 and
             reply.usage.input_tokens > 0 and reply.usage.output_tokens == 0, '样例未通过')
    finally:
        await engine.client.aclose()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True, help='含 working 和 secrets 的指定 Runtime 目录')
    p.add_argument('--compact', action='store_true', help='运行 ReMe 合成压缩测试')
    p.add_argument('--agent', default='default')
    p.add_argument('--url', default='http://127.0.0.1:19081')
    a = p.parse_args()
    root = a.root.resolve()
    agent = root / 'working' / 'workspaces' / a.agent / 'agent.json'
    need(agent.is_file() and agent.resolve().parent.parent == root / 'working' / 'workspaces',
         '请指定该 Runtime 的智能体')
    need((root/'secrets/providers/builtin/typesafe.json').is_file(), '尚未绑定共享服务')
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(QWENPAW_SECRET_DIR=str(root / 'secrets'), QWENPAW_DISABLE_KEYRING='1',
                          QWENPAW_WORKING_DIR=tmp, NO_PROXY='*', no_proxy='*')
        asyncio.run(check(agent, a.url, a.compact))
