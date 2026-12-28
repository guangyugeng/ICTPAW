"""Recompute acceptance evidence and compare all batch digests using just the standard library."""
import hashlib,json,collections
from pathlib import Path
root=Path(__file__).resolve().parents[1]
out=root/'out'
def get(k):return json.loads((out/(k+'.json')).read_text(encoding='utf8'))
def digest(s):return hashlib.sha256(s).hexdigest()
if (root/'SHA256SUMS').exists():
 for line in (root/'SHA256SUMS').read_text().splitlines():
  h,n=line.split('  ',1);p=(root/n).resolve();assert root in p.parents and digest(p.read_bytes())==h,n
 print('PASS file hashes')
assert sum(x['pages']for x in get('sources'))==533
req=get('req');d=get('diff');r=get('rules');v=get('votes')
assert len(req)==130 and len({k['id']for k in req})==130
assert sum(bool(k['matrix'])for k in req)==100 and sum(bool(k['training'])for k in req)==71
assert [(k['id'],k['section'])for k in req if k['id']in ('SWE-150','SWE-086')]==[('SWE-150','2.2.7'),('SWE-086','5.2')]
assert collections.Counter(z['status']for z in get('revisions')['rows'])=={'编号与章节相同':92,'章节迁移':5,'仅见 C 版':2,'仅见 D 版':3}
assert len(d)==156 and len(r)==23 and len(v)==7
assert sum(len(x['pgs'])for x in d)==221 and sum(x['p']!=x['end'] for x in d)==57
assert collections.Counter(x['kind']for x in d)=={'新增':22,'删除':15,'修订':119}
assert d[82]['new']==d[93]['old']=='第一百三十四条' and d[82]['kind']=='新增'and d[93]['kind']=='删除'
assert sum(i['via']=='股东会'for i in r)==6 and sum(bool(i['old'])for i in r)==2
assert {i['name'] for i in r if 'code'in i}=={t['title']for t in v[1:]}
for b in v:
 assert b['total']==b['yes']+b['no']+b['abstain']
 assert f'{100*b["yes"]/b["total"]:.4f}'==b['pct']
print('PASS 533 pages, 130 IDs, 156 changes, 23 policies, 7 votes')
rows=get('batch-verification')
expected={'req':req,'vote':v,'policy':d+r}
assert len(rows)==len({(x['group'],x['index'])for x in rows})==316
for item in rows:
 record=expected[item['group']][item['index']]
 value=json.dumps([record],ensure_ascii=False,separators=(',',':'))
 assert digest(value.encode())==item['hash'] and item['score']==1
 assert item['source']==get('assets/'+item['group']+'-skill/asset')['source']
print('PASS 316 output hashes, backed by native batches')
S=get('summary')
costs=[r for f in (out/'costs').glob('*.json') for r in json.loads(f.read_text())['series']]
assert sum(x['total'] for x in costs)==sum(x['input']+x['output']for x in costs)==S['totals']['usage']==15353
spent=received=0
for entry in S['jobs']:
 j=get('jobs/'+entry['key']);spent+=j['tokens'];received+=len(j['usage'])
 assert j['tokens']==sum(x['total']for x in j['usage'])
 splits=collections.defaultdict(set)
 for m in j['measurements']:
  assert m['tokens']==sum(q['tokens']for q in m['rows'])
  assert all(q['passed']==(q['actual']==q['expected']) for q in m['rows'])
  assert m['score']==sum(q['passed'] for q in m['rows'])/len(m['rows'])
  splits[m['split']].update(q['inputSHA256'] for q in m['rows'])
 assert not splits['training']&splits['holdout']
 if entry['trials']:
  l=get('live/'+entry['key'])
  assert l['selfApprovalDenied'] and l['rollback'] and l['withdrawnBlocked']
  for z in l['runs']:
   assert z['ok'] and z['expected']==z['actual']
   assert z['sha'] not in splits['training']|splits['holdout']
   spent+=z['tokens'];received+=int(z['tokens']>0)
  if j['kind']=='skill':
   assert j['batch'][0]['mode']=='native-batch'
   assert j['batch'][0]['verified']==len(splits['holdout'])
assert received==153 and spent==15353
assert get('jobs/ordering-regression')['state']=='blocked'
assert get('jobs/budget-stop')['tokens']==0
assert get('jobs/policy-change')['state']=='failed'
assert get('jobs/vote-v2')['result']['saved']==150
assert get('jobs/citation-control')['result']['saved']==360
assert S['totals']['live']==S['totals']['passN']==35
assert S['totals']['et']==S['totals']['actual']==34
print('PASS 19 jobs, 153 receipts, 15353 tokens, 35 trials, 34 holdout and 34 online trace verifications')
