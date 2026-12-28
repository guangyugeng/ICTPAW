"""Local parsing stage for the supplied structured sample. No network or model required."""
import argparse,fitz,subprocess, json, unicodedata, hashlib, os, tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
def sha(data):return hashlib.sha256(data).hexdigest()
def dump(file,obj):file.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
def norm(text):return unicodedata.normalize("NFKC",text).strip()
def ocr(pix):
    p=subprocess.run(['tesseract','stdin','stdout','-l','chi_sim+eng','--psm','7'],input=pix,capture_output=True,env={**os.environ,'OMP_THREAD_LIMIT':'1'},timeout=40,check=True)
    return norm(p.stdout.decode())
def parse(folder,out,cache):
    out.mkdir(parents=True,exist_ok=True)
    cache.mkdir(parents=True,exist_ok=True)
    pages=[]; scans=[]; docs={}
    for name in ['requirements','amendment','A','B']:
        file=folder/(name+'.pdf')
        raw=file.read_bytes()
        digest=sha(raw);docs[file.name]=digest
        with fitz.open(stream=raw,filetype="pdf") as doc:
            for n,p in enumerate(doc,1):
                text=norm(p.get_text())
                row={'source':name,'page':n,'text':text,'method':'text','hit':False}
                pages.append(row)
                if not text:
                    # A known field zone on the supplied scanning form. Do not OCR a fixed page number.
                    rect=fitz.Rect(32,209,559,283)
                    data=p.get_pixmap(matrix=fitz.Matrix(3,3),clip=rect,colorspace=fitz.csGRAY).tobytes('png')
                    key=sha(data+b'chi_sim+eng:psm7:office-v1')
                    row.update(method='ocr',image_hash=key)
                    store=cache/(key+'.txt')
                    if store.exists():row.update(text=store.read_text(encoding='utf8'),hit=True)
                    else:scans.append((row,data,store))
    with ThreadPoolExecutor(max_workers=3) as ex:
        for (row,data,file),txt in zip(scans,ex.map(ocr,[v[1] for v in scans])):
            row.update(text=txt)
            file.write_text(txt,encoding='utf8')
    docs['quotes.xlsx']=sha((folder/'quotes.xlsx').read_bytes())
    dump(out/'pages.json',pages);dump(out/'digests.json',docs)
    print(folder.name, len(pages),'pages,',sum(r['method']=='ocr' for r in pages),'image pages,', len(scans),'new OCR calls')
    for r in pages:
        if r['method']=='ocr':print(r['source'],r['page'],r['text'])
if __name__=='__main__':
    root=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser()
    parser.add_argument('case',choices=('east','west'))
    parser.add_argument('--cache',type=Path,default=root/'.ocr-cache')
    a=parser.parse_args()
    parse(root/'cases'/a.case,root/'results'/a.case,a.cache)
