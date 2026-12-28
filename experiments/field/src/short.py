"""Re-evaluate shorter instructions on untouched items. Actual notices require no proprietary data."""
from experiments import *
def ch(cases):
 for i,gold in cases:
  a,b=changes[i-1]['raw']
  def excerpt(v):return '空'if v in ('新增','删除')else v[:24]
  yield ('旧文 '+excerpt(a)+'\n新文 '+excerpt(b),gold)
ts=list(prompt_jobs())
test=[(14,'A'),(95,'D'),(35,'M'),(136,'A'),(103,'D'),(68,'M')]
t=ts[1][0]
tasks=[({**t,'name':'policy-v2','title':'制度换版 · 完整判定条件复测','rounds':1,'proposal':'rules',
 'candidates':[dict(steps=['model'],prompt='判断两个条款片段。如果旧文为空，输出 A；如果新文为空，输出 D；如果均非空，输出 M。只返回一个大写字母。')],
 'holdout':pairs(ch(test))},list(ch([(77,'A'),(105,'D'),(156,'M')])))]
t,live=ts[2]
# The last agenda item was excluded from proposal and scoring. Reserve a third snapshot to evaluate its board stage.
title=votes[-1]['title']
new=[('董事会决议。关于修订《'+title+'》的议案。董事会已通过，尚需提交股东会审议。','B')]+live
extra=[('股东会通知。提案编码 '+votes[2]['code']+' 关于修订《'+votes[2]['title']+'》的议案。','N')]
tasks.append(({**t,'name':'vote-v2','title':'决议跟踪 · 单一议案三阶段','rounds':1,'proposal':'rules',
 'candidates':[dict(steps=['model'],prompt='按文件分类，只输出 B、N 或 P。董事会决议待股东会审议为 B。股东会通知为 N。股东会决议通过为 P。')],
 'holdout':pairs(new)},extra))
with tempfile.TemporaryDirectory()as db:
 c=Center(db,lambda _:True)
 try:
  for t,live in tasks:
   assert not set(r['input']for r in t['holdout'])&set(r['input']for p,_ in ts for r in p['training']+p['holdout'])
   d=launch(c,t)
   if d['state']=='review':release(c,d,live)
  save('costs/short.json',c.db.costs())
 finally:c.close()
