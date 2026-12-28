"""Offline validation with no language model and no need to rerun OCR."""
from review import ROOT, read, analyze, sha, prices
from collections import Counter
from tempfile import TemporaryDirectory
from pathlib import Path
from openpyxl import load_workbook
import json
expected={'east':({'AR03','AR07','BR08','BR21','BR23'},{'AR14','BR10'},['0.00','1250.00'],15,3,20,25),
          'west':({'AR03','AR07','AR12','BR08','BR10','BR21'},{'AR19','BR16'},['-860.00','0.00'],91,19,18,21)}
def must_stop(fn,reason):
    try:fn()
    except ValueError as ex:assert reason in str(ex),ex
    else:raise AssertionError(reason)
def verify():
    proof=read(ROOT/'results/hub-proof.json')
    assert proof['template_digest']==sha((ROOT/'office-bid/scripts/triage.batch.json').read_bytes())
    assert [r['status'] for r in proof['runs']]==['completed','rejected','completed']
    assert proof['runs'][1]['files']==0 and proof['gate_after_step']==4
    for zone,(bad,unknown,delta,p1,p2,new,actual) in expected.items():
        out=ROOT/'results'/zone
        saved=read(out/'review.json')
        data=analyze(zone)
        assert data==saved
        s=data['summary'];rows=data['rows']
        assert len(rows)==48 and len({(r['vendor'],r['key']) for r in rows})==48
        assert s['总页数']==169 and s['扫描字段']==12 and s['纯文本提取指标']==16
        assert {r['vendor']+r['key'] for r in rows if r['status']=='偏离'}==bad
        assert {r['vendor']+r['key'] for r in rows if r['status']=='待补证'}==unknown
        assert {r['vendor']+r['key'] for r in rows if r['original_status']!=r['status']}=={'AR03','AR07','BR21'}
        a=next(r for r in rows if r['vendor']=='A' and r['key']=='R03')
        assert (a['requirement_page'],a['response_page'],a['new'],a['response'])==(p1,p2,new,actual)
        assert [q['delta'] for q in data['quotes']]==delta
        for name,count in [('技术偏离',len(bad)),('待补证',len(unknown)),('金额差异',1)]:
            assert len(read(out/'hub'/(name+'.json')))==count
        must_stop(lambda:analyze(zone,{}),'扫描字段未复核')
        with TemporaryDirectory() as tmp:
            w=load_workbook(ROOT/'cases'/zone/'quotes.xlsx')
            w['A']['D2']=1;w.save(Path(tmp)/'bad.xlsx')
            must_stop(lambda:prices(Path(tmp)/'bad.xlsx'),'行小计不一致')
        print('PASS',zone,'48 comparisons, 3 superseded decisions, amount and page checks, rejection guards')
    print('PASS 96 comparisons, one shared Hub batch, rejection and two completed runs')
if __name__=='__main__':verify()
