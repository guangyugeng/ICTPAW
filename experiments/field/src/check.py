from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os,tempfile
base=Path(__file__).resolve().parents[1]
with sync_playwright() as pw, tempfile.TemporaryDirectory() as td:
 b=pw.chromium.launch(executable_path=os.environ.get('EVO_CHROMIUM','/tmp/chromium'))
 f=base/'QwenPaw-Field-Review.html'
 tab=b.new_page(viewport=dict(width=1450,height=950));errs=[]
 tab.on('pageerror',lambda err:errs.append(str(err)))
 tab.goto(f.as_uri())
 def menu(x):tab.locator('[data-key="'+x+'"]').click()
 counters=dict(req=130,matrix=102,change=156,rules=23,vote=7,jobs=len(json.load(open(base/'out/summary.json'))['jobs']),src=9)
 for n,m in counters.items():
  menu(n)
  assert tab.locator('tbody tr').count()==m,(n,m)
  assert tab.evaluate("""()=>Array.from(document.querySelectorAll('tbody tr')).every(t=>{t.click();return document.querySelector('#detail h2').innerText.length>0})""")
  print('PASS',n,m)
 menu('req');tab.fill('#q','SWE-053');assert tab.locator('#detail a').count()==3
 tab.select_option('#state','已复核');tab.locator('button.dark').click()
 assert '请填写' in tab.inner_text('#feedback')
 tab.fill('#owner','验收人');tab.fill('#memo','TC-01');tab.locator('button.dark').click();tab.reload()
 tab.fill('#q','SWE-053');assert tab.input_value('#memo')=='TC-01'
 with tab.expect_download()as info:tab.click('#export')
 p=Path(td)/'t.json';info.value.save_as(p);assert next(iter(json.load(open(p)).values()))['owner']=='验收人'
 menu('change');tab.fill('#q','第一百三十四条')
 assert tab.locator('tbody tr').count()==2
 tab.select_option('#filter','删除');assert tab.locator('tbody tr').count()==1
 with tab.expect_download()as info:tab.click('#download')
 info.value.save_as(p);assert json.load(open(p))[0]['data']['num']==94
 menu('vote');tab.fill('#q','2.03');assert '80.4342%'in tab.inner_text('#detail')
 tab.screenshot(path=str(Path(td)/'review.png'))
 if os.environ.get('FIELD_PREVIEW'):Path(os.environ['FIELD_PREVIEW']).write_bytes((Path(td)/'review.png').read_bytes())
 tab.set_viewport_size(dict(width=390,height=847))
 for n in counters:
  menu(n);assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth'),n
 assert not errs,errs
 print('PASS stage evidence, precision, local save, required fields, export, filters, mobile width 390')
 b.close()
