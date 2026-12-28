"""Use the repository's Playwright harness against a clean temporary Hub with one domain template."""
from pathlib import Path
import json,os
base=Path(__file__).resolve().parents[1]
test=Path(os.environ['ICTPAW_ROOT'])/'evolution/tests/browser.py'
text=test.read_text()
src=str(base/'out/templates/vote-skill.json')
text=text.replace('author.locator("#kind").select_option("skill")','author.locator("#import").set_input_files('+repr(src)+')').replace('author.locator("#title").fill("文本格式规范化")','expect(author.locator("#name")).to_have_value("vote-skill")')
inp=json.dumps(dict(code='2.06',stage='已通过',proof='执行待核'),ensure_ascii=False)
text=text.replace('文本格式规范化','决议追踪').replace('已回放 2 条','已回放 4 条').replace('text-format','vote-skill').replace('"  hello world  "',repr(inp)).replace('"[HELLO WORLD]"',repr('[{"code":"2.06","stage":"已通过","proof":"执行待核"}]')).replace('timeout=45000','timeout=95000')
exec(compile(text,str(test),'exec'),{'__name__':'__main__','__file__':str(test)})
