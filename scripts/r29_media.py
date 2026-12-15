"""Local-only visual text sampling. No network, no recognized text in stdout or Git."""
from pathlib import Path
import hashlib, subprocess, json, sys, argparse

def capture(out,ffmpeg):
    out.mkdir(exist_ok=False,parents=True)
    work=out/'private'
    work.mkdir()
    index={}
    paths=subprocess.check_output(['git','ls-files','-z']).decode().strip('\0').split('\0')
    for name in paths:
        p=Path(name)
        if p.suffix.lower() not in ('.png','.jpg','.jpeg','.webm','.mp4','.pdf'):continue
        raw=p.read_bytes()
        key=hashlib.sha256(raw).hexdigest()
        if key in index:continue
        kind=p.suffix.lower()
        index[key]=[name,kind]
        dest=work/(key+'.png')
        try:
            if kind=='.png':dest.write_bytes(raw)
            elif kind=='.pdf':
                import pymupdf
                with pymupdf.open(p) as doc:
                    for i,page in enumerate(doc):
                        page.get_pixmap().save(work/f'{key}-{i}.png')
            else:
                for j,t in enumerate(['0','2','8'] if kind!='.jpg' else ['0']):
                    subprocess.run([ffmpeg,'-nostdin','-v','error','-ss',t,'-i',str(p),
                                    '-frames:v','1','-threads','1',str(work/f'{key}-{j}.png')],
                                   check=True,capture_output=True,timeout=40)
        except Exception as e:print('FRAME_ERROR',key,type(e).__name__,flush=True)
    (out/'index.json').write_text(json.dumps(index,ensure_ascii=False),'utf8')
    print('unique files',len(index),'OCR input images',len(list(work.glob('*.png'))),flush=True)
    subprocess.run(['powershell','-NoProfile','-File',str(Path(__file__).with_name('r29_ocr.ps1')),str(work)],check=True)
    print('processed',len(list(work.glob('*.private'))))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('out',type=Path)
    cli.add_argument('ffmpeg')
    args=cli.parse_args()
    capture(args.out,args.ffmpeg)
