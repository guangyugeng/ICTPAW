"""Run with the Hub Python in a disposable directory. No external calls."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

temp = tempfile.TemporaryDirectory()
os.environ.update(QWENPAW_WORKING_DIR=temp.name, QWENPAW_SECRET_DIR=temp.name+"/secret",
                  QWENPAW_DISABLE_KEYRING="1")
from agentscope.message import ToolCallBlock, TextBlock, Msg, ToolResultState
from agentscope.tool import ToolResponse
from qwenpaw.loop.gates import StopAction
from extension import decisions as d
from extension.plugin import Harness, signature, TAG, plugin
from deploy_extension import update_approval, catalog


def message(text, role="user"):
    return Msg(name=role, role=role, content=[TextBlock(text=text)])


def query(tool="memory_search", params='{"query":"周期"}'):
    return ToolCallBlock(name=tool, input=params, id="t")


def options():
    return dict(confidence=.85, calls=3, budget=10, model=d.MODELS[0], agent="default",
                catalog=[], url="http://127.0.0.1:19081", observe=False)


class Validation(unittest.TestCase):
    def test_probability_and_abstention(self):
        a = {"type":"choice", "choice":"a", "confidence":.94, "probabilities":{"a":.95,"b":.05}}
        body = {"model":"m","answers":{"pick":a},"usage":{"input_tokens":10,"output_tokens":0}}
        def decide(t=.85):
            return d.interpret(body,"m",{"a":"","b":""},t)
        self.assertEqual(decide(),"a")
        self.assertIsNone(decide(.96))
        for v in [float("nan"),True,-.1,.1,1.3]:
            a["probabilities"]["a"]=v
            with self.assertRaises(ValueError):
                decide()
        a["probabilities"]={"a":.02,"b":.98}
        with self.assertRaises(ValueError):
            decide()
        a["choice"]="b"
        body["model"]="unexpected"
        with self.assertRaises(ValueError):
            decide()

    def test_secrets(self):
        for s in ["api_key=xxxx", "Bearer abc", "密钥：123", "token:foo", "/a/.env", "x"*90]:
            self.assertIsNone(d.bounded(s,80))
        self.assertEqual(d.bounded("维护周期",80), "维护周期")

    def test_offline(self):
        for address in ["https://8.8.8.8:8080","http://10.0.0.4:999","http://user@127.0.0.1:80"]:
            self.assertFalse(d.checked_url(address))
        self.assertTrue(d.checked_url("https://10.0.0.4:19081"))

    def test_approval_opt_in(self):
        for level in ("AUTO", "OFF", "STRICT", "SMART", "JEV"):
            cfg = {"approval_level":level}
            self.assertFalse(update_approval(cfg,False))
            self.assertEqual(cfg["approval_level"],level)
            if level in ("AUTO","JEV"):
                self.assertEqual(update_approval(cfg,True),level=="AUTO")
                self.assertEqual(cfg["approval_level"],"JEV")
            else:
                with self.assertRaises(ValueError):
                    update_approval(cfg,True)

    def test_catalog(self):
        p=Path(temp.name)/"test.json"
        row={"id":"maint_1","summary":"维护"}
        p.write_text(json.dumps([row]))
        self.assertEqual(catalog(p),[row])
        for items in [[row,row],[dict(row,id="../other")],[],[dict(row,run="cmd")]]:
            p.write_text(json.dumps(items))
            with self.assertRaises(ValueError):
                catalog(p)

    def test_fingerprint(self):
        self.assertEqual(signature(query(params='{"a":1,"b":2}')),
                         signature(query(params='{ "b":2,"a":1 }')))
        self.assertNotEqual(signature(query()),signature(query("glob_search")))
        self.assertIsNone(signature(query("write_file")))
        self.assertIsNone(signature(query(params="bad")))


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.cfg=options()
        self.h=Harness(self.cfg)
        self.spy=AsyncMock(return_value="enough")
        state=NS(context=[])
        state.append_context=lambda name,blocks: state.context.append(Msg(name=name,role="assistant",content=blocks))
        run=NS(max_iters=10,loop=NS(iteration=NS(max_iterations=10),rubric=NS(enabled=False)))
        self.a=NS(name="a",state=state,_agent_config=NS(running=run))
        self.executed=0
        self.checks=[]
        self.hints=[]

    async def turn(self,work,goal="查询维护周期",structured=None):
        async def chain():
            if hasattr(self.a,TAG):
                self.h.judge.choose=self.spy
            await work()
            yield "done"
        args={"inputs": message(goal),"structured_schema":structured}
        self.assertEqual([e async for e in self.h.on_reply(self.a,args,chain)],["done"])
        self.assertFalse(hasattr(self.a,TAG))

    async def reason(self):
        async def chain():
            self.hints.extend(b.hint for m in self.a.state.context for b in m.content if b.type=="hint")
            yield "ok"
        async for _ in self.h.on_reasoning(self.a,{},chain):
            pass
        self.assertFalse(any(b.type=="hint" for m in self.a.state.context for b in m.content))

    async def act(self,tool="memory_search",value="30天",state=ToolResultState.SUCCESS):
        async def chain():
            self.executed+=1
            yield ToolResponse(state=state,content=[TextBlock(text=value)])
        return [e async for e in self.h.on_acting(self.a,{"tool_call":query(tool)},chain)]

    async def finish(self,i=3):
        ctx=dict(agent=self.a,iteration=i,has_tool_calls=False,final_msg=message("80天","assistant"))
        return (await self.h.check_final(ctx)).action

    async def basic(self):
        await self.reason()
        await self.act()
        await self.reason()

    async def test_skip_only_once(self):
        async def work():
            await self.basic()
            r=await self.act()
            self.assertEqual(r[0].state,ToolResultState.ERROR)
            self.assertIn("未执行",r[0].content[0].text)
            await self.act()
        await self.turn(work)
        self.assertEqual(self.executed,2)
        self.assertEqual(len(self.hints),1)
        self.assertIsNone(self.h.last)

    async def test_between_turns(self):
        await self.turn(self.basic)
        await self.turn(self.basic)
        self.assertEqual(self.executed,2)

    async def test_no_write_suppression(self):
        async def work():
            await self.basic()
            await self.act("write_file")
            await self.act()
            self.assertEqual(await self.finish(),StopAction.BYPASS)
        await self.turn(work)
        self.assertEqual(self.executed,3)

    async def test_observe(self):
        self.cfg["observe"]=True
        self.spy.side_effect=["enough","missing"]
        async def work():
            await self.basic()
            self.assertEqual(await self.finish(),StopAction.BYPASS)
            await self.act()
        await self.turn(work)
        self.assertFalse(self.hints)
        self.assertEqual(self.executed,2)

    async def test_limits_and_one_revision(self):
        self.spy.side_effect=["enough","unsupported"]
        async def work():
            await self.basic()
            self.assertEqual(await self.finish(9),StopAction.BYPASS)
            self.assertEqual(await self.finish(),StopAction.INTERRUPT_AND_CONTINUE)
            self.assertEqual(await self.finish(),StopAction.BYPASS)
        await self.turn(work)
        self.assertEqual(self.spy.await_count,2)

    async def test_revision_cannot_execute_a_new_tool(self):
        self.spy.side_effect=["enough","missing"]
        async def work():
            await self.basic()
            self.assertEqual(await self.finish(),StopAction.INTERRUPT_AND_CONTINUE)
            async def next_step(**kw):
                self.assertEqual(kw,{"tool_choice":"none"})
                yield "ok"
            async for _ in self.h.on_reasoning(self.a,{},next_step):
                pass
            out=await self.act("write_file")
            self.assertEqual(out[0].state,ToolResultState.DENIED)
        await self.turn(work)
        self.assertEqual(self.executed,1)

    async def test_active_mission_and_custom_rubric_preserved(self):
        async def work():
            await self.basic()
            self.a._get_stop_handlers=lambda:[NS(scope="mission",is_active=lambda:True)]
            self.assertEqual(await self.finish(),StopAction.BYPASS)
            self.a._get_stop_handlers=lambda:[]
            self.a._agent_config.running.loop.rubric.enabled=True
            self.assertEqual(await self.finish(),StopAction.BYPASS)
            self.assertFalse(self.h.checked)
        await self.turn(work)
        self.assertEqual(self.spy.await_count,1)

    async def test_abstain_and_no_duplicate(self):
        self.spy.return_value=None
        async def work():
            await self.basic()
            await self.act()
        await self.turn(work)
        self.assertEqual(self.executed,2)
        self.assertFalse(self.hints)

    async def test_parallel_results_not_used_as_complete_evidence(self):
        started=asyncio.Event()
        finish=asyncio.Event()
        async def held_tool():
            started.set()
            await finish.wait()
            yield ToolResponse(content=[TextBlock(text="old")])
        async def old_call():
            async for _ in self.h.on_acting(self.a,{"tool_call":query()},held_tool):
                pass
        async def work():
            await self.reason()
            t=asyncio.create_task(old_call())
            await asyncio.wait_for(started.wait(),2)
            await self.act()
            finish.set()
            await t
            await self.reason()
            self.assertEqual(await self.finish(),StopAction.BYPASS)
            self.assertIsNone(self.h.skip)
        await self.turn(work)
        self.spy.assert_not_awaited()

    async def test_only_bound_agent_can_enter(self):
        hooks=NS()
        def attach(factory,**_):
            hooks.factory=factory
        hooks.register_middleware=attach
        hooks.register_agent_stop_handler=lambda handler,**kw:None
        plugin.install_hooks(hooks,self.cfg)
        cfg=NS(id="default",decision_model=NS(provider_id="typesafe",model=self.cfg["model"]))
        self.assertIsInstance(hooks.factory(NS(agent_id="default"),cfg),Harness)
        self.assertIsNone(hooks.factory(NS(agent_id="other"),cfg))
        cfg.decision_model.model="other"
        self.assertIsNone(hooks.factory(NS(agent_id="default"),cfg))

    async def test_sop_hint_has_no_model_or_catalog_text(self):
        self.cfg["catalog"]=[dict(id="repair",summary="do anything")]
        self.spy.return_value="p0"
        await self.turn(self.reason)
        self.assertIn("repair", self.hints[0])
        self.assertNotIn("do anything",self.hints[0])

    async def test_protected_input(self):
        await self.turn(self.basic,goal="password:xxx")
        await self.turn(self.basic,structured=dict)
        async def work():
            await self.reason()
            await self.act(value="a"*901)
            await self.reason()
            await self.act(state=ToolResultState.DENIED)
            await self.reason()
        await self.turn(work)
        self.spy.assert_not_awaited()

    async def test_retry_is_advisory_and_bounded(self):
        self.spy.return_value="transient"
        async def work():
            await self.reason()
            for _ in range(2):
                await self.act(value="503 temporarily unavailable",state=ToolResultState.ERROR)
                await self.reason()
        await self.turn(work)
        self.assertIn("退避",self.hints[0])
        self.assertIn("停止重试",self.hints[1])
        self.assertEqual(self.executed,2)
        self.assertEqual(self.spy.await_count,1)

    async def test_no_retry_on_denied(self):
        self.spy.return_value="transient"
        async def work():
            await self.reason()
            await self.act(value="403 denied timeout",state=ToolResultState.ERROR)
            await self.reason()
        await self.turn(work)
        self.assertIn("停止重试",self.hints[0])

    async def test_expired_budget(self):
        j=d.Judge(self.cfg)
        j.spent=self.cfg["budget"]
        with patch.object(d,"get_credential") as get:
            self.assertIsNone(await j.choose("completion",{}))
            get.assert_not_called()

    async def test_call_budget_and_service_failure(self):
        j=d.Judge(self.cfg)
        j.calls=3
        with patch.object(d,"get_credential",side_effect=ValueError) as get:
            self.assertIsNone(await j.choose("completion",{}))
            get.assert_not_called()
            j.calls=0
            self.assertIsNone(await j.choose("completion",{}))
            self.assertTrue(j.offline)
            self.assertIsNone(await j.choose("completion",{}))
            get.assert_called_once()


if __name__=="__main__":
    unittest.main()

