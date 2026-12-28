from experiments import *
with tempfile.TemporaryDirectory()as db:
 c=Center(db,lambda _:True)
 try:
  for t,live in prompt_jobs():
   if t['name']=='req-routing':
    bd=launch(c,{**t,'name':'budget-stop','budget':1})
    assert not bd['tokens'] and bd['state']=='failed'
   d=launch(c,t)
   if d['state']=='review': release(c,d,live)
  save('costs/model.json',c.db.costs())
 finally:c.close()
