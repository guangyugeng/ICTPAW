"""Build a standalone audit viewer from the verified fixtures."""
from review import ROOT,read,sha
from pathlib import Path
import fitz,json,base64,sys
def package(z):
    out=ROOT/'results'/z
    data=read(out/'review.json')
    docs={n:fitz.open(ROOT/'cases'/z/(n+'.pdf')) for n in ['requirements','amendment','A','B']}
    evidence={}
    def crop(source,n,y):
        k=f'{source}_{n}_{y}'
        if k not in evidence:
            page=docs[source][n-1]
            image=page.get_pixmap(matrix=fitz.Matrix(1.55,1.55),clip=fitz.Rect(36,y-33,505,y+14))
            evidence[k]=base64.b64encode(image.tobytes('png')).decode()
        return k
    for r in data['rows']:
        r['clips']=[['需求书',r['requirement_page'],crop('requirements',r['requirement_page'],260)]]
        if r['override']:
            p=docs['amendment'][0]
            rects=p.search_for(r['key'])
            assert len(rects)==1
            y=round((rects[0].y0+rects[0].y1)/2+6)
            r['clips'].append(['澄清单',1,crop('amendment',1,y)])
        r['clips'].append(['响应册 '+r['vendor'],r['response_page'],crop(r['vendor'],r['response_page'],238)])
    for doc in docs.values():doc.close()
    data['pictures']=evidence
    return data
