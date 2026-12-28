"""Rotate evaluation data. Earlier failed cases are now development examples, never validation."""
from experiments import *
p,live=next(prompt_jobs())
D={int(r['id'][4:]):r['excerpt'] for r in req}
def samples(labels):return [(D[k],v)for k,v in labels]
# Keep the prior 4 observations out of the new holdout, and add the design failure to training.
t={**p,'name':'req-repair','title':'需求分流 · 新条款复测','training':p['training']+[p['holdout'][2]],
   'holdout':pairs(samples([(57,'O'),(191,'T'),(63,'O'),(211,'T'),(75,'O'),(186,'T')])),
   'base':get('jobs/req-routing')['result']['asset'],'rounds':1,'proposal':'rules',
   'candidates':[dict(steps=['model'],prompt='Read the software obligation. Return one letter only. Default O (design, planning, release, acquisition, code). Use T for test or validation. Use C only for tracking changes.')] }
assert not set(r['input']for r in t['holdout'])&set(r['input']for r in p['training']+p['holdout'])
with tempfile.TemporaryDirectory() as db:
 c=Center(db,lambda _:True)
 try:
  d=launch(c,t)
  if d['state']=='review':release(c,d,samples([(195,'O'),(193,'T')]))
  save('costs/recheck.json',c.db.costs())
 finally:c.close()
