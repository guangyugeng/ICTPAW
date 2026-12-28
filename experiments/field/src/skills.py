"""Build regulated deterministic assets. All stubs are test identities, never a persistent hub."""
from experiments import *
def compact(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))
def serialize(r):
 return json.dumps(r,ensure_ascii=False,indent=2),'['+compact(r)+']'
def cleanproof(lines):
 # Repeated excerpts from overlapping retrieval results. Use event dates before sorting.
 v=lines[::-1]+[lines[-1]]
 return '\n'.join(v),'\n'.join(sorted(set(lines)))
def prepare():
 # Keep a separate test set for gate replay and an unseen group for post-release trials.
 r=[r for r in req if r['training']and r['matrix']]
 yield 'req','需求追踪',[
   dict(id=v['id'],section=v['section'],source=v['page'],matrix=v['matrix'],guide=v['training'])
   for v in r],[
   [v['id']+'|NPR|%03d'%v['page'],v['id']+'|APP-C|%03d'%v['matrix']]+[v['id']+'|ISWE|%03d'%x for x in v['training']]for v in r]
 seq=[13,69,21,2,57,155,94,76,134,156,14,75,99,105,143,100,83]
 rs=[changes[i-1]for i in seq]
 yield 'policy','制度版本',[
  dict(id=v['num'],old=v['old'],new=v['new'],action=v['kind'],pages=v['pgs'])for v in rs],[
   [f"{v['num']:03}|OLD|{v['old']}",f"{v['num']:03}|NEW|{v['new']}"]+[f"{v['num']:03}|PAGE|{p:03}"for p in v['pgs']]for v in rs]
 v0=[dict(code=r['code'],item=r['title'],stage='列入议程',src='2025-061',page=2)for r in votes]
 v1=[dict(code=r['code'],item=r['title'],stage='通过',src='2025-064',pct=r['pct'],page=r['end'])for r in votes]
 trail=[]
 for v in votes:
  a=[v['code']+'|2025-10-30|待股东会',v['code']+'|2025-11-13|已列入议程']
  trail.append(a)
 for v,t in zip(votes,trail[:]):
  trail.append([*t,v['code']+'|2025-12-05|股东会已通过'])
 order=[0,7,1,8,2,9,3,10,4,11,5,12,6,13]
 yield 'vote','决议追踪',[(v0+v1)[i] for i in order],[trail[i] for i in order]
def samples():
 for topic,label,records,groups in prepare():
  for kind,stage,dset,steps,guide in [
   ('sop','证据去重排序',[cleanproof(lines)for lines in groups],['trim','unique','sort'],'对含有来源或日期的业务记录按完整行去重，排序后交付核对。'),
   ('skill','台账封装',[serialize(v)for v in records],['trim','compact_json','label'],'把已校核的单条 JSON 台账紧凑序列化并封装为单元素数组。保持原有字段和值。')]:
   t=dict(name=topic+'-'+kind,title=label+' · '+stage,kind=kind,
    base=dict(steps=steps,prompt=guide),training=pairs(dset[:6]),holdout=pairs(dset[6:10]),rounds=2,proposal='rules',etch_required=True,rule='exact')
   save('templates/'+t['name']+'.json',t)
   yield t,dset[10:14]
def negative(c):
 t,live=next(samples())
 # An unsafe plan omits sorting. Training is already ordered, but held-out contexts are not.
 def construct(x):
  src='\n'.join([x['expected'],x['expected'].splitlines()[-1]])
  return {'input':src,'expected':x['expected']}
 bad=dict(t,name='ordering-regression',training=[construct(x) for x in t['training']],rounds=1,
  candidates=[dict(steps=['trim','unique'],prompt='仅去重不排序，作为回退防护测试。')])
 d=launch(c,bad);assert d['state']=='blocked' and d['result']['before']['score']==1 and d['result']['after']['score']<1
 try:package(c.db.detail(d['id']))
 except ValueError:pass
 else: raise AssertionError('blocked export')
 print('PASS rejected unsafe order and blocked export')
 t={**t,'name':'reject-test'}
 data=launch(c,t)
 assert data['state']=='review'
 c.review(data['id'],'reviewer',False,'证据仍需核验')
 assert c.db.detail(data['id'])['state']=='rejected'
 k=c.retry('author','编制人','retry-one',data['id']);assert c.run_one()
 record(c,'reconsidered',k)
 assert c.db.detail(k)['state']=='review'
 c.review(k,'reviewer',False,'测试结束，保留驳回记录')
 print('PASS reviewer rejection and retry without automatic promotion')
with tempfile.TemporaryDirectory()as db:
 c=Center(db,lambda _:True)
 try:
  for t,live in samples():
   d=launch(c,t)
   if d['state']=='review':release(c,d,live)
  negative(c)
  save('costs/deterministic.json',c.db.costs())
 finally:c.close()
