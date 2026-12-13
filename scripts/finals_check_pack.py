"""Verify only the pinned local zip. No external access or write to the source tree."""
import sys
import tempfile
from pathlib import Path
import csv,re,zipfile,json,hashlib
if not __debug__:
 raise RuntimeError("assertions required")
p=Path("docs/开发记录/24轮/第24轮/交付")
meta=json.loads((p/'delivery.json').read_bytes())
def sha(f):
 return hashlib.sha256(f.read_bytes()).hexdigest()
z=Path(sys.argv[1])
assert sha(z)==meta["sha256"]
temp=tempfile.TemporaryDirectory()
dest=Path(temp.name)
with zipfile.ZipFile(z) as zipf:
 zipf.extractall(dest)
assert sha(dest/'MANIFEST.csv')==meta["manifest_sha256"]
with (dest/'MANIFEST.csv').open(encoding='utf-8-sig') as fh:
 rows=list(csv.reader(fh))[1:]
for name,size,h,kind,src in rows:
 f=dest/name
 assert f.stat().st_size==int(size) and sha(f)==h,name
assert len(rows)+1==meta["files_including_manifest"]
print("PASS independent unpack",len(rows),"+ 1 verified manifest")
links=re.findall(r'href="([^"]+)"',(dest/'START.html').read_text('utf8'))
assert len(links)==10 and all((dest/x).is_file() for x in links)
print('PASS START',len(links))
import pymupdf
pdf=pymupdf.open(next(dest.rglob('*.pdf')))
print('pages',len(pdf),'embedded links',sum(len(page.get_links()) for page in pdf))
assert len(pdf)==28

pdf.close()
assert (dest/'MANIFEST.csv').read_bytes()==(p/'MANIFEST.csv').read_bytes()
temp.cleanup()
