"""Offline release inventory. Never store source lines or raw author/contact details."""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
from io import BytesIO
import json, os, re, subprocess, sys, unicodedata
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile, is_zipfile
if __package__:
    from .check_r23 import scrub,BINARY
else:
    from check_r23 import scrub,BINARY

ROOT=Path(__file__).resolve().parents[1]
LEGACY="docs/开发记录/24轮/第24轮/交付/history-audit.json"
R28="docs/开发记录/国一冲刺8轮/第28轮"
R29="docs/开发记录/国一冲刺8轮/第29轮"
MEDIA={".jpg",".jpeg",".png",".gif",".webm",".mp4",".webp"}
PATTERNS={
 "local":r"(?<![\w])(?:[a-z]:[\\/]+|/(?:home|Users)/[^/\s]+/|\\\\[^\\\s]+\\(?:users|share)\\)|file:///[a-z]:/|wxid_[a-z0-9_]+|(?<=pytest-of-)[\w.-]+|WeChat Files[\\/]|\.codex[\\/]attachments[\\/]",
 "email":r"(?<![\w.+-])[\w.+-]{1,80}@(?:[\w-]+\.)+(?!(?:invalid|example|test|localhost)\b)[a-z]{2,24}\b",
 "credential":r"\bsk-[a-z0-9_-]{16,}|(?:bearer|basic)\s+[a-z0-9._+/=-]{16,}|(?:api[_-]?key|access_token|password|authorization)[\"']?[ \t]*[:=][ \t]*[\"']?(?!os\.|process\.|your[_-]|example|placeholder|[<${])[a-z0-9._+/-]{12,}|(?:set-cookie|cookie):\s*[\w-]+=[\w.%:-]{8,}|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----|https?://[^/\s:@]+:[^/\s@]+@",
 "private_payload":r'"(?:raw_payload|provider_payload|raw_response|chain_of_thought|reasoning_content|device_id)"\s*:\s*[\[{" ]\S{5,}',
}
RX={k:re.compile(v,re.I) for k,v in PATTERNS.items()}
PRIVATE=re.compile(r"(^|/)(\.env(?!\.example$)(?:\.[^/]*)?|\.r26-private|holdout_fresh|sealed|node_modules|\.next|\.venv|__pycache__|artifacts)(/|$)|\.(sqlite3?|db|pyc|tsbuildinfo)(-|$)",re.I)

def git(*args):
    return subprocess.check_output(['git','-c','core.quotepath=false',*args],cwd=ROOT)

def digest(data):
    return sha256(data).hexdigest()

def save(file,data):
    file.parent.mkdir(exist_ok=True,parents=True)
    file.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf8',newline='\n')

def decoded(s):
    for _ in range(3):
        if '%' not in s:break
        s=unquote(s)
    return s

def inspect_text(s):
    t=decoded(s)
    hits=Counter()
    for k,rx in RX.items():
        if k=='email' and '@' not in t:continue
        hits[k]=len(rx.findall(t))
    if len(Path.home().name)>=5:
        hits["profile"]=t.lower().count(Path.home().name.lower())
    return +hits

def safe(path):
    return 'item-'+digest(path.encode())[:14] if inspect_text(path) else path

