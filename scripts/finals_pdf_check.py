from pathlib import Path
import re, json, pymupdf as pm
d=Path("docs/开发记录/24轮/第24轮")
pdf=pm.open(d/"只补问一句-技术报告.pdf")
o=Path('artifacts/R24-pdf');o.mkdir(exist_ok=True)
assert len(pdf)==28
def compact(s):
 return ''.join(s.split())
result=[]
for i,x in enumerate(json.loads((d/'04-内容源.json').read_bytes())):
 page=pdf[i]
 txt=compact(page.get_text())
 errors=[]
 if i:
  for clue in [x['title'],x['lead'],*x['paragraphs']]:
   if compact(clue) not in txt:errors.append(clue[:20])
 if "\ufffd" in txt or "□" in txt:errors.append('missing')
 fonts=sorted({f[3] for f in page.get_fonts()})
 unembedded=[f[3] for f in page.get_fonts() if f[1]=='n/a']
 if errors or unembedded:print(i+1,errors,unembedded[:2])
 if i in (0,13,14):print(i+1,txt[:110],fonts[:3])
 page.get_pixmap(dpi=112,alpha=False).save(o/f'p{i+1:02}.png')
 result.append(dict(page=i+1,characters=len(txt),errors=errors,fonts=fonts,unembedded=unembedded))
for k in range(2):
 batch=pm.open()
 canvas=batch.new_page(width=1260,height=1420)
 for idx in range(14):
  x,y=420*(idx%3),284*(idx//3)
  canvas.show_pdf_page(pm.Rect(x,y,x+418,y+279),pdf,14*k+idx)
 canvas.get_pixmap().save(o/f'sheet{k}.png')
(d/'运行/pdf-check.json').write_bytes(json.dumps(result,ensure_ascii=False,indent=2).encode())
print('pages rendered',len(pdf),sum(bool(p['errors']) for p in result),'flagged')
assert not any(p['errors'] or p['unembedded'] for p in result)
