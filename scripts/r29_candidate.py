"""Build a separate, non-publishing snapshot from committed bytes only."""
import argparse, json, re, sys, os
from pathlib import Path
from urllib.parse import unquote
if __name__=="__main__":
    sys.dont_write_bytecode=True
from io import BytesIO
from zipfile import ZipFile
if __package__:
    from .audit_release_hygiene import ROOT,R28,R29,PRIVATE,links,classify,git,digest,inspect_text,save,safe
else:
    from audit_release_hygiene import ROOT,R28,R29,PRIVATE,links,classify,git,digest,inspect_text,save,safe

def reason(name):
    if PRIVATE.search(name):return 'private'
    if name.startswith(R29+'/'):return 'separate_audit'
    if name.startswith('docs/必读/') or name.endswith(('.zip','.docx')):return 'internal_archive'
    if name.endswith(('.mp4','.webm')) and not name.startswith(R28+'/'):return 'earlier_recording'
    if name.endswith('.pdf') and not name.endswith('冲刺02.pdf'):return 'previous_report_or_figure'
    if name in ['AGENTS.md','01-plan.md','02-plan.md'] or name.startswith('.agents/'):return 'working_notes'
    if name.endswith('复查报告.py'):return 'machine_specific_helper'
    return None

def clean(text):
    # Keep surrounding punctuation and evidence line numbers, including encoded paths.
    text=re.sub(r'(?i)file:///[a-z]:/[^\s/"<>]+/', './',text)
    text=re.sub(r'(?i)(?<!\w)[a-z]:[\\/]+(?:users[\\/]+[^\\/\r\n"]+[\\/]+)?','./',text)
    text=re.sub(r'(?i)(?<!\w)[a-z](?:%25|%)3a(?:%252f|%255c|%2f|%5c)+','./',text)
    text=re.sub(r'(?i)/(?:home|users)/[^/\s]+/','./',text)
    text=re.sub(r'(?i)wxid_[a-z0-9_]+|pytest-of-[\w.-]+|WeChat Files|\.codex[\\/]attachments','local',text)
    if len(Path.home().name)>=5:text=re.sub(re.escape(Path.home().name),'local',text,flags=re.I)
    return text

def check(root):
    manifest=json.loads((root/'RELEASE.json').read_bytes())
    files={item['path']:item['after'] for item in manifest['files'] if item['after']}
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    if set(files)|{'RELEASE.json'}!=actual:raise ValueError('delivery inventory mismatch')
    for path,h in files.items():
        item=root/path
        if item.is_symlink() or not item.resolve().is_relative_to(root.resolve()) or digest(item.read_bytes())!=h:
            raise ValueError('delivery digest mismatch '+safe(path))
    print('verified',len(files),'payload hashes')

def build(out,history):
    head=git('rev-parse','HEAD').decode().strip()
    if history['head']!=head:raise ValueError('repeat source inventory after commit')
    if git("status","--porcelain","--untracked-files=no"):raise ValueError("tracked changes pending")
    if history["history"]["original"]==[]:raise ValueError("missing historical evidence")
    out.mkdir(parents=True,exist_ok=False)
    allrows=[]
    with ZipFile(BytesIO(git('archive','--format=zip',head))) as z:
        for info in z.infolist():
            if info.is_dir():continue
            name=info.filename
            raw=z.read(info)
            row=dict(path=safe(name),before=digest(raw),bytes_in=len(raw),after=None,bytes_out=0,action=reason(name))
            allrows.append(row)
            if row['action']:continue
            if safe(name)!=name or not (out/name).resolve().is_relative_to(out.resolve()) or info.external_attr>>28==10:
                raise ValueError('unsafe file')
            data=raw
            if name.endswith(('.log','.txt','.json','.jsonl','.md','.csv','.sse','.diff','.html','.py')):
                text=raw.decode('utf8')
                hits=inspect_text(text)
                if hits['local'] or hits['profile']:
                    if not name.startswith("docs/") or name.startswith(R28+'/'):raise ValueError('protected input '+safe(name))
                    data=clean(text).encode('utf8')
                    if name.endswith('.json'):json.loads(data)
            risk=classify(name,data)
            for k in ("fixture_email","fixture_credential"):risk.pop(k,None)
            if risk:raise ValueError("review before delivery "+safe(name)+" "+str(sorted(risk)))
            row.update(action='copy' if raw==data else 'redact',after=digest(data),bytes_out=len(data))
            target=out/name
            target.parent.mkdir(exist_ok=True,parents=True)
            target.write_bytes(data)
    # Keep a byte-identical text view of each source before annotating missing archive links.
    for row in list(allrows):
        name=row['path']
        if not row['after'] or not name.endswith('.md'):continue
        missing=set(links(out,name)['broken'])
        if not missing:continue
        if name=='README.md' or name.startswith(R28+'/'):raise ValueError('required link missing')
        source=out/name
        saved=source.read_bytes()
        original="references/"+name+".txt"
        mirror=out/original
        mirror.parent.mkdir(exist_ok=True,parents=True)
        mirror.write_bytes(saved)
        allrows.append(dict(path=original,before=row['before'],after=digest(saved),
                            bytes_in=0,bytes_out=len(saved),action='text_view',source=name))
        def annotate(match):
            target=unquote(match[2].strip().strip('<>'))
            if target not in missing:return match[0]
            return match[1]+"（历史引用，未随此包提供）"
        body=re.sub(r"!?\[([^\]\n]*)\]\(([^)\n]+)\)",annotate,saved.decode('utf8'))
        rel=os.path.relpath(mirror,source.parent).replace(chr(92),'/')
        source.write_bytes((body+"\n\n[查看原始引用文本]("+rel+")\n").encode('utf8'))
        row.update(after=digest(source.read_bytes()),bytes_out=source.stat().st_size,action='annotate_links')
    bypath={r['path']:r for r in allrows}
    old=[]
    for src in history['history']['original']:
        item=bypath.get(src['item'])
        old.append(dict(**src,latest=item['before'] if item else None,delivery=item['after'] if item else None,
                        disposition=item['action'] if item else 'historical_version_only'))
    for item in old:
        item["version"]="same" if item["sha256"]==item["latest"] else "superseded"
    save(out/'RELEASE.json' ,dict(head=head,files=allrows,legacy=old,
         original_git_included=False,commits=history['history']['commits']))
    check(out)
    print('source',head,'bytes',sum(r['bytes_in'] for r in allrows),'payload',sum(r['bytes_out'] for r in allrows))

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('location',type=Path)
    cli.add_argument('--inventory',type=Path)
    cmd=cli.parse_args()
    if cmd.inventory:build(cmd.location,json.loads(cmd.inventory.read_bytes()))
    else:check(cmd.location)
