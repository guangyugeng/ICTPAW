from pathlib import Path
import re,html,json,hashlib
root=Path(__file__).resolve().parents[1]
p=root/'input/old.htm'
text=p.read_bytes().decode('utf8',errors='replace')
def clean(t):return ' '.join(html.unescape(re.sub('<[^>]*>','',t)).split())
rows=[[clean(x)for x in re.findall('<td[^>]*>(.*?)</td>',t,re.S|re.I)]for t in re.findall('<tr[^>]*>(.*?)</tr>',text,re.I|re.S)]
b=[r for r in rows if len(r)>=3 and re.fullmatch(r'\d{3}',r[1])]
print(len(b),[(r[0],r[1])for r in b if r[1]in ['053','086','058']])
print('irregular',[(r[0][:15],r[1][:15])for r in rows if len(r)>4 and r[1] and r not in b][:15])
old={r[1]:r[0] for r in b};new={r['id'][4:]:r['section'] for r in json.load(open(root/'out/req.json'))if r['matrix']};print(len(old),len(new),new.keys()-old.keys(),old.keys()-new.keys(),[(n,old[n],new[n]) for n in new.keys()&old.keys()if old[n]!=new[n]][:12])
assert len(old)==len(b)==99 and len(new)==100
result=dict(url='https://nodis3.gsfc.nasa.gov/displayCA.cfm?Internal_ID=N_PR_7150_002C_&page_name=AppendixC',sha256=hashlib.sha256(p.read_bytes()).hexdigest(),rows=[
 dict(id='SWE-'+x,C=old.get(x),D=new.get(x),status='仅见 D 版' if x not in old else '仅见 C 版' if x not in new else '章节迁移' if old[x]!=new[x] else '编号与章节相同') for x in sorted(new.keys()|old.keys())])
(root/'out/revisions.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
