"""02 分发包只纳入明确指定的源文件。新目录生成，归档后另行解压复验。"""
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from 协作定位 import evidence, markdown

here = Path(__file__).resolve().parent
old = here.parent / '冲刺01'
root = here.parents[1]
report = here.parent / '技术报告'
pinned = {
    '技术报告.pdf': 'b1ea8f83ab80b2105d2186dae441dedec584004c0e5b4cd033ed2d4b89947f5c',
    '技术报告.docx': 'db22c939e8a4b981bca596c83e35e5621fb9daa79c42c9b81f91c5486ad0ac2e',
    '视频/只补问一句-演示.mp4': '7ac4faf44ede8c9a8c075b9b121221dbf26e5e2af97ed9efcd19a2f257da78e0',
    '离线复演.zip': 'b0bdd420a97fa7d00540b6d9361aed2156d52d1e2e55018fa2f2405a9f8cb762',
}


def index(groups):
    nav, cards, full = [], [], []
    labels = {'user':'参赛者的指令','commentary':'助手进度','final_answer':'助手的完整答复'}
    for group in groups:
        title = group['id']+'　'+group['title']
        anchor = group['id']
        nav.append(f'<a href="#{anchor}">{anchor}</a>')
        cards.append(f'<article id="{anchor}"><h3>{title}</h3>')
        for excerpt in group["anchors"]:
            tag, pos = excerpt['tag'], excerpt['position']
            cards.append(f'<p><b>{excerpt["label"]}</b>　{escape(excerpt["quote"])}'
                         f'<a class="quote" href="#{tag}-{pos}">{tag} · {pos}　查看原话</a></p>')
        a,b,c,d = group['commits']
        cards.append(f'<p><code>{a} → {b}　{c} → {d}</code></p><p>{group["note"]}</p></article>')
        for tag in dict.fromkeys(e['tag'] for e in group['anchors']):
            rows = json.loads((old/f'协作记录/{tag}.json').read_text(encoding='utf8'))
            full.append(f'<section id="{tag}"><h2>{tag}　{title}</h2><nav><a href="#{anchor}">返回摘录</a>'
                        f'<a href="#find">搜索对话</a><a href="协作记录/{tag}.json">查看 JSON</a></nav>')
            for pos, r in enumerate(rows,1):
                full.append(f'<details id="{tag}-{pos}"><summary>{pos}　<b>{labels[r["role"]]}</b>　'
                            f'{escape(r["utc"])}</summary><pre>{escape(r["text"])}</pre>'
                            f'<small>原始文本 SHA-256　{r["source_sha256"]}</small></details>')
            full.append('</section>')
    html = (here/'入口.html').read_text(encoding='utf8')
    return html.replace('@@NAV@@',''.join(nav)).replace('@@CARDS@@',''.join(cards)).replace('@@DIALOGUE@@',''.join(full))


def check_files(files):
    for name,expected in pinned.items():
        if sha256(files[name]).hexdigest()!=expected:
            raise ValueError('与冻结版本不符 '+name)
    for ext in ('.pdf','.docx','.mp4'):
        assert len([n for n in files if n.lower().endswith(ext)])==1
    assert not any(n.startswith('/') or '..' in Path(n).parts or ':' in n for n in files)
    for n,b in files.items():
        if not n.endswith(('.html','.md')):
            continue
        text=b.decode('utf8')
        links=re.findall(r'href="([^"]+)"',text) if n.endswith('.html') else re.findall(r'\]\(([^)]+)\)',text)
        for v in links:
            if v.startswith('#'):
                assert f'id="{v[1:]}"' in text,v
            elif not v.startswith(('http://','https://')):
                assert v.split('#')[0] in files,v
    assert b'@@CARDS@@' not in files['打开这里.html']


def build(runtime, out):
    groups=evidence()
    files={}
    def add(name, src):
        assert name not in files
        if isinstance(src,str):
            data=src.encode('utf8')
        else:
            data=src.read_bytes()
        # 实验 JSON、字幕及公式为已冻结的原始字节，含行尾。
        if name.endswith(('.md','.py','.log','.txt','.html','.example')):
            data=data.replace(b'\r\n',b'\n')
        files[name]=data
    for ext in ('pdf','docx'):
        add('技术报告.'+ext, report/('只补问一句-技术报告-冲刺02.'+ext))
    add('离线复演.zip', runtime)
    with ZipFile(runtime) as z:
        assert z.testzip() is None and '2d04bd1' in z.read('README.md').decode('utf8')
        assert not any(n.lower().endswith(('.pdf','.docx','.mp4','.env')) for n in z.namelist())
    add('.env.example',root/'.env.example')
    for name in ['协作复核.md','核验.py','复演/R11-R12.ipynb','复演/history_check.py',
                 '视频/只补问一句-演示.mp4','视频/只补问一句-演示.srt','验收/开发九视图.json',
                 '验收/f8b1f28-pair.log','验收/d555b6c-pair.log','验收/d555b6c-all.log']:
        add(name,old/name)
    for i in [5,11,12,13,14,15,17,18]:
        n=f'协作记录/R{i:02}.json'
        add(n,old/n)
    for name in ['两版测试复演.log','正式预检.json','选问机会.json','同版复查.log','Firefox跳转.log','评测专项.log','视频解码.log']:
        add('验收/'+name,here/'验收'/name)
    for name in subprocess.check_output(['git','ls-files','-z','--','docs/技术报告/补充材料'],cwd=root).decode('utf8').split('\0'):
        if name and Path(name).suffix in {'.py','.json','.tex'}:
            add('复算/'+(root/name).relative_to(report/'补充材料').as_posix(),root/name)
    add('协作出处.md',markdown(groups,''))
    add('打开这里.html',index(groups))
    add('README.md',here/'分发指南.md')
    add('SHA256SUMS.txt',''.join(sha256(files[n]).hexdigest()+'  '+n+'\n' for n in sorted(files)))
    check_files(files)
    restored=out.with_name(out.stem+'-独立验包')
    if out.suffix!='.zip' or out.exists() or restored.exists():
        raise FileExistsError('请给出未使用的 ZIP 路径 '+out.name)
    out.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(out,'x') as z:
        for name in sorted(files):
            info=ZipInfo(name,(2026,12,14,0,0,0))
            z.writestr(info,files[name],compress_type=ZIP_DEFLATED,compresslevel=6)
    with ZipFile(out) as z:
        assert z.namelist()==sorted(files) and z.testzip() is None
        restored.mkdir()
        z.extractall(restored)
    for name,data in files.items():
        assert (restored/name).read_bytes()==data,name
    for script in ('核验.py','复算/复算表格.py','复算/复算.py'):
        subprocess.run([sys.executable,'-B','-X','utf8',script],cwd=restored,check=True)
    print('PASS',out.name,'entries',len(files),'bytes',out.stat().st_size,'SHA256',sha256(out.read_bytes()).hexdigest())


if __name__=='__main__':
    if not __debug__ or len(sys.argv)!=3:
        raise SystemExit('请用 Python 3.12 指定运行树 ZIP 和全新输出 ZIP。')
    build(Path(sys.argv[1]),Path(sys.argv[2]).resolve())
