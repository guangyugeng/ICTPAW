"""Compare controlled numeric clauses, paired response evidence and line-item totals."""
import json, re, unicodedata
from pathlib import Path
from decimal import Decimal
from openpyxl import load_workbook
from extract import sha,dump
ROOT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf8'))
def need(x,message):
    if not x:raise ValueError(message)
def compact(txt):return re.sub(r'\s+','',unicodedata.normalize("NFKC",txt))
def money(x):
    need(isinstance(x,(int,float)) and not isinstance(x,bool),'金额或数量缺失，须复核')
    d=Decimal(str(x));need(d.is_finite() and d>=0 and d==d.quantize(Decimal('0.01')),'需复核金额精度')
    return d
def prices(file):
    book=load_workbook(file,read_only=True,data_only=False)
    out=[]
    try:
        for s in ('A','B'):
            sheet=book[s]
            rows=list(sheet.values)
            need(len(rows)>2 and rows[-1][0]=='申报总额' and rows[0]==('项目','数量','含税单价（元）','行小计（元）'),'表头或申报行缺失')
            calc=Decimal(0)
            for i,row in enumerate(rows[1:-1],2):
                val=money(row[1])*money(row[2])
                need(val==money(row[3]),f'{s}!D{i} 行小计不一致')
                calc+=val
            declared=money(rows[-1][3])
            out.append(dict(vendor=s,computed=f'{calc:.2f}',declared=f'{declared:.2f}',delta=f'{declared-calc:.2f}',ref=f'{s}!D{len(rows)}',lines=f'{s}!B2:D{len(rows)-1}',different=declared!=calc))
    finally:book.close()
    return out
def analyze(zone,known=None):
    base=ROOT/'cases'/zone;out=ROOT/'results'/zone
    if known is None:known=read(ROOT/'verified-fields.json')
    docs=read(out/'digests.json')
    for f,k in docs.items():need(k==sha((base/f).read_bytes()),f+' 已改变，必须重跑解析')
    pages=read(out/'pages.json')
    spec={};amend={};replies={'A':{},'B':{}};names={};scanlog=[];count=0
    def add(store,k,obj):
        need(k not in store,'同一条款出现两次 '+k);store[k]=obj
    for page in pages:
        src=page['source'];p=page['page'];txt=page['text'];image=page['method']=='ocr'
        if image:
            vetted=known.get(page['image_hash'])
            need(vetted,f'{src} 第{p}页扫描字段未复核，暂停出表')
            scanlog.append(dict(source=src,page=p,raw=txt,fixed=vetted,changed=compact(txt)!=compact(vetted),hit=page['hit']))
            txt=vetted
        for line in txt.splitlines():
            word=compact(line)
            if src=='requirements':
                t=re.fullmatch(r'(\d{2})([^/]+)/.+',word)
                if t:nm=t.group(2)
                key=re.search(r'记录(R\d{2})',word)
                if key:names[key[1]]=nm
            if src in ('requirements','amendment'):
                m=re.fullmatch(r'(有效指标|修订指标)(R\d{2})(GE|LE)(\d+)([一-鿿]+)',word)
                if not m:continue
                need((m[1]=='有效指标')==(src=='requirements'),'修订来源不一致')
                add(spec if src=='requirements' else amend,m[2],dict(op=m[3],value=int(m[4]),unit=m[5],page=p,scan=image))
                if src=='requirements' and not image:count+=1
            else:
                m=re.fullmatch(r'承诺值(R\d{2})(\d+|待补)([一-鿿]+)',word)
                if m:add(replies[src],m[1],dict(value=None if m[2]=='待补' else int(m[2]),unit=m[3],page=p,scan=image))
    need(len(spec)==24 and set(names)==set(spec),'不完整的条款索引')
    need(len(amend)==3 and set(amend)<=set(spec),'澄清单与模板不匹配')
    results=[]
    for s,res in replies.items():
        need(set(res)==set(spec),'响应缺行或串项')
        for k,orig in sorted(spec.items()):
            r=res[k];new=amend.get(k,orig)
            need(orig['unit']==new['unit']==r['unit'] and orig['op']==new['op'],'单位或比较方向不符 '+k)
            def grade(d):
                v=r['value']
                if v is None:return '待补证'
                diff=v-d['value']
                return '偏离' if ((diff>0) if d['op']=='LE' else (diff<0)) else '符合'
            state=grade(new)
            results.append(dict(vendor=s,key=k,title=names[k],rule=('≤' if new['op']=='LE' else '≥'),unit=r['unit'],old=orig['value'],new=new['value'],response=r['value'],status=state,original_status=grade(orig),override=k in amend,requirement_page=orig['page'],change_page=amend[k]['page'] if k in amend else None,response_page=r['page'],scan=r['scan'] or orig['scan']))
    costs=prices(base/'quotes.xlsx')
    counts={status:sum(r['status']==status for r in results) for status in ('符合','偏离','待补证')}
    counts.update({'判定翻转':sum(r['status']!=r['original_status'] for r in results),'报价差异':sum(r['different'] for r in costs),'扫描字段':len(scanlog),'核对后修订':sum(r['changed'] for r in scanlog),'复用图像':sum(r['hit'] for r in scanlog),'纯文本提取指标':count,'总页数':len(pages)})
    records=[{'编号':r['key'],'对象':r['vendor'],'事项':r['title'],'依据':f"需求 P{r['requirement_page']}"+(' + 澄清 P1' if r['override'] else ''),'应达到':f"{r['rule']}{r['new']}{r['unit']}",'响应页':r['response_page'],'实报':r['response'] if r['response'] is not None else '待补','状态':r['status']} for r in results]
    records.extend([{'编号':'报价','对象':q['vendor'],'状态':('金额差异' if q['different'] else '符合'),'定位':q['ref'],'申报':q['declared'],'复算':q['computed'],'差额':q['delta']} for q in costs])
    data=dict(zone=zone,summary=counts,rows=results,quotes=costs,images=scanlog)
    dump(out/'review.json',data)
    dump(out/'hub-input.json',{'args':{'rows':records},'files':{'复核说明.txt':zone+' / '+ '，'.join(k+' '+str(counts[k]) for k in ['符合','偏离','待补证','报价差异'])+'。仅供测试，不形成采购决定。'}})
    print(zone,counts,costs)
    return data
if __name__=='__main__':
    for z in ['east','west']:analyze(z)
