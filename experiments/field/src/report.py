from pathlib import Path
import json,hashlib
root=Path(__file__).resolve().parents[1];out=root/'out'
def get(f):return json.loads((out/(f+'.json')).read_text())
names={'req-sop':'需求 · 证据去重排序','req-skill':'需求 · 追踪台账封装','policy-sop':'制度 · 修订索引去重','policy-skill':'制度 · 版本记录封装','vote-sop':'决议 · 事件排序','vote-skill':'决议 · 阶段台账封装','req-routing':'需求 · 英文义务分流','req-repair':'需求 · 轮换 6 条样本','policy-change':'制度 · 提示词自动改写','policy-change-bounded':'制度 · 单候选复测','vote-stage':'决议 · 三阶段识别','policy-v2':'制度 · 另 6 条复测','vote-v2':'决议 · 另一个议案复测','citation-replacement':'需求 · 模型转规则','citation-control':'需求 · 去掉示例后复测','budget-stop':'防护 · 极小预算','ordering-regression':'防护 · 漏排序','reject-test':'治理 · 审批驳回','reconsidered':'治理 · 驳回后重试'}
results=[]
for label,name in names.items():
 if not (out/'jobs'/(label+'.json')).exists():continue
 j=get('jobs/'+label);r=j['result']or{};valid=(out/'live'/(label+'.json')).exists()
 live=get('live/'+label)['runs'] if valid else []
 a=r.get('before')or{};b=r.get('after')or{}
 state='试发后撤回' if valid else '测试驳回' if j['state']=='review' else '未达门槛' if j['state']=='blocked' else '预算拦截' if label=='budget-stop'else '超时停止'
 def stat(x):return '—' if not x else str(round(x['score']*100,1)).removesuffix('.0')+'% · '+str(x['tokens'])
 stats=[]
 for m in j['measurements']:
  errors=[f"第{i+1}条 {q['expected'][:14]} → {q['actual'][:14]}" for i,q in enumerate(m['rows']) if not q['passed']]
  stats.append(dict(v=m['version'],split='留出'if m['split']=='holdout'else'训练',score=sum(q['passed']for q in m['rows']),n=len(m['rows']),tokens=m['tokens'],errors=errors[:4]))
 results.append(dict(key=label,name=name,kind=j['kind'],state=state,cost=j['tokens'],count=len(j['usage']),before=stat(a),after=stat(b)if b.get('version')else '未另测',
  decisions='、'.join(r.get('reasons',[]))or j['message'] or ('临时复核账号批准，试用后已撤回。'if valid else '以复核账号明确驳回，未生效。'),
  method=' → '.join(r.get('asset',{}).get('steps',[])),steps=(str(a['steps'])+' → '+str(b['steps']))if a else '—',
  trials=len(live),passes=sum(x['ok']for x in live),verified=sum(x['replayed']for x in live),holdback=sum(x.get('replayed',0)for x in j['etch']),extra=sum(x['tokens']for x in live),
  stats=stats,observed=j['id'],proposal=sum(x['total']for x in j['usage']if x['phase']=='propose')))
summs=dict(usage=sum(x['cost']+x['extra']for x in results),receipts=sum(x['count']+(x['trials'] if x['extra']else 0)for x in results),model=sum(x['proposal']for x in results),passN=sum(x['passes']for x in results),live=sum(x['trials']for x in results),et=sum(x['holdback']for x in results if x['state']=='试发后撤回'),actual=sum(x['verified']for x in results))
print(summs)
payload=dict(req=get('management'),change=get('impact'),rules=get('rules'),vote=get('votes'),matrix=get('revisions')['rows'],jobs=results,summary=summs,src=get('sources')+[dict(id='old',pages='网页',url=get('revisions')['url'],sha256=get('revisions')['sha256'])])
(out/'summary.json').write_text(json.dumps(dict(totals=summs,jobs=results),ensure_ascii=False,indent=2))
(root/'QwenPaw-Field-Review.html').write_text((root/'src/review.html').read_text().replace('__DATA__',json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('</','<\\/')))