def classify(name,raw,depth=0):
    issues=Counter()
    ext=Path(name).suffix.lower()
    if PRIVATE.search(name):issues['excluded_material']+=1
    issues.update(inspect_text(name))
    if depth>3:return issues+Counter(opaque=1)
    try:
        if raw.startswith(b'PK\x03\x04') or ext in ('.zip','.docx','.xlsx','.pptx'):
            if ext not in ('.zip','.docx','.xlsx','.pptx'):issues['disguise']+=1
            with ZipFile(BytesIO(raw)) as z:
                if len(z.infolist())>3000 or sum(f.file_size for f in z.infolist())>128*1024**2:
                    return issues+Counter(opaque=1)
                for f in z.infolist():
                    if not f.is_dir():
                        issues.update(classify(f.filename,z.read(f),depth+1))
        elif raw.startswith(b'%PDF') or ext=='.pdf':
            if ext!='.pdf':issues['disguise']+=1
            import pymupdf
            with pymupdf.open(stream=raw,filetype="pdf") as pdf:
                if pdf.needs_pass:issues['opaque']+=1
                for entry in pdf.embfile_names():
                    issues.update(classify(entry,pdf.embfile_get(entry),depth+1))
                issues.update(inspect_text(json.dumps(pdf.metadata,ensure_ascii=False)+pdf.get_xml_metadata()))
                for page in pdf:
                    issues.update(inspect_text(page.get_text()+str(page.get_links())))
        elif raw.startswith((b'\x89PNG',b'\xff\xd8',b'GIF8')) or ext in MEDIA-{'.mp4','.webm'}:
            from PIL import Image
            with Image.open(BytesIO(raw)) as im:
                if ext not in MEDIA:issues["disguise"]+=1
                exif=im.getexif()
                if any(x in exif for x in (34853,315,42033,37510)):issues['metadata']+=1
                issues.update(inspect_text(str(dict(exif))+str({k:v for k,v in im.info.items() if isinstance(v,str)})))
                im.verify() if not exif and im.format!='PNG' else im.load()
        elif ext in ('.mp4','.webm'):
            if not (raw[4:8]==b'ftyp' or raw.startswith(b'\x1aE\xdf\xa3')):issues['disguise']+=1
            issues.update(inspect_text('\n'.join(x.decode() for x in re.findall(rb"[\x20-\x7e]{16,}",raw) if b'@' in x or b':\\' in x or b'file:///' in x)))
        else:
            s=raw.decode('utf-16' if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')
            if '\0' in s:issues['opaque']+=1
            issues.update(inspect_text(s))
    except Exception:
        issues['opaque']+=1
    # Only these exact synthetic inputs have been reviewed. Any edited blob is scanned anew.
    if ext==".py" and (issues["credential"] or issues["email"]):
        from hashlib import sha1
        normalized=raw.replace(b"\r\n",b"\n")
        blob=sha1(b"blob "+str(len(normalized)).encode()+b"\0"+normalized).hexdigest()
        if blob in {"9f62d53425896a6082210117d3543519df07c201","04199b5904ee5bc683a7cbbd34218209a99f530d",
                    "4b19c79863e30a97a1ca994173e0e498cfb43473","90bcb1209e88d78f42f25de38bd55f50e01884f3"}:
            for cat in ("credential","email"):
                issues["fixture_"+cat]+=issues.pop(cat,0)
    return +issues

def slug(s):
    return ''.join(c for c in s.strip().lower().replace(' ','-') if c in '-_' or unicodedata.category(c)[0] in 'LN')

def links(root,name='README.md'):
    base=root.resolve()
    path=base/name
    body=path.read_text('utf8')
    body=re.sub(r'^\x60{3}.*?^\x60{3}', '',body,flags=re.M|re.S)
    raw=re.findall(r'!?\[[^\]\n]*\]\(([^)\n]+)\)|(?:href|src)=["\']([^"\']+)',body)
    errors=[]
    checked=0
    for a,b in raw:
        ref=unquote((a or b).strip().strip('<>'))
        if ref.startswith(('https://','http://','mailto:')):continue
        checked+=1
        dest,_,anchor=ref.partition('#')
        p=(path.parent/dest).resolve() if dest else path
        ok=p.is_relative_to(base) and p.exists()
        if ok and anchor:
            ok=bool(re.fullmatch("L[0-9]+",anchor)) and p.is_file() and 0<int(anchor[1:])<=len(p.read_bytes().splitlines())
            if p.is_file() and p.suffix.lower()=='.md':
                text=p.read_text('utf8')
                ok=anchor in {slug(h) for h in re.findall(r'^#{1,6}\s+(.+)$',text,re.M)} or f'id="{anchor}"' in text
        if not ok:errors.append(safe(ref))
    return dict(checked=checked,broken=errors)

def collect(files,root,media=None):
    total=Counter()
    issues=[]
    groups=defaultdict(list)
    refs=set()
    big=[]
    for name in files:
        path=root/name
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            total['unsafe_path']+=1
            continue
        if path.is_dir():
            total['nested_checkout']+=1
            continue
        if not path.is_file():
            total['missing']+=1
            continue
        raw=path.read_bytes()
        h=digest(raw)
        total['files']+=1
        total['bytes']+=len(raw)
        if path.suffix=='.md':
            refs.update(unquote(x.split('#')[0]).split('/')[-1] for x in re.findall(r'\]\(([^)]+)\)',raw.decode('utf8','replace')))
        if path.suffix.lower() in MEDIA | {'.pdf'}:
            total['media']+=1
            if media and h in media:
                total['ocr_frames']+=media[h]['frames']
                if not media[h]['frames']:total['unsampled']+=1
            else:total['unsampled']+=1
        if path.suffix.lower()=='.zip':groups[h].append(safe(name))
        if len(raw)>5*1024**2:big.append([safe(name),len(raw)])
        hits=classify(name,raw)
        if media and h in media:hits.update(media[h]['risks'])
        for tag in ['fixture_credential','fixture_email']:
            if tag in hits:total[tag]+=hits.pop(tag)
        if hits:
            issues.append([safe(name),h,hits])
            total.update(hits)
    duplicates=[v for v in groups.values() if len(v)>1]
    return dict(counts=total,issues=issues,duplicate_zips=duplicates,
                large=big,large_without_basename_reference=[x for x in big if Path(x[0]).name not in refs])

def load_media(folder):
    if not folder:return {}
    data=json.loads((folder/'index.json').read_bytes())
    result={key:dict(frames=0,risks=Counter()) for key in data}
    for f in (folder/'private').glob('*.private'):
        record=result[f.name[:64]]
        record['frames']+=1
        record['risks'].update({'ocr_'+k:n for k,n in inspect_text(f.read_text('utf8')).items()})
    return result

def objects(ref):
    items=git("rev-list","--objects",ref).decode().splitlines()
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as pipe:
        for row in items:
            oid,_,name=row.partition(' ')
            pipe.stdin.write((oid+'\n').encode())
            pipe.stdin.flush()
            key,kind,size=pipe.stdout.readline().split()
            data=pipe.stdout.read(int(size))
            if pipe.stdout.read(1)!=b'\n' or key.decode()!=oid:raise ValueError("bad object")
            yield oid,kind.decode(),name,data
        pipe.stdin.close()
        if pipe.wait():raise ValueError("git batch failed")

def historical():
    prior=json.loads((ROOT/LEGACY).read_bytes())
    legacy={}
    for oid,kind,name,raw in objects(prior['head']):
        if kind=='tree' or Path(name).suffix.lower() in BINARY|{'.zip','.docx','.pdf'}:continue
        try:s=raw.decode('utf-8-sig')
        except UnicodeDecodeError:continue
        if scrub(s)!=s:legacy[oid]=[safe(name),digest(raw)]
    if len(legacy)!=prior['counts']['text_needing_path_review']:
        raise ValueError("legacy count changed")
    index={}
    commits=[]
    for line in git('log','--all','--reverse','--no-abbrev','--format=@@%H%x09%P%x09%as%x09%an <%ae>%x09%cn <%ce>%x09%s','--raw','--root','-m').decode().splitlines():
        if line.startswith('@@'):
            oid,parents,date,author,committer,subject=line[2:].split('\t',5)
            current=dict(commit=oid,parents=parents.split(),date=date,author=digest(author.encode())[:8],
                         committer=digest(committer.encode())[:8],areas=set(),subject_hash=digest(subject.encode()))
            commits.append(current)
        elif line.startswith(':') and '\t' in line:
            meta,file=line.split('\t',1)
            index.setdefault(meta.split()[3],oid)
            current['areas'].add(safe(file.split('/')[-1] if '/' not in file else file.split('/')[0]))
    unique={row['commit']:row for row in commits}
    for row in unique.values():row['areas']=sorted(row['areas'])
    totals=Counter()
    issues=[]
    for oid,kind,name,raw in objects('--all'):
        totals[kind]+=1
        if kind=='tree':continue
        if kind=='commit':
            hits=inspect_text(raw.partition(b'\n\n')[2].decode('utf8','replace'))
        else:
            hits=classify(name,raw)
        if hits:
            issues.append([oid,safe(name),index.get(oid,oid),hits])
            totals.update(hits)
    return dict(old_head=prior['head'],original=[dict(blob=k,item=v[0],sha256=v[1],introduced=index.get(k,k)) for k,v in legacy.items()],
                counts=totals,issues=issues,commits=list(unique.values()),
                identities=Counter(r['author'] for r in unique.values()),
                committers=Counter(r['committer'] for r in unique.values()),
                remotes=len(git('remote').splitlines()),remote_risks=inspect_text(git('remote','-v').decode()))

def report(args):
    media=load_media(args.media)
    if args.tree:
        root=args.tree.resolve()
        names=[p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() or p.is_symlink()]
        result={'candidate':collect(names,root,media)}
    else:
        root=ROOT
        names=git('ls-files','-z').decode().strip('\0').split('\0')
        loose=git('ls-files','-oz','--exclude-standard').decode().strip('\0').split('\0')
        result=dict(head=git('rev-parse','HEAD').decode().strip(),branch=git('branch','--show-current').decode().strip(),
                    tracked=collect(names,ROOT,media),untracked=collect([n for n in loose if n],ROOT,media),history=historical())
        groups={}
        for folder in ['artifacts','fixtures/holdout_fresh','fixtures/.r26-private','.venv','backend/.venv','frontend/.next','frontend/node_modules']:
            place=ROOT/folder
            if not place.exists():continue
            sizes=[]
            def walk(base):
                with os.scandir(base) as it:
                    for f in it:
                        if f.is_symlink():continue
                        if f.is_dir(follow_symlinks=False):walk(f.path)
                        elif f.is_file(follow_symlinks=False):sizes.append(f.stat().st_size)
            walk(place)
            groups[folder]=dict(count=len(sizes),bytes=sum(sizes),large=sum(n>5*1024**2 for n in sizes))
        result['ignored_inventory_only']=groups
        result['local_env_present']=any(p.name!='.env.example' for x in (ROOT,ROOT/'frontend',ROOT/'backend') for p in x.glob('.env*'))
    result['readme']=links(root)
    result['docs_links']={safe(f):v for f in names if f.lower().endswith('.md') and not (root/f).is_symlink() and (v:=links(root,f))['broken']}
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--tree',type=Path)
    parser.add_argument('--media',type=Path)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    result=report(args)
    lines=['# 发布前复核','']
    for section in ['history','tracked','untracked','candidate']:
        if section in result:
            lines.append('## '+section)
            lines.extend(f'- {k}  {n}' for k,n in result[section]['counts'].items())
            lines.append('')
    links=result['readme']
    lines.append(f"首页本地引用 {links['checked']} 项，失败 {len(links['broken'])} 项。其他含失效引用的文档 {len(result['docs_links'])} 份。")
    lines.append('只统计启发式命中。历史作者和提交者仅记摘要。屏幕 OCR 为抽样，忽略目录只记数量，不作公开许可结论。')
    print('\n'.join(lines))
    if args.out:
        save(args.out/'history-audit.json',result)
        (args.out/'review.md').write_text('\n'.join(lines)+'\n','utf8')
    if args.tree:
        row=result['candidate']
        if links['broken'] or row['duplicate_zips'] or row['issues'] or any(row['counts'].get(k) for k in ['unsafe_path','missing']):return 2
    return 0

if __name__=='__main__':
    sys.exit(main())
