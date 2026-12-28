"""Opt-in retrieval of this benchmark's public documents. No model calls."""
from pathlib import Path
import json,hashlib,sys,urllib.request,concurrent.futures
base=Path(__file__).resolve().parents[1]
dest=base/'input';dest.mkdir(exist_ok=True)
op='--download' in sys.argv
def read(k):return json.loads((base/'out'/(k+'.json')).read_text())
def check(r):
 n=r['id'];url=r['url'];assert url.startswith('https://') and n in ('nasa','guide','old','policy','change','board','notice','vote','hk')
 p=dest/(n+('.htm' if n=='old' else '.pdf'))
 if not p.is_file():
  if not op:raise FileNotFoundError(p)
  req=urllib.request.Request(url,headers={'User-Agent':'QwenPaw-public-document-check/1'})
  with urllib.request.urlopen(req,timeout=100)as f:raw=f.read(35000000)
 else:raw=p.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=r['sha256']:raise ValueError('Source changed, compare manually: '+n)
 if not p.is_file():p.write_bytes(raw)
 if n!='old':(dest/(n+'.url')).write_text(url)
 print('OK',n,flush=True)
with concurrent.futures.ThreadPoolExecutor(4)as tp:
 list(tp.map(check,read('sources')+[dict(read('revisions'),id='old')]))
