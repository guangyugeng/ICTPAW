"""Replay all structured rows against the exported native skill batches, scoring the result independently."""
from experiments import *
from evolution.flow import execute
def replay():
 with tempfile.TemporaryDirectory() as db:
  center=Center(db,lambda _:True)
  try:
   report=[]
   for tag,rows in [('req',get('req')),('policy',get('diff')+get('rules')),('vote',get('votes'))]:
    n=tag+'-skill'
    asset=get('assets/'+n+'/asset')
    batch=get('assets/'+n+'/'+n+'/scripts/evolution.batch')
    pins=asset['pins']
    assert pins==resolve(defaults()) and decode(batch,asset['asset']['prompt'])==asset['asset']
    worker=center.pool.get('paw',pins['paw'])
    for i,row in enumerate(rows):
     inp=json.dumps(row,indent=2,ensure_ascii=False)
     result=center.pool.invoke(pins,'paw','batch',dict(actions=batch['actions'],value=inp))
     value=result['value'];ref=json.dumps([row],ensure_ascii=False,separators=(',',':'))
     score=center.pool.call(pins,'judge',actual=value,reference=ref,rule='exact')['score']
     assert score==1 and json.loads(value)==[row]
     report.append(dict(group=tag,key=row.get('id',row.get('code',row.get('num'))),index=i,source=asset['source'],score=score,hash=hashlib.sha256(value.encode()).hexdigest()))
    print('FULL',tag,len(rows),flush=True)
   save('batch-verification.json',report)
  finally:center.close()
replay()
