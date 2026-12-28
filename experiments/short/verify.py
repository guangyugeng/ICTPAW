"""Offline checks for the QwenPaw Hub office benchmark. Standard library only."""
from pathlib import Path
from collections import Counter
import json, math, hashlib
root=Path(__file__).resolve().parent
def items(label):
    return [json.loads(line) for line in (root/'data'/(label+'.jsonl')).read_text('utf-8').splitlines()]
def total(rows,field='total_tokens'):
    return sum(r['usage'][field] for r in rows)
def summary(rows,amount,ok):
    assert total(rows)==amount and sum(r['passed'] for r in rows)==ok
def batch(rows,n,exact,t):
    assert len(rows)==6 and total(rows)==t
    hits=0
    for r in rows:
        outputs=r['answer'].strip().splitlines()
        assert len(outputs)==len(r['expected'])==n
        assert [a==b for a,b in zip(outputs,r['expected'])]==r['checks']
        hits+=sum(r['checks'])
    assert hits==exact
for line in (root/'SHA256SUMS').read_text('utf-8').splitlines():
    digest,name=line.split('  ',1)
    assert hashlib.sha256((root/name).read_bytes()).hexdigest()==digest,name
bench,addon,verify,recheck,relay,center=map(items,['bench','addon','verify','recheck','relay','center'])
allrows=bench+addon+verify+recheck+relay+[json.loads((root/'data/pilot.json').read_text())]
assert len(allrows)==365 and all(r['usage']['prompt_tokens']+r['usage']['completion_tokens']==r['usage']['total_tokens'] for r in allrows)
assert (total(allrows,'prompt_tokens'),total(allrows,'completion_tokens'),total(allrows))==(31077,3837,34914)
assert Counter(r['model'] for r in allrows)=={'deepseek-flash':341,'deepseek-v4-pro':24}
for r in bench+verify+addon+recheck:
    if r.get('kind','exact')=='exact':
        assert r['passed']==(r['answer']==r['expected'] and r['finish']=='stop')
for index,(amount,hits) in enumerate([(2260,24),(2044,24),(2308,24),(1196,22),(1948,22),(2404,22),(1370,16),(1122,17)]):
    group=[r for r in bench if r['variant']==index]
    assert len({(r['scenario'],r['row']) for r in group})==len(group)==24
    summary(group,amount,hits)
for g,pair in dict(history=(827,203),retrieval=(591,191),json=(539,403),repeat=(381,191),tool=(459,191),instructions=(627,191),think=(793,361),writing=(1000,341)).items():
    for s,t in zip(['full','short'],pair):
        rows=[r for r in addon if r['group']==g and r['stage']==s]
        assert len(rows)==4
        summary(rows,t,3 if (g,s) in [('think','short'),('writing','full')] else 4)
cache=[r for r in addon if r['group']=='cache']
assert total(cache,'prompt_tokens')==4184 and total(cache,'prompt_cache_hit_tokens')==2688
batch([r for r in addon if r['group']=='batch'],4,24,1224)
batch([r for r in recheck if r['group']=='batch'],3,17,1028)
summary([r for r in verify if r['variant']==0],1667,18)
summary([r for r in verify if r['variant']==1],983,17)
summary([r for r in recheck if r['stage']=='full'],267,3)
summary([r for r in recheck if r['stage']=='short'],240,0)
by={r['test']:r for r in center}
for job,upfront,n,pay in [('asset-code',411,3,9),('mail-short',826,3,18),('mail-rewrite',1287,3,62)]:
    r=by[job]
    assert r['tokens']==upfront and r['state']=='review'
    assert math.ceil(upfront*n/(r['before']['tokens']-r['after']['tokens']))==pay==r['payback']
assert by['regression']['state']=='blocked' and by['budget']['tokens']==0
assert by['asset-live']['success']==by['asset-live']['replay']==6 and by['asset-live']['tokens']==0
assert total([r for r in relay if r['phase']=='office'])==by['costs']['series'][0]['total']==2622
assert total([r for r in relay if r['phase']=='copy'])==716
print('PASS | 365 completions | 31,077 input + 3,837 output = 34,914 tokens')
print('PASS | 8 variants, add-on controls, cache, batch, independent set, expense retests')
print('PASS | center accounting, release gates and model-free SOP replay')
