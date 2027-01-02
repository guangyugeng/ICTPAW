"""No weights, internet, chat models or production accounts required."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

import httpx
import zstandard

import hub
from assets import DEFAULT
import serve


class Configuration(unittest.TestCase):
    def setUp(self):
        self.before = hub.encoded({'id': 'default','active_model':{'provider_id':'intranet','model':'chat'},
                                   'running':{'light_context_config':{'decision_compact_config':{
                                       'drop_threshold':.07, 'max_state_tokens':800}}},
                                   'security':{'approval':'manual'}})
        self.after = hub.settings(self.before, DEFAULT, True)

    def test_chat_policy_unchanged(self):
        old, new = map(json.loads, (self.before, self.after))
        for k in ['active_model', 'security']:
            self.assertEqual(old[k], new[k])
        opts = new['running']['light_context_config']['decision_compact_config']
        self.assertEqual((opts['drop_threshold'],opts['max_state_tokens'],opts['max_concurrency']),(.07,800,1))
        self.assertEqual(opts['total_timeout_seconds'],120)

    def test_preserve_unrelated_change(self):
        now = json.loads(self.after)
        now['channels'] = ['new']
        restored = json.loads(hub.restore(self.before,self.after,hub.encoded(now)))
        self.assertEqual(restored, dict(json.loads(self.before),channels=['new']))

    def test_restore_conflict(self):
        new = json.loads(self.after)
        new['decision_model']['model'] = 'other'
        with self.assertRaises(ValueError):
            hub.restore(self.before,self.after,hub.encoded(new))

    def test_preexisting_model(self):
        with self.assertRaises(ValueError):
            hub.settings(self.after, DEFAULT)

    def test_local_paths(self):
        hub.check_addr('http://127.0.0.1:19081','local')
        hub.check_addr('https://10.10.1.8:19081','docker')
        for url in ['http://127.0.0.1:19081','https://8.8.8.8:19081','http://10.10.1.8:19081',
                    'https://10.10.1.8:19081/v1','https://api.typesafe.ai']:
            with self.assertRaises(ValueError):
                hub.check_addr(url,'docker')


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state=Path(folder.name)
        (self.state/'clients').mkdir()
        self.a,self.b=self.grant('a'),self.grant('b')
        self.running=asyncio.Event()
        self.done=asyncio.Event()
        self.calls=[]
        self.bad=False
        self.app=serve.application(self.state,DEFAULT,None,None,None)
        self.app.state.backend=self
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://test')
        self.addAsyncCleanup(self.client.aclose)

    def grant(self,c):
        token='pc_'+c*32+'.'+c*43
        (self.state/'clients'/(c*32)).write_text(sha256(token.encode()).hexdigest())
        return {'Authorization':'Bearer '+token}

    async def post(self,path,json):
        self.calls.append(json['state'])
        self.running.set()
        await self.done.wait()
        key=next(iter(json['questions']))
        return httpx.Response(200,json={'model':DEFAULT,'answers':{key:{'type':'noul','noul':2 if self.bad else .5}},
                                    'usage':{'input_tokens':12,'output_tokens':0}})

    async def send(self,auth,tag='a',model=DEFAULT):
        body={'state':tag,'model':model,'questions':{tag:{'type':'noul','instructions':'Needed?'}}}
        return await self.client.post('/v1/systemone',headers=auth,json=body)

    async def test_auth(self):
        for auth in ({},{'Authorization':'Bearer invalid'}):
            self.assertEqual((await self.send(auth)).status_code,401)
        self.assertFalse(self.calls)

    async def test_no_chat_route(self):
        self.assertEqual((await self.client.post('/v1/chat/completions', headers=self.a)).status_code,404)
        self.assertEqual((await self.send(self.a, model='jev-latest')).status_code,400)
        self.assertFalse(self.calls)

    async def test_queue_and_isolation(self):
        a=asyncio.create_task(self.send(self.a))
        await asyncio.wait_for(self.running.wait(),1)
        b=asyncio.create_task(self.send(self.b,'b'))
        await asyncio.sleep(.01)
        self.assertEqual((await self.send(self.a)).status_code,429)
        self.assertEqual(self.calls,['a'])
        self.done.set()
        ra, rb=await asyncio.gather(a,b)
        self.assertEqual(list(ra.json()['answers']),['a'])
        self.assertEqual(list(rb.json()['answers']),['b'])
        self.assertEqual(self.calls,['a','b'])

    async def test_revoke_during_request(self):
        a=asyncio.create_task(self.send(self.a))
        await asyncio.wait_for(self.running.wait(),1)
        (self.state/'clients'/('a'*32)).unlink()
        self.done.set()
        self.assertEqual((await a).status_code,401)
        self.assertEqual((await self.send(self.b,'b')).status_code,200)

    async def test_bad_probability(self):
        self.bad=True
        self.done.set()
        self.assertEqual((await self.send(self.a)).status_code,502)

    async def test_bounded_zstd(self):
        self.done.set()
        h=dict(self.a, **{'Content-Encoding':'zstd'})
        z=zstandard.ZstdCompressor()
        body={'model':DEFAULT,'state':'test','questions':{'a':{'type':'noul','instructions':'Needed?'}}}
        r=await self.client.post('/v1/systemone',headers=h,content=z.compress(json.dumps(body).encode()))
        self.assertEqual(r.status_code,200)
        r=await self.client.post('/v1/systemone',headers=h,content=z.compress(b'x' * (serve.LIMIT + 1)))
        self.assertEqual(r.status_code,400)
        self.assertEqual(len(self.calls),1)


if __name__=='__main__':
    unittest.main()