html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>QwenPaw Hub · 会议中心技术响应复核</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f6fa;color:#122f49;font:15px/1.6 system-ui,'Microsoft YaHei',sans-serif}header{background:#071f38;color:white;padding:26px max(4%,calc((100% - 1430px)/2)) 24px}header p{color:#bcd3e9;margin:4px 0 0}header strong{color:#66e5d3;letter-spacing:1.5px;font-size:14px}h1{font-size:30px;margin:8px 0}h2{font-size:20px;margin:0 0 8px}main{width:92%;max-width:1430px;margin:24px auto 55px}nav,.bar{display:flex;gap:9px;flex-wrap:wrap;align-items:center}button,select{border:1px solid #b6c9d7;border-radius:6px;background:white;color:#154166;cursor:pointer;padding:8px 14px;font:inherit}button[aria-pressed=true]{background:#075c68;color:white;border-color:#075c68}button:focus-visible,select:focus-visible{outline:3px solid #17a99a}#stats{margin:16px 0 19px;font-size:17px}#stats b{font-size:22px;color:#00766e;margin:0 7px 0 2px}.layout{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(330px,1fr);gap:20px;align-items:start}.panel{background:white;padding:20px 22px;border:1px solid #d4e0eb;border-radius:10px}.scroll{overflow:auto;max-height:530px}table{border-collapse:separate;border-spacing:0;width:100%;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:10px 11px;text-align:left;border-bottom:1px solid #e0e9f1}th{position:sticky;top:0;font-size:14px;color:#3f5f7e;background:#eaf2f9}.num{text-align:right}#matrix tr:hover,#matrix tr.selected{background:#e1f7f5}.bar{margin-bottom:14px}.small{color:#51697f;font-size:13.5px}#count{margin-left:auto}#evidence{border-top:4px solid #00887f}#evidence img{width:100%;display:block;border:1px solid #dbe6ef;margin:4px 0 10px}.warn{color:#ac471b;font-weight:650}.ok{color:#007466;font-weight:600}.rowbtn{background:transparent;padding:0;border:none;text-decoration:underline;text-underline-offset:3px;font-weight:bold;color:#0567ae}#matrix tr{cursor:pointer}.why{margin:14px 0 3px;background:#eef5fc;padding:11px 14px}section{margin-top:20px}summary{font-weight:bold;cursor:pointer}footer{margin-top:20px}.subtle{margin:5px 0 10px;color:#446882}nav small{margin-left:auto;color:#4f6376}#evidence p{margin:5px 0}.sum{padding-right:19px;white-space:nowrap}code{font-family:monospace}
@media(max-width:965px){.layout{display:block}#evidence{margin-top:16px}h1{font-size:25px}nav small{margin-left:0}.panel{padding:15px 12px}.scroll{max-height:420px}main{width:94%}}
</style>
<header><strong>QwenPaw Hub　/　SOP 回放记录</strong><h1>会议中心改造 · 技术响应复核</h1><p>合成案例。每个项目含一份 120 页需求书、一份澄清单、两份 24 页响应册和一份报价表。</p></header>
<main><nav><button id="east">东区会议中心</button><button id="west">西区培训中心</button><small>本地处理　·　文档索引按 PDF 物理页码编号　·　不作采购决定</small></nav>
<div id="stats"></div><div class="layout"><div class="panel"><h2>技术符合性矩阵</h2>
<div class="bar"><select aria-label="结论" id="status"><option value="issues">偏离和待补证</option><option>偏离</option><option>待补证</option><option>符合</option><option value="flip">澄清改变结论</option><option value="all">全部条款</option></select>
<select id="vendor" aria-label="供应商"><option value="all">两家供应商</option><option value="A">供应商甲</option><option value="B">供应商乙</option></select><span id="count" class="small"></span></div>
<div class="scroll"><table><thead><tr><th>条款</th><th>供应商</th><th>指标</th><th>现行要求</th><th>承诺</th><th>判断</th></tr></thead><tbody id="matrix"></tbody></table></div>
<p class="small">选中条款编号查看原页截图。GE 表示不低于，LE 表示不超过。缺值单列待补证。</p></div>
<aside class="panel" id="evidence" aria-live="polite"></aside></div>
<section class="panel"><h2>报价复算</h2><div class="scroll"><table><thead><tr><th>供应商</th><th>工作表与单元格</th><th class="num">申报总额（元）</th><th class="num">复算总额（元）</th><th class="num">申报减复算（元）</th></tr></thead><tbody id="prices"></tbody></table></div><p class="small">按每行数量乘含税单价后求和。差额仅作澄清依据。</p></section>
<section class="panel"><details><summary>扫描字段复核记录</summary><p class="small">仅使用受控表单内的指标区域。复用时校验图像摘要，未确认的扫描字段不得自动放行。</p><div class="scroll"><table><thead><tr><th>来源</th><th>页码</th><th>OCR 原始文本</th><th>对照原图后的字段</th><th>图像缓存</th></tr></thead><tbody id="ocr"></tbody></table></div></details></section>
<footer class="small">本页为独立复核报告，直接嵌入样本原页裁剪图。前置解析程序计算指标与金额，QwenPaw Hub 使用同一份八步 Batch 分类和导出。审批由临时测试账号模拟。</footer></main>
<script>
const all=__DATA__, $=id=>document.getElementById(id), safe=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'), who=x=>x==='A'?'甲':'乙', fmt=x=>Number(x).toLocaleString('zh-CN',{minimumFractionDigits:2}), clazz=x=>x==='符合'?'ok':'warn'
let d,show;
function detail(i){let r=show[i];document.querySelectorAll('#matrix tr').forEach((el,j)=>el.classList.toggle('selected',i===j))
if(!r){$('evidence').textContent='当前条件没有结果。';return}
let word=r.response===null?'未提供可核实的数值，需补交证据。':'供应商'+who(r.vendor)+'承诺 '+r.response+safe(r.unit)+'，按现行要求判断为'+r.status+'。'
$('evidence').innerHTML='<h2>'+r.key+'　'+safe(r.title)+'</h2><p class="subtle">供应商'+who(r.vendor)+'　·　'+(r.scan?'含扫描字段，已核对':'可搜索文本')+'</p>'+r.clips.map(([name,n,k])=>'<div class="small">'+name+'　第 '+n+' 页</div><img alt="'+name+'原页字段" src="data:image/png;base64,'+d.pictures[k]+'">').join('')+'<div class="why">'+(r.override?'门槛从 '+r.rule+r.old+' 调整为 '+r.rule+r.new+safe(r.unit)+'。':'')+word+(r.original_status!==r.status?' 若忽略澄清单，会误判为'+r.original_status+'。':'')+'</div>'}
function update(){let f=$('status').value,v=$('vendor').value;show=d.rows.filter(r=>(v==='all'||r.vendor===v)&&(f==='all'||(f==='issues'&&r.status!=='符合')||(f==='flip'&&r.status!==r.original_status)||f===r.status));$('count').textContent=show.length+' / 48 条'
$('matrix').innerHTML=show.map((r,i)=>'<tr data-i="'+i+'"><td><button class="rowbtn">'+r.key+'</button></td><td>'+who(r.vendor)+'</td><td>'+safe(r.title)+'</td><td>'+r.rule+r.new+safe(r.unit)+'</td><td>'+(r.response??'待补')+'</td><td class="'+clazz(r.status)+'">'+r.status+'</td></tr>').join('');detail(0)}
function switchCase(k){d=all[k];for(let z of ['east','west'])$(z).setAttribute('aria-pressed',String(z===k))
$('stats').innerHTML=['符合','偏离','待补证','判定翻转','报价差异'].map(n=>'<span class="sum">'+n+' <b>'+d.summary[n]+'</b></span>').join('')
$('prices').innerHTML=d.quotes.map(q=>'<tr><td>'+who(q.vendor)+'</td><td>'+q.lines+' / '+q.ref+'</td><td class="num">'+fmt(q.declared)+'</td><td class="num">'+fmt(q.computed)+'</td><td class="num '+(q.different?'warn':'ok')+'">'+fmt(q.delta)+'</td></tr>').join('')
$('ocr').innerHTML=d.images.map(e=>'<tr><td>'+e.source+'.pdf</td><td>'+e.page+'</td><td>'+safe(e.raw)+'</td><td class="'+(e.changed?'warn':'ok')+'">'+safe(e.fixed)+'</td><td>'+(e.hit?'复用':'首次')+'</td></tr>').join('');update()}
$('matrix').onclick=e=>{let row=e.target.closest('tr');if(row)detail(Number(row.dataset.i))}
$('east').onclick=()=>switchCase('east');$('west').onclick=()=>switchCase('west');$('status').onchange=$('vendor').onchange=update;switchCase('east')
</script></html>"""
if __name__=='__main__':
    data={c:package(c) for c in ['east','west']}
    (ROOT/'QwenPaw-SOP-Review.html').write_text(html.replace('__DATA__',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c')),encoding='utf8')
