"""ARSI tests replacing a model micro-step with a deterministic two-action version, with mandatory replay."""
from experiments import *
from collections import defaultdict
import re
# Overlapping windows from the public engineering training PDF, grouped per section reference.
raw=[x for x in req if x['matrix']and x['training']]
def pair(v):
 # Duplicated ID can be present across specification, matrix and guide. The output is a bracketed citation.
 a=v['id'];return '\n'.join([a]*(2+len(v['training']))),'['+a+']'
rows=[pair(x)for x in raw[20:36]]
task=dict(name='citation-control',title='需求证据 · 多处引用合并',kind='skill',
 base=dict(steps=['model'],prompt='下列各行均为同一个需求编号。请复制第一行，外面加半角方括号。只输出括号和编号。'),
 candidates=[dict(steps=['unique','label'],prompt='前置条件为同一编号的多行引用。去重后用半角方括号封装。')],
 training=pairs(rows[:6]),holdout=pairs(rows[6:11]),rounds=1,proposal='rules',etch_required=True,rule='exact',budget=20000)
def gate(value):
 if not value.splitlines() or len(set(value.splitlines()))!=1 or not re.fullmatch('SWE-[0-9]{3}',value.splitlines()[0]):raise ValueError('mixed or unknown keys')
 return value
for v in ['SWE-053\nSWE-055','','SWE-050\nunknown']:
 try:gate(v)
 except ValueError:pass
 else:raise AssertionError
assert all(gate(x) for x,y in rows)
save('templates/citation-control.json',task)
with tempfile.TemporaryDirectory()as db:
 c=Center(db,lambda _:True)
 try:
  d=launch(c,task)
  if d['state']=='review':release(c,d,rows[11:])
  save('costs/control.json',c.db.costs())
 finally:c.close()
