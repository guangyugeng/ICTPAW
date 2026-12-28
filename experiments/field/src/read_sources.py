"""Extract the public benchmark on a workstation. All paths are local and relative to the package."""
from pathlib import Path
import json,re,hashlib,subprocess,collections,bisect
from decimal import Decimal
import pymupdf
ROOT=Path(__file__).resolve().parents[1]
I=ROOT/'input'
O=ROOT/'out'
O.mkdir(exist_ok=True)
def put(name,obj):
 (O/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
def sha(b):return hashlib.sha256(b).hexdigest()
def tight(s):return re.sub(r'\s+','',s or '')
def source(n):
 path=I/(n+'.pdf')
 doc=pymupdf.open(path)
 data=subprocess.check_output(['pdftotext','-layout',str(path),'-']).decode().split('\f')
 if not data[-1].strip():data.pop()
 assert len(doc)==len(data)
 return doc,data,dict(id=n,pages=len(data),sha256=sha(path.read_bytes()),url=(I/(n+'.url')).read_text().strip())
names='nasa guide change board notice vote hk policy'.split()
docs={};pages={};manifest=[]
for name in names:
 d,pg,meta=source(name);docs[name]=d;pages[name]=pg;manifest.append(meta)
put('sources.json',manifest)
print('Pages',sum(x['pages']for x in manifest))
def indexregex(texts,reg):
 d=collections.defaultdict(list)
 for i,t in enumerate(texts,1):
  for match in re.findall(reg,t,re.M):d[match].append(i)
 return d
def read_req():
 marker=r'\[SWE-(\d{3})\]'
 guide=indexregex(pages['guide'],marker)
 mat=indexregex(pages['nasa'][54:78],r'^\s*(\d+(?:\.\d+)+)\s+(\d{3})\b')
 body=pages['nasa'][:54]
 rows=[]
 for i,p in enumerate(body):
  for hit in re.finditer(marker,p):
   tag=hit[1];txt=('' if i==0 else body[i-1])+p[:hit.start()]
   h=list(re.finditer(r'^([2-5](?:\.\d+)+)\s+(?=[A-Za-z])',txt,re.M))[-1]
   clause=h[1]
   # Extract the obligation up to the source tag, not the commentary after the tag.
   head=' '.join(txt[h.end():].split())
   first=i+1 if h.start()>=len(txt)-hit.start() else i
   head=re.sub(r'This document does not bind the public.*?NPR 7150[.]2D -- Chapter\d Page \d+ of 89 ', '', head)
   assert ' -- Chapter' not in head

   section=clause.split('.')[0]
   ref=mat.get((clause,tag),[])
   if section=='2':assert not ref
   else:assert len(ref)==1,(clause,tag,ref)
   mp=ref[0]+54 if ref else None
   rows.append(dict(id='SWE-'+tag,section=clause,page=i+1,first=first,matrix=mp,training=guide.get(tag,[]),
    domain={'2':'组织职责与裁剪','3':'项目管理','4':'生命周期','5':'支持活动'}[section],
    check='第 2 章不适用矩阵' if not ref else '章节和编号一致',
    obligationHash=sha(head.encode()),excerpt=head))
 assert len({r['id'] for r in rows})==len(rows)==130
 assert len(mat)==100 and {r['id']for r in rows if r['matrix']}=={'SWE-'+k[1]for k in mat}
 print('req',len(rows),'linked',sum(bool(x['training'])for x in rows),'check',[(r['id'],r['section']) for r in rows if not 'shall' in r['excerpt']])
 return rows
def read_change():
 rules=[];diff=[];pending=[];pieces=0
 for pg,p in enumerate(docs['change'],1):
  ts=p.find_tables().tables
  assert len(ts)==1
  for raw in ts[0].extract():
   row=[tight(s)for s in raw]
   if row[0]=='序号':continue
   if pg<=3:
    num,title,remark,need=row
    assert need in ('是','否')
    name=re.search('原《(.*?)》更名',remark)
    rules.append(dict(num=int(num),name=title,old=name[1] if name else None,via='股东会'if need=='是' else '董事会',page=pg));continue
   num,a,b=row
   pieces+=1
   if not num:
    pending.append((pg,a,b))
   else:
    diff.append(dict(num=int(num),p=pg,fragments=[]))
   diff[-1]['fragments'].append([pg,a,b])
 assert [r['num']for r in diff]==list(range(1,157))
 assert [r['num']for r in rules]==list(range(1,24))
 def article(t):
  m=re.search('第[一二三四五六七八九十百〇零]+条',t[:15])
  return m[0] if m else '未列条号'
 for v in diff:
  f=v.pop('fragments')
  a,b=[''.join(x[i]for x in f) for i in (1,2)]
  v.update(end=f[-1][0],pgs=[x[0]for x in f],old='无'if a=='新增' else article(a),new='无' if b=='删除'else article(b),
     kind='新增' if a=='新增'else '删除'if b=='删除'else '修订',before=sha(a.encode()),after=sha(b.encode()),raw=[a,b],
     topics=[x for x in ['监事','董事','审计','股东','独立董事','会计师','关联交易','登记','担保','分红','财务','法定代表人'] if x in a+b])
 assert pieces==len(diff)+len(pending)
 print('diff',pieces,len(pending),collections.Counter(v['kind']for v in diff),'cross',sum(v['p']!=v['end']for v in diff),'renamed',[r['num'] for r in rules if r['old']])
 return diff,rules
def reconcile(v,h):
 assert (v['yes'],v['no'],v['abstain'],v['total'])==tuple(h)
 assert v['total']==v['yes']+v['no']+v['abstain']
 assert abs(Decimal(v['yes'])*100/Decimal(v['total'])-Decimal(v['pct']))<Decimal('0.000051')
def read_meeting(rules):
 board=''.join(map(tight,pages['board']))
 boardseg=re.split(r'三、《关于修订公司部分治理制度|四、《关于修订公司部分治理制度|五、《关于召开比亚迪',board)
 assert len(boardseg)==4
 for i,r in enumerate(rules):
  s=boardseg[1 if r['via']=='董事会' else 2]
  assert r['name'] in s,r
  r['boardPage']=next(k for k,t in enumerate(pages['board'],1) if r['name']in tight(t))
  assert '表决情况：6票同意，0票反对，0票弃权' in s.split(r['name'],1)[1][:38]
  r['state1']='董事会通过生效' if r['via']=='董事会' else '待股东会'
 assert '股东会逐项审议' in boardseg[2]
 def agenda(pos):
  tbl=docs['notice'][pos].find_tables().tables[0].extract()
  return {a:re.search('《(.+?)》',tight(b))[1]for a,b,*_ in tbl if a and re.fullmatch(r'1\.00|2\.0[1-6]',a)}
 ag=agenda(1);assert ag==agenda(6) and len(ag)==7
 assert set(ag.values())=={'公司章程'}|{r['name']for r in rules if r['via']=='股东会'}
 vt=pages['vote'];txt=''.join(vt)
 refs=list(re.finditer(r'([12]\.\d\d)、关于修订《(.*?)》的议案',txt))
 assert len(refs)==7
 hk={}
 for page,t in enumerate(pages['hk'],1):
  for col in t.splitlines():
   m=re.search(r'^\((\d)\)',col)
   if m:
    nums=[int(x.replace(',',''))for x in re.findall(r'\d{1,3}(?:,\d{3})+',col)]
    if len(nums)==4:hk[int(m[1])]=(nums,page)
 assert len(hk)==7
 votes=[]
 for i,m in enumerate(refs):
  item,title=m.groups();assert ag[item]==title
  v=txt[m.start():refs[i+1].start() if i+1<len(refs)else len(txt)]
  assert '表决结果：通过' in tight(v)
  g=re.search(r'全体股东\s+([\d,]+)\s+([\d,]+)\s+([\d.]+)\s+([\d,]+)\s+([\d,]+)',v)
  assert g
  def pno(pos):return next(k+1 for k in range(len(vt)) if sum(map(len,vt[:k+1]))>pos)
  vote=dict(code=item,title=title,kind='特别' if '特别决议案' in v else '普通',
    yes=int(g[2].replace(',','')),no=int(g[4].replace(',','')),abstain=int(g[5].replace(',','')),total=int(g[1].replace(',','')),pct=g[3],
    page=pno(m.start()),end=pno(m.start()+g.end()),hkPage=hk[i+1][1],state0='尚待股东会',state1='已列入议程',state2='已通过',
    follow='登记办理凭证待核' if item=='1.00' else '执行凭证待核')
  reconcile(vote,hk[i+1][0]);votes.append(vote)
  for r in rules:
   if title==r['name']:r['code']=item
 assert '2025年12月5日' in tight(vt[0]) and '5 December 2025' in pages['hk'][0]
 for r in rules:
  r['date']='2025-12-05' if 'code'in r else '2025-10-30'
 assert '股东会审议通过' in tight(pages['policy'][-1])
 print('votes',[(r['code'],r['page'],r['end'],r['hkPage'])for r in votes])
 return votes
if __name__=='__main__':
 req=read_req();diff,rules=read_change();votes=read_meeting(rules)
 for name,records in [('req',req),('diff',diff),('rules',rules),('votes',votes)]:
  put(name+'.json',[{k:v for k,v in r.items()if k not in ('raw','excerpt')}for r in records])
 (ROOT/'work.json').write_text(json.dumps([req,diff,rules,votes],ensure_ascii=False))
