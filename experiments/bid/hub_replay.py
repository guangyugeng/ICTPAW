"""Exercise the unmodified R1 Hub in-process using temporary users and a real Batch."""
import os, asyncio, json, secrets, tempfile, shutil, httpx, hashlib
from pathlib import Path
from types import SimpleNamespace
from importlib.metadata import version
BASE=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf8')
async def run(tmp,boundary):
    from qwenpaw.app._app import app as runtime
    from qwenpaw.hub.control_app import create_hub_app
    from qwenpaw.hub.models import RuntimeState
    from agentscope.sop import SOPRunState
    workspace=tmp/'work/workspaces/default'
    skill=workspace/'skills/office-bid'
    shutil.copytree(BASE/'office-bid',skill)
    save(workspace/'skill.json',{'skills':{'office-bid':{'enabled':True}}})
    transport=httpx.ASGITransport(app=runtime)
    app=create_hub_app(root_dir=tmp/'hub',proxy_transport=transport)
    auth=app.state.auth_service
    reviewer=auth.initialize_admin('reviewer',secrets.token_urlsafe(20))
    user=auth.create_user(username='staff',password=secrets.token_urlsafe(20))
    record=SimpleNamespace(owner_user_id=user.user_id,metadata={'hub_default':True},host='127.0.0.1',state=RuntimeState.RUNNING,port=8901,tenant_id='demo',runtime_id='test')
    # Only discovery and credential retrieval for the local test runtime are wired.
    app.state.sop.service.list=lambda uid=None:[record]
    app.state.sop.vault.get_runtime_secret=lambda **kw:boundary
    async def req(who,path='',body=None,code=200):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as c:
            kwargs={'headers':{'Authorization':'Bearer '+auth.create_token(who)}}
            url='/api/hub/sop'+path
            res=await c.get(url,**kwargs) if body is None else await c.post(url,json=body,**kwargs)
            assert res.status_code==code,(path,res.status_code,res.text[:260])
            return res.json()
    first=await req(user,'/sync',{})
    assert len(first['created'])==1 and not first['errors'],first
    assert not (await req(user,'/sync',{}))['created']
    v=(await req(user))['versions'][0]
    path='/versions/'+v['id']
    await req(user,path,dict(action='submit',rev=1,gates=[4]))
    await req(user,path,dict(action='approve',rev=2),403)
    await req(reviewer,path,dict(action='approve',rev=2))
    digest=hashlib.sha256((skill/'scripts/triage.batch.json').read_bytes()).hexdigest()
    info={'qwenpaw':version('qwenpaw'),'agentscope':version('agentscope'),'sync_created':1,'repeat_sync_created':0,'template_digest':digest,'gate_after_step':4,'author_cannot_approve':True,'temporary_accounts':True,'runs':[]}
    for zone,reject in [('east',False),('west',True),('west',False)]:
        out=BASE/'results'/zone
        case=read(out/'hub-input.json')
        post=dict(rev=3,request='exercise-'+zone+('-reject' if reject else '-release'),**case)
        r=await req(user,path+'/runs',post)
        assert (await req(user,path+'/runs',post))['id']==r['id']
        rp='/runs/'+r['id']
        w=await req(user,rp,{'action':'continue','rev':1})
        assert w['status']=='awaiting' and SOPRunState.model_validate(w['state']).phase.value=='awaiting'
        assert len(w['results'])==4 and all(x['tool_name']!='write_file' for x in w['results'])
        await req(user,rp,dict(action='approve',rev=w['rev']),403)
        verified=await req(reviewer,rp,dict(action='reject' if reject else 'approve',rev=w['rev'],note='模拟退回，补核金额' if reject else '合成样本演练，已核对证据'))
        if reject:
            assert verified['status']=='rejected'
            await req(user,rp,dict(action='continue',rev=verified['rev']),409)
            info['runs'].append(dict(zone=zone,status='rejected',steps=4,files=0))
            print('PASS rejected run cannot export or resume',zone)
            continue
        done=await req(user,rp,dict(action='continue',rev=verified['rev']))
        assert done['status']=='completed' and len(done['results'])==8
        details=[]
        outputs=out/'hub';outputs.mkdir(exist_ok=True)
        for step in done['results'][4:]:
            assert step['tool_name']=='write_file'
            f=step['file_path'];body=step['content']
            assert f in ('技术偏离.json','待补证.json','金额差异.json','复核摘要.txt')
            if f.endswith('.json'):
                status={'技术偏离.json':'偏离','待补证.json':'待补证','金额差异.json':'金额差异'}[f]
                expected=[a for a in case['args']['rows'] if a['状态']==status]
                assert json.loads(body)==expected
                details.append(len(expected))
            else:assert body==case['files']['复核说明.txt']
            (outputs/f).write_text(body,encoding='utf8')
        info['runs'].append(dict(zone=zone,status=done['status'],steps=[s['tool_name'] for s in done['results']],files=4,queue_counts=details,repeated_request_reused=True))
        print('PASS',zone,details)
    save(BASE/'results/hub-proof.json',info)
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        token=secrets.token_urlsafe(32)
        os.environ.update(QWENPAW_TELEMETRY_DISABLED='true',QWENPAW_WORKING_DIR=d+'/work',QWENPAW_SECRET_DIR=d+'/keys',QWENPAW_HUB_DIR=d+'/hub',QWENPAW_RUNTIME_INTERNAL_TOKEN=token)
        asyncio.run(run(Path(d),token))
