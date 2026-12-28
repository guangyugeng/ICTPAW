import json,sys,io,os,tempfile,zipfile,hashlib,collections,contextlib
from pathlib import Path
from evolution.service import Center
from evolution.store import Conflict
from evolution.hub import package
from evolution.batch import decode
from evolution.registry import resolve,defaults
root=Path(__file__).resolve().parents[1]
out=root/'out'
def get(k):return json.loads((out/(k+'.json')).read_text())
def save(k,d):
 p=out/k;p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(d,ensure_ascii=False,indent=2))
req,changes,rules,votes=json.loads((root/'work.json').read_text())
def pairs(data):return [dict(input=x,expected=y) for x,y in data]
def make_prompt(key,title,lines,training,holdout,improved,live):
 return (dict(name=key,title=title,kind='prompt',training=pairs(training),holdout=pairs(holdout),
   base=dict(steps=['model'],prompt=lines),proposal='model',budget=18000,rule='exact',min_score=1,rounds=2,
   candidates=[dict(steps=['model'],prompt=improved)]),live)
def prompt_jobs():
 D={int(d['id'][4:]):d for d in req}
 def ns(numbers):return [(D[i]['excerpt'],a) for i,a in numbers]
 yield make_prompt('req-routing','需求分析 · 变更、验证和其他事项分流',
 '你正在管理软件需求库，负责把英文要求交给不同的评审组。根据每条义务的主要动作分类。将跟踪或评估变更标为 C，将软件测试、需求验证或检查测试结果标为 T，把不属于这两类的其余活动标为 O。只输出 C、T、O 中的一个大写字母，不添加任何解释、标点、前缀或换行。',
 ns([(80,'C'),(62,'T'),(60,'O'),(68,'T'),(33,'O')]),ns([(53,'C'),(66,'T'),(58,'O'),(55,'T')]),
 '按主要动作分类。跟踪变更 C，测试或验证 T，其他 O。仅输出一个字母。',ns([(34,'O'),(73,'T')]))
 def ch(cases):
  result=[]
  for i,gold in cases:
   row=changes[i-1]
   a,b=row['raw']
   def shorten(x):return '空' if x in ('新增','删除') else x[:24]
   result.append(('旧文 '+shorten(a)+'\n新文 '+shorten(b),gold))
  return result
 yield make_prompt('policy-change','制度换版 · 识别条款增删和修订',
 '公司管理制度正在换版。下列旧文和新文均为条款首段的短摘录。请仔细检查两侧内容，旧文为空则是新增，返回 A。新文为空则是删除，返回 D。两侧均有内容，不论编号是否变化，一律按修订返回 M。请不要给出说明，不要引用文档，不要解释推理过程，只能输出一个大写字母。',
 ch([(13,'A'),(69,'D'),(21,'M'),(57,'A'),(98,'D')]),ch([(76,'A'),(94,'D'),(155,'M'),(2,'M')]),
 '旧文空选A，新文空选D，均有内容选M。只答字母。',ch([(134,'A'),(106,'D')]))
 def meeting(which):
  rows=[]
  for i,stage,expected in which:
   v=votes[i]
   base='关于修订《'+v['title']+'》的议案'
   rows.append((['董事会决议。'+base+'。董事会已通过，尚需提交股东会审议。','股东会通知。提案编码 '+v['code']+' '+base+'。','股东会决议公告。'+v['code']+'、'+base+'。表决结果：通过。'][stage],expected))
  return rows
 yield make_prompt('vote-stage','会议决议 · 区分提交、列会和通过',
 '请在决议办理台账中判定股东会阶段。只看已提供的当期文件，不要推测未来。董事会通过但仍须提交股东会的填 B，股东会通知列明议程的填 N，股东会决议明确表决通过的填 P。仅返回单个英文字母，不附加理由、空格、括号或其余信息。董事会同意不等于股东会批准。',
 meeting([(0,0,'B'),(1,1,'N'),(2,2,'P'),(2,0,'B'),(0,2,'P'),(1,2,'P')]),
 meeting([(3,0,'B'),(4,1,'N'),(5,2,'P'),(5,1,'N')]),
 '只答字母。董事会待提交B，股东会通知N，股东会决议通过P。',meeting([(6,1,'N'),(6,2,'P')]))
def record(c,label,key,has_text=False):
 j=c.db.detail(key);r=j.get('result') or {};ev=j['events'];e=lambda name:[x['data']for x in ev if x['type']==name]
 m=e('measurement')
 tests=[]
 for z in m:
  tests.append(dict(version=z['version'],split=z['split'],score=z['score'],steps=z['steps'],tokens=z['tokens'],
    rows=[dict(inputSHA256=hashlib.sha256(row['input'].encode()).hexdigest(),expected=row['expected'],actual=row['actual'][:256],passed=row['passed'],reason=row['reason'],tokens=row['tokens'],trace=row['trace_id'])for row in z['rows']]))
 detail=dict(label=label,name=j['name'],kind=j['kind'],id=key,state=j['state'],message=j['message'],tokens=j['tokens'],pins=j['pins'],model=j.get('model'),result=r,measurements=tests,
    candidates=e('candidate'),selected=e('selection'),etch=e('etch'),usage=e('usage'),batch=[d.get('batch')for d in e('skill')],events=collections.Counter(x['type']for x in ev))
 save('jobs/'+label+'.json',detail)
 print(label,j['state'],j['message'],j['tokens'],r.get('before'),r.get('after'),r.get('reasons'),flush=True)
 return detail
def launch(c,t,label=None):
 name=label or t['name']
 print('START',name,flush=True)
 key=c.submit('author','编制人',name,t)
 assert c.submit('author','编制人',name,t)==key
 assert c.run_one()
 return record(c,name,key)
def release(c,data,live):
 k=data['id'];n=data['name']
 try:c.review(k,'author',True,'越权检测')
 except Conflict:pass
 else:raise AssertionError('self approval')
 c.review(k,'reviewer',True,'仅临时验收，已校核候选、回退及留出结果')
 approved=c.db.detail(k)
 with zipfile.ZipFile(io.BytesIO(package(approved).body))as z:
  assert z.testzip() is None
  if data['kind']=='skill':
   assert decode(z.read(n+'/scripts/evolution.batch.json').decode(),data['result']['asset']['prompt'])==data['result']['asset']
  z.extractall(out/'assets'/n)
 runs=[]
 for i,(inp,ref)in enumerate(live):
  key=c.run_asset('author','编制人','live-'+n+'-'+str(i),n,inp)
  assert c.run_one()
  task=c.db.detail(key);res=task['result'] or {}
  runs.append(dict(id=key,source=k,sha=hashlib.sha256(inp.encode()).hexdigest(),expected=ref,actual=res.get('output'),ok=ref==res.get('output'),tokens=task['tokens'],replayed=(res.get('etch')or {}).get('verified',False)))
  print('TRIAL',n,i,runs[-1]['ok'],runs[-1]['tokens'],flush=True)
 c.db.rollback('reviewer',n,1,'测试完成，撤回临时版本')
 try:c.run_asset('author','编制人','post-'+n,n,'已撤回')
 except Conflict:pass
 else:raise AssertionError('withdrawn version')
 save('live/'+n+'.json',dict(selfApprovalDenied=True,independentTestAccount=True,exported=True,runs=runs,rollback=True,withdrawnBlocked=True))
