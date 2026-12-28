"""Use a versioned short prompt as the single candidate, leaving the holdout hidden until validation."""
from experiments import *
with tempfile.TemporaryDirectory()as db:
 c=Center(db,lambda _:True)
 try:
  for task,live in list(prompt_jobs())[1:]:
   if task['name'].startswith('vote') and os.getenv('EXTRA_VOTE')!='1': continue
   if task['name'].startswith('policy') and os.getenv('EXTRA_VOTE')=='1': continue
   t={**task,'name':task['name']+'-bounded','rounds':1,'proposal':'rules'}
   result=launch(c,t)
   if result['state']=='review':release(c,result,live)
   save('costs/'+t['name']+'.json',c.db.costs())
 finally:c.close()
